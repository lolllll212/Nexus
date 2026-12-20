"""Programmatic tool calling - one bounded script that calls NEXUS tools.

The ReAct loop pays one LLM round-trip per tool call. A five-file edit and
verify job therefore costs ten to seventeen completions and most of a minute.
This module lets the model write *one* short script instead: the script runs in
the workspace, calls the same registered tools through a localhost RPC bridge,
filters data in Python, and prints only the summary the model needs. The turn
then costs two or three completions instead of a dozen.

Security boundaries live on the host, never in the script:

* only an explicit allowlist of workspace read/write/verify tools can be called;
* the existing executor still enforces approvals - a call that needs approval
  comes back as a structured error and is never bypassed;
* at most ``MAX_SUB_CALLS_PER_SCRIPT`` tool calls run per script;
* the whole script has a wall-clock timeout (``NEXUS_TOOL_SCRIPT_TIMEOUT`` is
  not needed: the tool's ``timeout_s`` parameter is clamped to 30 seconds);
* stdout is truncated so bulk file contents cannot flood the model's context.

The RPC endpoint binds ``127.0.0.1`` on an ephemeral port and requires a random
per-run token. Nothing about the bridge is trusted to the script.
"""

from __future__ import annotations

import asyncio
import contextvars
import hmac
import json
import os
import secrets
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

from nexus.domain.value_objects.execution_quality import tool_result_failed
from nexus.infrastructure.adapters.sandbox.limits import (
    byte_limit,
    output_char_limit,
    script_timeout,
    sub_call_limit,
)

MAX_SUB_CALLS_PER_SCRIPT = 20
MAX_SCRIPT_TIMEOUT_SECONDS = 30
DEFAULT_SCRIPT_TIMEOUT_SECONDS = 30
MAX_SCRIPT_OUTPUT_CHARS = 6000
MAX_BRIDGE_REQUEST_BYTES = 1_000_000
MAX_BRIDGE_RESULT_BYTES = 4_000_000

# Read/write/verify tools only. ``run_shell`` and the desktop tools are absent
# on purpose: a script is for workspace work, not for escaping the sandbox.
ALLOWED_SCRIPT_TOOLS = frozenset(
    {
        "batch_edit_files",
        "code_diagnostics",
        "edit_file",
        "file_outline",
        "find_files",
        "find_symbol",
        "grep",
        "list_directory",
        "project_checks",
        "pytest_runner",
        "read_file",
        "read_files",
        "run_python",
        "write_file",
        "write_files",
    }
)

ToolInvoker = Callable[[str, dict[str, Any]], Awaitable[Any]]
EventSink = Callable[[dict[str, Any]], Awaitable[None]]

_EVENT_SINK: contextvars.ContextVar[EventSink | None] = contextvars.ContextVar(
    "nexus_tool_script_event_sink", default=None
)


def set_event_sink(sink: EventSink | None) -> contextvars.Token:
    """Bind the live SSE sink for the current turn (context-local)."""
    return _EVENT_SINK.set(sink)


def reset_event_sink(token: contextvars.Token) -> None:
    _EVENT_SINK.reset(token)


def _truncate(text: str, limit: int | None = None) -> str:
    if limit is None:
        limit = output_char_limit(MAX_SCRIPT_OUTPUT_CHARS)
    if limit is None or len(text) <= limit:
        return text
    head = text[:limit]
    boundary = head.rfind("\n")
    if boundary > limit // 2:
        head = head[:boundary]
    return (
        f"{head}\n...[truncated {len(text) - len(head)} chars of script output; "
        "print only the summary you need]"
    )


def _workspace_root() -> Path | None:
    """The configured workspace root (same knob as the file tools)."""
    try:
        root = Path(os.getenv("NEXUS_WORKSPACE_ROOT", ".")).resolve()
    except (OSError, RuntimeError):
        return None
    return root if root.is_dir() else None


def _clamp_timeout(value: Any) -> int | None:
    return script_timeout(value, DEFAULT_SCRIPT_TIMEOUT_SECONDS, MAX_SCRIPT_TIMEOUT_SECONDS)


def _json_safe(value: Any) -> Any:
    """Convert a tool result to plain JSON types (never fail the bridge)."""
    try:
        encoded = json.dumps(value, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)
    limit = byte_limit(MAX_BRIDGE_RESULT_BYTES)
    if limit is not None and len(encoded) > limit:
        return {
            "error": (
                f"tool result is {len(encoded)} bytes, above the "
                f"{limit}-byte bridge limit; ask for less data"
            )
        }
    return json.loads(encoded)


