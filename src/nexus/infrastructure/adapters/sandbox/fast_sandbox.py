"""Warm-worker fast sandbox backed by the Rust ``nexus-fast-exec`` daemon.

Each call is a length-prefixed binary request over an authenticated loopback
TCP socket. The daemon dispatches it to one of a pool of persistent Python
workers, so the interpreter (and the modules it already imported) stay warm
instead of paying a fresh ``python`` spawn per tool call.

The daemon enforces the timeout by killing a hung worker; passing timeout ``0``
(or setting ``NEXUS_TOOL_EXEC_UNLIMITED``) waits without a deadline. When the
native binary is missing or fails to start, the DI container falls back to
``SubprocessSandbox``; direct callers get a structured error dict.
"""

from __future__ import annotations

import asyncio
import atexit
import json
import logging
import os
import secrets
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from nexus.domain.ports.sandbox import Sandbox
from nexus.infrastructure.adapters.sandbox.limits import unlimited_enabled
from nexus.infrastructure.adapters.sandbox.native_exec import load_native_exec

logger = logging.getLogger(__name__)

_CLIENT_MAGIC = b"NFX1"
_REQUEST_MAGIC = struct.Struct("<4sI")  # magic, token_len
_REQUEST_BODY = struct.Struct("<BQIIII")  # op, timeout_ms, cwd/code/inputs/cmd lengths
_RESPONSE_HEADER = struct.Struct("<4sBqIII")  # magic, status, duration, returncode, out/err lengths
READY_MARKER = "NEXUS_FAST_EXEC_READY"
_READY_PREFIX = READY_MARKER.encode("ascii") + b" "

OP_RUN = 0
OP_RUN_CODE = 1
OP_RUN_COMMAND = 2

STATUS_OK = 0
STATUS_ERROR = 1
STATUS_TIMEOUT = 2


def _repo_root() -> Path:
    # src/nexus/infrastructure/adapters/sandbox/fast_sandbox.py -> repo root
    return Path(__file__).resolve().parents[5]


def default_binary_path() -> Path:
    name = "nexus-fast-exec.exe" if os.name == "nt" else "nexus-fast-exec"
    return _repo_root() / "scripts" / "native" / "bin" / name


def default_worker_path() -> Path:
    return Path(__file__).resolve().with_name("fast_exec_worker.py")


def _workspace_root() -> Path | None:
    """The configured workspace root, or None when it is not a directory."""
    try:
        root = Path(os.getenv("NEXUS_WORKSPACE_ROOT", ".")).resolve()
    except (OSError, RuntimeError):
        return None
    return root if root.is_dir() else None


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return parsed if parsed > 0 else default


def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    """Kill the daemon and its worker children (best effort)."""
    if proc.returncode is not None:
        return
    if os.name == "nt" and proc.pid:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
        except Exception:  # noqa: BLE001 - taskkill may be unavailable
            pass
    elif proc.pid:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass
    except Exception:  # noqa: BLE001 - already exited
        pass


def _cleanup_dir(tmpdir: str) -> None:
    import shutil

    for attempt in range(5):
        try:
            shutil.rmtree(tmpdir, ignore_errors=False)
            return
        except OSError:
            if attempt == 4:
                shutil.rmtree(tmpdir, ignore_errors=True)
                return
            time.sleep(0.1 * (attempt + 1))


