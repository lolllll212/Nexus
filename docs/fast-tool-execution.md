# Fast tool execution (Rust warm-worker engine + C helper)

NEXUS tool execution normally spawns a fresh `python` process per call (the
`SubprocessSandbox` fallback) or a fresh Docker container (`DockerSandbox`).
Both pay interpreter/container startup on every tool call. The fast path keeps
a pool of persistent Python workers alive behind a small Rust daemon so the
interpreter and its imported modules stay warm.

```
Python API / ReAct tools
        │  FastSandbox(Sandbox)
        ▼
  nexus-fast-exec (Rust daemon)          authenticated loopback TCP,
        │  length-prefixed binary frames  pool of persistent workers
        ▼
  NEXUS workers (Python, persistent)
        │  run / run_code / run_command
        ▼
  workspace files, test runners, user code
```

The C helper (`nexus_exec_native`) is loaded with `ctypes` and provides fast
monotonic timing, FNV-1a 64-bit hashing, processor-count discovery, and the
process-local unlimited-mode flag. Every helper method has a pure-Python
fallback, so nothing breaks when the shared library is absent.

## Enabling it

Build the native artifacts once (outputs are gitignored):

```bash
python scripts/build_native.py              # Rust daemon + C helper
python scripts/build_native.py --rust-only  # only the daemon
python scripts/build_native.py --c-only     # only the helper
```

The build is offline: the Rust crate has zero external crates and the C helper
uses only the OS runtime. Then select the backend:

```bash
# .env or shell
NEXUS_SANDBOX_BACKEND=fast
```

`rust` and `native` are accepted aliases. If the daemon binary is missing or
fails to start, the DI container (or `FastSandbox` itself) falls back to
`SubprocessSandbox`, so tool execution never hard-fails because of the native
layer. Build outputs:

- `scripts/native/bin/nexus-fast-exec` (`.exe` on Windows)
- `scripts/native/bin/nexus_exec_native.dll` (Windows) /
  `libnexus_exec_native.so` (Linux) / `libnexus_exec_native.dylib` (macOS)

## Configuration

| Variable | Default | Effect |
|---|---|---|
| `NEXUS_SANDBOX_BACKEND` | `docker` | Set to `fast`/`rust`/`native` to use the warm-worker sandbox. |
| `NEXUS_FAST_EXEC_BIN` | `scripts/native/bin/nexus-fast-exec(.exe)` | Override path to the Rust daemon. `FastSandbox.available()` reports false when this points at a missing file. |
| `NEXUS_FAST_EXEC_NATIVE_LIB` | `scripts/native/bin/nexus_exec_native.*` | Override path to the C helper shared library. |
| `NEXUS_FAST_EXEC_WORKERS` | `min(8, max(2, available_parallelism))` | Number of persistent workers in the daemon pool. |
| `NEXUS_FAST_EXEC_TIMEOUT` | `30` | Default per-call timeout in seconds when the caller passes no timeout. |
| `NEXUS_FAST_EXEC_START_TIMEOUT` | `10` | Seconds to wait for the daemon readiness line before falling back. |
| `NEXUS_WORKSPACE_ROOT` | current directory | Working directory for `run_code` / `run` calls (same knob as the file tools). |

`NEXUS_FAST_EXEC_READY <port>` is the single readiness line the daemon prints
on stdout after binding its ephemeral `127.0.0.1` port. The token is generated
per daemon launch and passed on the command line; the daemon rejects requests
with a wrong token using a length-checked constant-time comparison.

## Protocol

Frames are little-endian and length-prefixed, so no JSON parser is needed in
Rust for the transport itself.

Client → daemon request:

```
magic "NFX1" | token_len:u32 | token | op:u8 | timeout_ms:u64 |
cwd_len:u32 | code_len:u32 | inputs_len:u32 | cmd_len:u32 |
cwd | code | inputs (JSON) | cmd
```

Daemon → client response:

```
magic "NFX1" | status:u8 | duration_ms:i64 | returncode:i32 |
output_len:u32 | error_len:u32 | output | error
```

Status values: `0` ok, `1` error, `2` timeout, `3` unauthorized.

Ops: `0` `run` (executes code defining `solve(input_data)`), `1` `run_code`
(executes raw Python), `2` `run_command` (runs a shell command in a working
directory, used by `run_project`).