_HELPER_SOURCE = '''"""Workspace tools available to a NEXUS programmatic-tool script.

The host enforces the allowlist, approval gate, sub-call cap and timeout. This
module only forwards calls; it cannot widen what the host will run.
"""

from __future__ import annotations

import json
import os
import socket


class NexusToolError(RuntimeError):
    """A tool call was refused or failed; the message is the real reason."""

    def __init__(self, tool, message, *, result=None, approval_required=False):
        super().__init__(f"{tool}: {message}")
        self.tool = tool
        self.result = result
        self.approval_required = approval_required


def _bridge(tool, kwargs):
    host = os.environ.get("NEXUS_TOOL_BRIDGE_HOST", "127.0.0.1")
    port = int(os.environ["NEXUS_TOOL_BRIDGE_PORT"])
    token = os.environ["NEXUS_TOOL_BRIDGE_TOKEN"]
    timeout = float(os.environ.get("NEXUS_TOOL_BRIDGE_TIMEOUT", "30")) or None
    request = json.dumps(
        {"token": token, "tool": tool, "kwargs": dict(kwargs or {})},
        ensure_ascii=False,
        default=str,
    ).encode("utf-8") + b"\\n"

    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(request)
        chunks = []
        total = 0
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if timeout is not None and total > 8_000_000:
                raise NexusToolError(tool, "bridge response exceeded 8 MB")
            if chunks[-1].endswith(b"\\n"):
                break

    raw = b"".join(chunks).strip()
    if not raw:
        raise NexusToolError(tool, "the tool bridge returned nothing")
    response = json.loads(raw.decode("utf-8"))
    if not response.get("ok"):
        raise NexusToolError(
            tool,
            response.get("error") or "tool call failed",
            result=response.get("result"),
            approval_required=bool(response.get("approval_required")),
        )
    return response.get("result")


def call(tool, **kwargs):
    """Call an allowlisted NEXUS tool and return its result."""
    return _bridge(tool, kwargs)


def read_file(path, **kwargs):
    return call("read_file", path=path, **kwargs)


def read_files(paths, **kwargs):
    return call("read_files", paths=paths, **kwargs)


def write_file(path, content, **kwargs):
    return call("write_file", path=path, content=content, **kwargs)


def write_files(files, **kwargs):
    return call("write_files", files=files, **kwargs)


def edit_file(path, old_text, new_text, **kwargs):
    return call("edit_file", path=path, old_text=old_text, new_text=new_text, **kwargs)


def batch_edit_files(edits, **kwargs):
    return call("batch_edit_files", edits=edits, **kwargs)


def list_directory(path=".", **kwargs):
    return call("list_directory", path=path, **kwargs)


def grep(pattern, path=".", **kwargs):
    return call("grep", pattern=pattern, path=path, **kwargs)


def find_files(pattern="*", path=".", **kwargs):
    return call("find_files", pattern=pattern, path=path, **kwargs)


def find_symbol(symbol, path=".", **kwargs):
    return call("find_symbol", symbol=symbol, path=path, **kwargs)


def file_outline(path, **kwargs):
    return call("file_outline", path=path, **kwargs)


def run_python(code, timeout=30):
    return call("run_python", code=code, timeout=timeout)


def pytest_runner(**kwargs):
    return call("pytest_runner", **kwargs)


def project_checks(**kwargs):
    return call("project_checks", **kwargs)


def code_diagnostics(**kwargs):
    return call("code_diagnostics", **kwargs)
'''