class FastSandbox(Sandbox):
    """Sandbox adapter that runs Python through the persistent worker daemon."""

    def __init__(
        self,
        python_bin: str | None = None,
        *,
        workers: int | None = None,
        timeout: int | None = None,
        binary: str | Path | None = None,
        worker_script: str | Path | None = None,
    ) -> None:
        self._python_bin = python_bin or sys.executable or "python"
        self._binary = Path(binary).expanduser() if binary else self._resolve_binary()
        self._worker_script = Path(worker_script).expanduser() if worker_script else default_worker_path()
        self._native = load_native_exec()
        default_workers = max(2, min(8, self._native.available_parallelism()))
        if workers is None:
            workers = _env_positive_int("NEXUS_FAST_EXEC_WORKERS", default_workers)
        self._workers = max(1, int(workers))
        if timeout is None:
            timeout = _env_positive_int("NEXUS_FAST_EXEC_TIMEOUT", 30)
        self._timeout = max(1, int(timeout))
        self._start_timeout = float(_env_positive_int("NEXUS_FAST_EXEC_START_TIMEOUT", 10))
        self._host = "127.0.0.1"
        self._port: int | None = None
        self._token: str | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._start_lock = asyncio.Lock()
        self._fallback: Sandbox | None = None

    # ------------------------------------------------------------------ #
    #  Construction / lifecycle helpers
    # ------------------------------------------------------------------ #

    @classmethod
    def from_env(cls) -> FastSandbox:
        return cls()

    @classmethod
    def available(cls) -> bool:
        override = os.getenv("NEXUS_FAST_EXEC_BIN", "").strip()
        path = Path(override).expanduser() if override else default_binary_path()
        return path.is_file()

    def _resolve_binary(self) -> Path:
        override = os.getenv("NEXUS_FAST_EXEC_BIN", "").strip()
        if override:
            return Path(override).expanduser()
        return default_binary_path()

    def _subprocess_fallback(self) -> Sandbox:
        """Last-resort adapter when the native daemon cannot start."""
        if self._fallback is None:
            from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import SubprocessSandbox

            logger.warning("FastSandbox daemon unavailable; falling back to SubprocessSandbox")
            self._fallback = SubprocessSandbox(self._python_bin)
        return self._fallback

    def _daemon_running(self) -> bool:
        return (
            self._process is not None
            and self._process.returncode is None
            and self._port is not None
            and self._token is not None
        )

    async def _ensure_started(self) -> None:
        if self._daemon_running():
            return
        async with self._start_lock:
            if self._daemon_running():
                return
            await self._start_locked()

    async def _start_locked(self) -> None:
        if not self._binary.is_file():
            raise RuntimeError(
                f"fast exec binary not found: {self._binary} " "(run python scripts/build_native.py)"
            )
        if not self._worker_script.is_file():
            raise RuntimeError(f"fast exec worker not found: {self._worker_script}")
        token = secrets.token_urlsafe(32)
        command = [
            str(self._binary),
            "--workers",
            str(self._workers),
            "--python",
            self._python_bin,
            "--worker",
            str(self._worker_script),
            "--token",
            token,
        ]
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if creationflags:
                kwargs["creationflags"] = creationflags
        else:
            kwargs["start_new_session"] = True
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                **kwargs,
            )
        except OSError as exc:
            raise RuntimeError(f"could not start fast exec daemon: {exc}") from exc
        if proc.stdout is None:
            _terminate_process(proc)
            raise RuntimeError("fast exec daemon stdout is unavailable")
        try:
            ready = await asyncio.wait_for(proc.stdout.readline(), timeout=self._start_timeout)
        except (TimeoutError, asyncio.TimeoutError) as exc:
            _terminate_process(proc)
            raise RuntimeError("fast exec daemon did not become ready") from exc
        except Exception:
            _terminate_process(proc)
            raise
        if not ready.startswith(_READY_PREFIX):
            _terminate_process(proc)
            detail = ready.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"fast exec daemon failed to start: {detail or 'no readiness line'}")
        try:
            port = int(ready[len(_READY_PREFIX) :].strip())
        except ValueError as exc:
            _terminate_process(proc)
            raise RuntimeError("fast exec daemon announced an invalid port") from exc
        self._process = proc
        self._port = port
        self._token = token
        self._native.set_unlimited(unlimited_enabled())
        atexit.register(_terminate_process, proc)

    async def aclose(self) -> None:
        proc = self._process
        self._process = None
        self._port = None
        self._token = None
        if proc is None:
            return
        _terminate_process(proc)
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except Exception:  # noqa: BLE001 - best effort reap
            pass

    # ------------------------------------------------------------------ #
    #  Wire protocol
    # ------------------------------------------------------------------ #

    def _timeout_ms(self, timeout: int | None) -> int:
        if unlimited_enabled():
            return 0
        if timeout is None:
            return self._timeout * 1000
        try:
            seconds = int(timeout)
        except (TypeError, ValueError):
            seconds = self._timeout
        if seconds <= 0:
            return 0
        return seconds * 1000

    async def _roundtrip(
        self,
        op: int,
        *,
        timeout_ms: int,
        code: str = "",
        inputs: dict[str, Any] | None = None,
        cwd: str = "",
        cmd: str = "",
    ) -> tuple[int, int, int, str, str]:
        port = self._port
        token = self._token
        if port is None or token is None:
            raise RuntimeError("fast exec daemon is not running")
        token_bytes = token.encode("utf-8")
        cwd_bytes = cwd.encode("utf-8")
        code_bytes = code.encode("utf-8")
        inputs_bytes = json.dumps(
            inputs if inputs is not None else {}, default=str, ensure_ascii=False
        ).encode("utf-8")
        cmd_bytes = cmd.encode("utf-8")
        request = b"".join(
            (
                _REQUEST_MAGIC.pack(_CLIENT_MAGIC, len(token_bytes)),
                token_bytes,
                _REQUEST_BODY.pack(
                    op,
                    timeout_ms,
                    len(cwd_bytes),
                    len(code_bytes),
                    len(inputs_bytes),
                    len(cmd_bytes),
                ),
                cwd_bytes,
                code_bytes,
                inputs_bytes,
                cmd_bytes,
            )
        )
        reader, writer = await asyncio.open_connection(self._host, port)
        try:
            writer.write(request)
            await writer.drain()
            raw_header = await reader.readexactly(_RESPONSE_HEADER.size)
            magic, status, duration_ms, returncode, output_len, error_len = _RESPONSE_HEADER.unpack(
                raw_header
            )
            if magic != _CLIENT_MAGIC:
                raise RuntimeError("invalid response magic from fast exec daemon")
            output = (
                (await reader.readexactly(output_len)).decode("utf-8", errors="replace") if output_len else ""
            )
            error = (
                (await reader.readexactly(error_len)).decode("utf-8", errors="replace") if error_len else ""
            )
            return int(status), int(duration_ms), int(returncode), output, error
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:  # noqa: BLE001 - closed sockets are fine
                pass

    async def _request(
        self,
        op: int,
        *,
        timeout: int | None,
        code: str = "",
        inputs: dict[str, Any] | None = None,
        cwd: str = "",
        cmd: str = "",
    ) -> dict[str, Any]:
        started = time.monotonic()
        timeout_ms = self._timeout_ms(timeout)
        try:
            await self._ensure_started()
        except Exception as exc:  # noqa: BLE001 - structured error, never a crash
            return {
                "error": str(exc),
                "duration_ms": int((time.monotonic() - started) * 1000),
                "startup_failed": True,
            }
        try:
            coro = self._roundtrip(
                op,
                timeout_ms=timeout_ms,
                code=code,
                inputs=inputs,
                cwd=cwd,
                cmd=cmd,
            )
            if timeout_ms > 0:
                status, duration_ms, returncode, output, error = await asyncio.wait_for(
                    coro, timeout=timeout_ms / 1000 + 5.0
                )
            else:
                status, duration_ms, returncode, output, error = await coro
        except (TimeoutError, asyncio.TimeoutError):
            return {
                "status": STATUS_TIMEOUT,
                "returncode": -1,
                "output": "",
                "error": "sandbox timeout",
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        except Exception as exc:  # noqa: BLE001 - transport failure: reset daemon
            await self.aclose()
            return {
                "error": f"fast exec transport failed: {exc}",
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        return {
            "status": status,
            "returncode": returncode,
            "output": output,
            "error": error,
            "duration_ms": int(duration_ms or (time.monotonic() - started) * 1000),
        }

    # ------------------------------------------------------------------ #
    #  Sandbox port
    # ------------------------------------------------------------------ #

    async def run(self, code: str, inputs: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
        workspace = _workspace_root()
        reply = await self._request(
            OP_RUN,
            timeout=timeout,
            code=code,
            inputs=inputs or {},
            cwd=str(workspace) if workspace else "",
        )
        if reply.get("startup_failed"):
            return await self._subprocess_fallback().run(code, inputs=inputs or {}, timeout=timeout)
        if "status" not in reply:
            return reply
        status = reply["status"]
        if status == STATUS_OK:
            try:
                result = json.loads(reply.get("output") or "")
            except Exception:
                return {
                    "error": "fast exec returned an invalid JSON result",
                    "duration_ms": reply.get("duration_ms", 0),
                }
            return {
                "ok": True,
                "result": result,
                "duration_ms": reply.get("duration_ms", 0),
            }
        if status == STATUS_TIMEOUT:
            return {"error": "sandbox timeout", "duration_ms": reply.get("duration_ms", 0)}
        return {
            "error": reply.get("error") or "sandbox execution failed",
            "duration_ms": reply.get("duration_ms", 0),
        }

    async def run_code(self, code: str, timeout: int = 30) -> dict[str, Any]:
        workspace = _workspace_root()
        reply = await self._request(
            OP_RUN_CODE,
            timeout=timeout,
            code=code,
            cwd=str(workspace) if workspace else "",
        )
        if reply.get("startup_failed"):
            return await self._subprocess_fallback().run_code(code, timeout=timeout)
        if "status" not in reply:
            return reply
        status = reply["status"]
        returncode = int(reply.get("returncode", -1))
        output = reply.get("output", "")
        error = reply.get("error", "")
        duration_ms = reply.get("duration_ms", 0)
        if status == STATUS_TIMEOUT:
            error = "sandbox timeout"
        elif status != STATUS_OK:
            error = error or f"Process exited with code {returncode}"
        result: dict[str, Any] = {"output": output, "duration_ms": duration_ms}
        if error:
            result["error"] = error
        return result

    async def run_project(
        self,
        files: dict[str, str],
        test_command: str = "python -m pytest -q",
        timeout: int = 120,
    ) -> dict[str, Any]:
        started = time.monotonic()
        import tempfile

        tmpdir = tempfile.mkdtemp(prefix="nexus-fast-project-")
        try:
            workdir = Path(tmpdir)
            for rel_path, content in files.items():
                target = workdir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            reply = await self._request(
                OP_RUN_COMMAND,
                timeout=timeout,
                cwd=str(workdir),
                cmd=test_command,
            )
        finally:
            await asyncio.to_thread(_cleanup_dir, tmpdir)
        if reply.get("startup_failed"):
            return await self._subprocess_fallback().run_project(
                files, test_command=test_command, timeout=timeout
            )
        if "status" not in reply:
            return reply
        status = reply["status"]
        returncode = int(reply.get("returncode", -1))
        output = reply.get("output", "")
        error = reply.get("error", "")
        if status == STATUS_TIMEOUT:
            return {
                "error": "sandbox timeout",
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        return {
            "output": output[-2000:],
            "error": (error or output)[-2000:] if returncode else "",
            "returncode": returncode,
            "duration_ms": reply.get("duration_ms", 0),
        }