The worker uses the same header layout without the client magic/token. At
startup the worker duplicates fds 0 and 1 for the protocol and rebinds the
originals to the null device, so user `print()` or raw fd writes cannot corrupt
frames. `stdout`/`stderr` from user code are captured with
`contextlib.redirect_stdout/redirect_stderr`; cwd, `sys.path`, and `sys.argv`
are saved and restored around each request.

## Timeouts and failure handling

- The Rust daemon enforces the wall-clock timeout: it waits on the worker reply
  with `recv_timeout`, and on expiry kills the hung worker, spawns a
  replacement, and returns status `2` (`sandbox timeout`). The pool recovers
  automatically for the next call.
- `timeout_ms == 0` means unlimited: the daemon waits without a deadline. The
  Python side passes `0` in unlimited mode or when a caller explicitly passes
  `timeout=0` to the fast sandbox.
- If a worker exits unexpectedly (for example user code calls `os._exit`), the
  daemon reports `worker exited unexpectedly`, replaces the worker, and later
  calls succeed.
- Transport failures reset the daemon handle with `aclose()`; the next call
  lazily starts a new daemon.
- On Windows the daemon is launched in a new process group and terminated with
  `taskkill /F /T /PID`; on POSIX it runs in a new session and is killed via
  its process group.

## Opt-in unlimited mode

Unlimited execution is **off by default**. Enable it with
`NEXUS_TOOL_EXEC_UNLIMITED=1` (truthy values: `1`, `true`, `yes`, `on`,
`unlimited`, `enable`, `enabled`). The flag is read on each call.

What unlimited mode lifts:

- sandbox call timeouts (`SubprocessSandbox`, `DockerSandbox`, `FastSandbox`)
- the "unlimited marker" `timeout=0` used by `RegistryBackedToolExecutor` for
  `run_python`
- `run_tool_script` timeout clamp, the 20-sub-call cap, output truncation, the
  200,000-character code cap, bridge request/result byte caps, and the bridge
  socket timeout (the helper treats timeout `0` as blocking forever)
- Docker `--memory`, `--cpus`, and `--pids-limit` resource ceilings
- the fast-sandbox deadline (the daemon waits without a timeout)

What unlimited mode **does not** change:

- Docker security isolation (`--network none`, `--read-only`, `--cap-drop ALL`,
  `--security-opt no-new-privileges`, non-root user)
- the programmatic-tool allowlist and approval gates
- the tool schema and sandbox selection

A runaway worker in non-fast sandboxes can still be killed by the OS; in
unlimited mode the operator is responsible for stopping it.

## Benchmark

`scripts/bench_tool_exec.py` compares a cold `SubprocessSandbox` call with a
warm `FastSandbox` call:

```bash
python scripts/bench_tool_exec.py --iterations 15
python scripts/bench_tool_exec.py --iterations 15 --json
```

Measured on the development Windows machine (Python 3.11, `workers=2`,
snippet `print(sum(i * i for i in range(100)))`):

| backend | median | mean | min | max |
|---|---:|---:|---:|---:|
| subprocess | 71.26 ms | 74.78 ms | 66.97 ms | 102.77 ms |
| fast | 2.42 ms | 4.22 ms | 1.74 ms | 26.12 ms |

Median speedup: **29.4×** (numbers depend on hardware, worker count, and the
first-call warmup, which is excluded from the measured samples).

## Tests

- `tests/unit/test_fast_sandbox.py` — protocol/fallback, workspace cwd,
  `solve` result, parallel pool calls, timeout kill + recovery, unlimited mode,
  worker crash recovery, `run_project`. Live-daemon tests skip when the binary
  is not built.
- `tests/unit/test_native_exec.py` — C helper vs FNV-1a reference and
  unlimited-flag round trip, plus pure-Python fallback.
- `tests/unit/test_exec_limits.py` — unlimited env parsing, timeout/bridge
  sentinels, Docker argument changes, `SubprocessSandbox` unlimited behavior,
  and `run_python` timeout forwarding.
- `tests/unit/test_programmatic_tool_runner.py` — default caps unchanged and
  unlimited mode removes the sub-call cap, truncation, and timeout clamp.