class _BridgeState:
    """Mutable per-run bridge state shared by the host connection handler."""

    def __init__(self, *, token: str, invoker: ToolInvoker, deadline: float | None) -> None:
        self.token = token
        self.invoker = invoker
        self.deadline = deadline
        self.sub_calls: list[dict[str, Any]] = []
        self.hard_errors: list[str] = []
        self.unauthorized_attempts = 0
        self.sub_call_limit = sub_call_limit(MAX_SUB_CALLS_PER_SCRIPT)

    def _remaining(self) -> float | None:
        if self.deadline is None:
            return None
        return max(0.1, self.deadline - time.monotonic())

    async def _emit(self, event: dict[str, Any]) -> None:
        sink = _EVENT_SINK.get()
        if sink is None:
            return
        try:
            await sink(event)
        except Exception:  # noqa: BLE001 - telemetry must never break a tool call
            pass

    async def handle(self, request: Any) -> dict[str, Any]:
        if not isinstance(request, dict):
            return {"ok": False, "error": "bridge request must be a JSON object"}

        token = request.get("token")
        if not isinstance(token, str) or not hmac.compare_digest(token, self.token):
            self.unauthorized_attempts += 1
            self.hard_errors.append("bridge request rejected: invalid auth token")
            return {"ok": False, "error": "unauthorized bridge request"}

        tool = request.get("tool")
        kwargs = request.get("kwargs")
        if not isinstance(tool, str) or not tool:
            return {"ok": False, "error": "bridge request must name a tool"}
        if kwargs is None:
            kwargs = {}
        if not isinstance(kwargs, dict):
            return {"ok": False, "error": "kwargs must be a JSON object"}

        if tool not in ALLOWED_SCRIPT_TOOLS:
            error = (
                f"tool {tool!r} is not available inside run_tool_script; "
                "use one of the workspace read/write/verify tools"
            )
            self.hard_errors.append(error)
            await self._emit(
                {
                    "type": "tool_script",
                    "phase": "end",
                    "tool": tool,
                    "ok": False,
                    "error": error,
                    "ts": time.time(),
                }
            )
            return {"ok": False, "error": error}

        if len(self.sub_calls) >= self.sub_call_limit:
            error = f"run_tool_script limit reached: at most {self.sub_call_limit} " "tool calls per script"
            self.hard_errors.append(error)
            await self._emit(
                {
                    "type": "tool_script",
                    "phase": "end",
                    "tool": tool,
                    "ok": False,
                    "error": error,
                    "ts": time.time(),
                }
            )
            return {"ok": False, "error": error}

        # Reserve the slot before the first await: concurrent requests from
        # script threads must not all pass the cap check and then append.
        index = len(self.sub_calls)
        entry: dict[str, Any] = {"tool": tool, "ok": False, "duration_ms": 0}
        self.sub_calls.append(entry)
        await self._emit(
            {
                "type": "tool_script",
                "phase": "start",
                "tool": tool,
                "index": index,
                "ts": time.time(),
            }
        )
        started = time.monotonic()
        result: Any = None
        error = ""
        try:
            if self.deadline is None:
                result = await self.invoker(tool, kwargs)
            else:
                result = await asyncio.wait_for(self.invoker(tool, kwargs), self._remaining())
            ok = not tool_result_failed(result)
            if not ok:
                if isinstance(result, dict):
                    error = str(result.get("error") or result.get("message") or "tool failed")
                else:
                    error = str(result)[:500] or "tool failed"
        except (TimeoutError, asyncio.TimeoutError):
            ok = False
            error = f"tool {tool!r} exceeded the script's remaining wall-clock budget"
        except Exception as exc:  # noqa: BLE001 - report the failure to the script
            ok = False
            error = f"{type(exc).__name__}: {exc}"

        duration_ms = int((time.monotonic() - started) * 1000)
        entry.update({"tool": tool, "ok": ok, "duration_ms": duration_ms})
        if not ok and error:
            entry["error"] = error[:500]
        await self._emit(
            {
                "type": "tool_script",
                "phase": "end",
                "tool": tool,
                "index": index,
                "ok": ok,
                "duration_ms": duration_ms,
                "ts": time.time(),
            }
        )

        approval_required = isinstance(result, dict) and bool(result.get("approval_required"))
        response: dict[str, Any] = {
            "ok": ok,
            "result": _json_safe(result),
            "error": None if ok else (error or "tool failed"),
        }
        if approval_required:
            response["approval_required"] = True
        return response


async def _serve_bridge(state: _BridgeState, writers: set[asyncio.StreamWriter]) -> None:
    async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writers.add(writer)
        try:
            try:
                raw = await asyncio.wait_for(reader.readline(), timeout=state._remaining())
            except (TimeoutError, asyncio.TimeoutError):
                return
            request_limit = byte_limit(MAX_BRIDGE_REQUEST_BYTES)
            if not raw or (request_limit is not None and len(raw) > request_limit):
                return
            try:
                request = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                request = None
            response = await state.handle(request)
            writer.write(json.dumps(response, ensure_ascii=False, default=str).encode("utf-8") + b"\n")
            await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            writers.discard(writer)
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001 - closed sockets are fine
                pass

    server = await asyncio.start_server(_handle, host="127.0.0.1", port=0)
    state.server = server  # type: ignore[attr-defined]
    sockets = server.sockets or []
    if not sockets:
        server.close()
        await server.wait_closed()
        raise RuntimeError("could not bind the tool bridge")
    state.port = int(sockets[0].getsockname()[1])  # type: ignore[attr-defined]
    async with server:
        await server.serve_forever()


