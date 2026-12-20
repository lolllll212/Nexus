"""Persistent Python worker for the Rust ``nexus-fast-exec`` daemon.

The daemon owns framing, authentication and timeouts; this process only
executes requests. It duplicates stdin/stdout before rebinding fds 0/1 to the
null device, so user code printing to stdout or writing raw bytes can never
corrupt the protocol channel.

Worker frame format (little-endian):
  request:  op:u8, timeout_ms:u64, cwd_len:u32, code_len:u32,
            inputs_len:u32, cmd_len:u32, cwd, code, inputs(JSON), cmd
  response: status:u8, duration_ms:u64, returncode:i32,
            output_len:u32, error_len:u32, output, error
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import struct
import subprocess
import sys
import time
import traceback

REQUEST_HEADER = struct.Struct("<BQIIII")
RESPONSE_HEADER = struct.Struct("<BQiII")

OP_RUN = 0
OP_RUN_CODE = 1
OP_RUN_COMMAND = 2


def _read_exact(stream, size: int) -> bytes | None:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            return None
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _write_all(stream, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = stream.write(view)
        if written is None or written <= 0:
            raise OSError("short write to protocol channel")
        view = view[written:]


def _write_response(
    stream,
    status: int,
    duration_ms: int,
    returncode: int,
    output: bytes,
    error: bytes,
) -> None:
    header = RESPONSE_HEADER.pack(
        status,
        max(0, int(duration_ms)),
        int(returncode),
        len(output),
        len(error),
    )
    _write_all(stream, header)
    if output:
        _write_all(stream, output)
    if error:
        _write_all(stream, error)


def _run_solve(code: str, inputs_text: str) -> tuple[int, int, str, str]:
    output = io.StringIO()
    try:
        inputs = json.loads(inputs_text) if inputs_text.strip() else {}
        namespace = {"__name__": "__nexus_fast_run__", "__builtins__": __builtins__}
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            exec(compile(code, "<nexus-fast-run>", "exec"), namespace)
            solve = namespace.get("solve")
            if not callable(solve):
                raise RuntimeError("run requires code defining solve(input_data)")
            result = solve(inputs)
        payload = json.dumps(result, default=str, ensure_ascii=False)
        return 0, 0, payload, ""
    except BaseException:  # noqa: BLE001 - SystemExit/KeyboardInterrupt must not kill the worker
        return 1, -1, output.getvalue(), traceback.format_exc()


def _run_code(code: str) -> tuple[int, int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    returncode = 0
    error = ""
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                exec(
                    compile(code, "<nexus-fast-code>", "exec"),
                    {"__name__": "__main__", "__builtins__": __builtins__},
                )
            except SystemExit as exc:
                value = exc.code
                if value is None:
                    returncode = 0
                elif isinstance(value, int):
                    returncode = value
                else:
                    returncode = 1
                    error = str(value)
                if returncode != 0 and not error:
                    error = f"Process exited with code {returncode}"
    except BaseException:  # noqa: BLE001 - report as a normal error result
        returncode = 1
        error = traceback.format_exc()
    stderr_text = stderr.getvalue()
    if stderr_text:
        error = f"{error}\n{stderr_text}" if error else stderr_text
    status = 0 if returncode == 0 else 1
    return status, returncode, stdout.getvalue(), error


def _run_command(cmd: str, cwd: str, timeout_ms: int) -> tuple[int, int, str, str]:
    timeout = timeout_ms / 1000.0 if timeout_ms > 0 else None
    try:
        completed = subprocess.run(
            cmd,
            shell=True,
            cwd=cwd or None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = (exc.stdout or b"").decode("utf-8", errors="replace")
        stderr = (exc.stderr or b"").decode("utf-8", errors="replace")
        message = (
            f"{stderr}\ncommand timed out after {timeout}s"
            if stderr
            else (f"command timed out after {timeout}s")
        )
        return 1, -1, stdout, message
    except BaseException:  # noqa: BLE001 - report as a normal error result
        return 1, -1, "", traceback.format_exc()
    stdout = completed.stdout.decode("utf-8", errors="replace") if completed.stdout else ""
    stderr = completed.stderr.decode("utf-8", errors="replace") if completed.stderr else ""
    status = 0 if completed.returncode == 0 else 1
    return status, completed.returncode, stdout, stderr


def main() -> int:
    proto_in_fd = os.dup(0)
    proto_out_fd = os.dup(1)
    devnull_r = os.open(os.devnull, os.O_RDONLY)
    devnull_w = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull_r, 0)
    os.dup2(devnull_w, 1)
    os.close(devnull_r)
    os.close(devnull_w)
    proto_in = os.fdopen(proto_in_fd, "rb", buffering=0)
    proto_out = os.fdopen(proto_out_fd, "wb", buffering=0)
    sys.argv = ["nexus-fast-worker"]

    while True:
        header = _read_exact(proto_in, REQUEST_HEADER.size)
        if header is None:
            break
        op, timeout_ms, cwd_len, code_len, inputs_len, cmd_len = REQUEST_HEADER.unpack(header)
        cwd_bytes = _read_exact(proto_in, cwd_len)
        code_bytes = _read_exact(proto_in, code_len)
        inputs_bytes = _read_exact(proto_in, inputs_len)
        cmd_bytes = _read_exact(proto_in, cmd_len)
        if cwd_bytes is None or code_bytes is None or inputs_bytes is None or cmd_bytes is None:
            break
        cwd = cwd_bytes.decode("utf-8", errors="replace")
        code = code_bytes.decode("utf-8", errors="replace")
        inputs_text = inputs_bytes.decode("utf-8", errors="replace")
        cmd = cmd_bytes.decode("utf-8", errors="replace")

        saved_cwd: str | None = None
        saved_path = list(sys.path)
        saved_argv = list(sys.argv)
        started = time.perf_counter()
        try:
            if cwd:
                try:
                    saved_cwd = os.getcwd()
                except OSError:
                    saved_cwd = None
                try:
                    os.chdir(cwd)
                except OSError:
                    pass
            if op == OP_RUN:
                status, returncode, output, error = _run_solve(code, inputs_text)
            elif op == OP_RUN_CODE:
                status, returncode, output, error = _run_code(code)
            elif op == OP_RUN_COMMAND:
                status, returncode, output, error = _run_command(cmd, cwd, timeout_ms)
            else:
                status, returncode, output, error = 1, -1, "", f"unknown op {op}"
        except BaseException:  # noqa: BLE001 - never let a request kill the worker loop
            status, returncode, output, error = 1, -1, "", traceback.format_exc()
        finally:
            try:
                if saved_cwd:
                    os.chdir(saved_cwd)
            except OSError:
                pass
            sys.path[:] = saved_path
            sys.argv[:] = saved_argv
        duration_ms = int((time.perf_counter() - started) * 1000)
        output_bytes = output.encode("utf-8", errors="replace") if isinstance(output, str) else output
        error_bytes = error.encode("utf-8", errors="replace") if isinstance(error, str) else error
        _write_response(proto_out, status, duration_ms, returncode, output_bytes, error_bytes)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