def _cleanup(tmpdir: str) -> None:
    for attempt in range(5):
        try:
            shutil.rmtree(tmpdir, ignore_errors=False)
            return
        except OSError:
            if attempt == 4:
                shutil.rmtree(tmpdir, ignore_errors=True)
                return
            time.sleep(0.1 * (attempt + 1))


async def run_tool_script(
    code: str,
    *,
    timeout_s: int | str | None = DEFAULT_SCRIPT_TIMEOUT_SECONDS,
    invoker: ToolInvoker,
) -> dict[str, Any]:
    """Run ``code`` in the workspace with host-mediated tool calls.

    Returns ``{"output", "duration_ms", "sub_calls"}`` and adds ``"error"`` only
    when the script exited non-zero, timed out, raised, or hit a hard bridge
    error. A successful run whose stdout prints an expected ``ValueError:``
    therefore stays a success, matching the quality gate's definition.
    """
    started = time.monotonic()
    timeout = _clamp_timeout(timeout_s)
    state = _BridgeState(
        token=secrets.token_urlsafe(32),
        invoker=invoker,
        deadline=None if timeout is None else time.monotonic() + timeout,
    )

    def payload(output: str = "", error: str = "") -> dict[str, Any]:
        result: dict[str, Any] = {
            "output": _truncate(output),
            "duration_ms": int((time.monotonic() - started) * 1000),
            "sub_calls": state.sub_calls,
        }
        if error:
            result["error"] = error
        return result

    if not isinstance(code, str) or not code.strip():
        return payload(error="code is required: write a short Python script")
    code_limit = output_char_limit(200_000)
    if code_limit is not None and len(code) > code_limit:
        return payload(error="code is too long; keep the script under 200,000 characters")

    workspace = _workspace_root()
    if workspace is None:
        return payload(error="workspace root is not a directory")

    tmpdir = tempfile.mkdtemp(prefix="nexus-tool-script-")
    server_task: asyncio.Task | None = None
    writers: set[asyncio.StreamWriter] = set()
    try:
        (Path(tmpdir) / "nexus_tools.py").write_text(_HELPER_SOURCE, encoding="utf-8")
        script_path = Path(tmpdir) / "script.py"
        script_path.write_text(code, encoding="utf-8")

        server_task = asyncio.create_task(_serve_bridge(state, writers))
        # Yield once so the listening socket exists before the child starts.
        for _ in range(200):
            if getattr(state, "port", None):
                break
            await asyncio.sleep(0.01)
        port = getattr(state, "port", None)
        if not port:
            return payload(error="could not start the tool bridge")

        env = dict(os.environ)
        env["PYTHONPATH"] = str(tmpdir) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        env["NEXUS_TOOL_BRIDGE_HOST"] = "127.0.0.1"
        env["NEXUS_TOOL_BRIDGE_PORT"] = str(port)
        env["NEXUS_TOOL_BRIDGE_TOKEN"] = state.token
        env["NEXUS_TOOL_BRIDGE_TIMEOUT"] = "0" if timeout is None else str(timeout + 5)
        env.setdefault("PYTHONIOENCODING", "utf-8")

        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-B",
            "-u",
            str(script_path),
            cwd=str(workspace),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout = b""
        stderr = b""
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            returncode = proc.returncode
            timed_out = False
        except (TimeoutError, asyncio.TimeoutError):
            timed_out = True
            try:
                proc.kill()
            except Exception:  # noqa: BLE001 - already gone
                pass
            try:
                await asyncio.wait_for(proc.communicate(), timeout=5)
            except Exception:  # noqa: BLE001 - best-effort drain
                pass
            returncode = -1

        out_text = stdout.decode(errors="replace") if stdout else ""
        err_text = stderr.decode(errors="replace") if stderr else ""

        if timed_out:
            return payload(
                output=out_text,
                error=f"script timed out after {timeout}s",
            )
        if state.hard_errors:
            return payload(output=out_text, error=state.hard_errors[0])
        if returncode != 0:
            detail = err_text.strip() or f"script exited with code {returncode}"
            return payload(output=out_text, error=detail[-2000:])
        return payload(output=out_text)
    except Exception as exc:  # noqa: BLE001 - structured error, never a crash
        return payload(error=f"{type(exc).__name__}: {exc}")
    finally:
        for writer in list(writers):
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass
        if server_task is not None:
            server_task.cancel()
            await asyncio.gather(server_task, return_exceptions=True)
        await asyncio.to_thread(_cleanup, tmpdir)
