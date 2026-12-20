"""Subprocess sandbox adapter - runs untrusted code in an isolated child process."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from nexus.domain.ports.sandbox import Sandbox
from nexus.infrastructure.adapters.sandbox.limits import wait_timeout


def _workspace_root() -> Path | None:
    """The configured workspace root, or None when it is not a directory.

    Same knob as ``extended_tools.get_workspace_root``
    (``NEXUS_WORKSPACE_ROOT``, default: the process working directory).
    """
    try:
        root = Path(os.getenv("NEXUS_WORKSPACE_ROOT", ".")).resolve()
    except (OSError, RuntimeError):
        return None
    return root if root.is_dir() else None


def _indent(code: str, spaces: int) -> str:
    return "\n".join(" " * spaces + line if line.strip() else line for line in code.splitlines())


def _cleanup_temp_dir(tmpdir: str, max_retries: int = 5, delay: float = 0.1) -> None:
    """Clean up temp directory with retry for Windows file locking (WinError 32)."""
    for attempt in range(max_retries):
        try:
            shutil.rmtree(tmpdir, ignore_errors=False)
            return
        except (PermissionError, OSError):
            if attempt == max_retries - 1:
                # Last attempt: ignore errors
                shutil.rmtree(tmpdir, ignore_errors=True)
                return
            time.sleep(delay * (attempt + 1))


class SubprocessSandbox(Sandbox):
    """
    Runs code via `exec` in a subprocess with resource limits.
    For production, swap for Docker/Firecracker isolation.
    """

    def __init__(self, python_bin: str = "python") -> None:
        self._python_bin = python_bin

    async def run(self, code: str, inputs: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
        started = time.monotonic()
        inputs = inputs or {}

        script = (
            "import json, sys, traceback\n"
            "def solve(input_data):\n" + _indent(code, 4) + "\n"
            "try:\n"
            "    result = solve(json.loads(sys.argv[1]))\n"
            "    print(json.dumps({'ok': True, 'result': result}))\n"
            "except Exception:\n"
            "    print(json.dumps({'ok': False, 'error': traceback.format_exc()}))\n"
        )

        # Use a unique temp directory and ensure file is closed before subprocess starts
        # to avoid WinError 32 (file locked by another process) on Windows.
        tmpdir = tempfile.mkdtemp(prefix="nexus-subproc-")
        try:
            script_path = Path(tmpdir) / "runner.py"
            script_path.write_text(script, encoding="utf-8")
            # Ensure the file handle is closed before spawning the subprocess
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._python_bin,
                    str(script_path),
                    json.dumps(inputs, ensure_ascii=False),
                    cwd=tmpdir,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_timeout(timeout))
            except TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return {"error": "sandbox timeout", "duration_ms": int((time.monotonic() - started) * 1000)}
            except Exception as e:
                return {
                    "error": f"subprocess spawn failed: {e}",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                }
        finally:
            # Clean up temp directory with retry for Windows file locking
            _cleanup_temp_dir(tmpdir)

        # Decode with error handling to avoid UnicodeDecodeError
        stderr_text = stderr.decode(errors="replace") if stderr else ""
        if stderr_text:
            return {"error": stderr_text[:2000], "duration_ms": int((time.monotonic() - started) * 1000)}

        stdout_text = stdout.decode(errors="replace") if stdout else ""
        try:
            result = json.loads(stdout_text)
        except Exception:
            return {"error": stdout_text[:2000], "duration_ms": int((time.monotonic() - started) * 1000)}

        result["duration_ms"] = int((time.monotonic() - started) * 1000)
        return result

    async def run_code(self, code: str, timeout: int = 30) -> dict[str, Any]:
        """Execute raw python code in a subprocess rooted at the workspace.

        The *script* lives in a temporary directory (so the interpreter has a
        clean place to write its own files), but the working directory is the
        workspace root - the same root the file tools use and the same root
        the agent is told about as the current workspace. Running in a temp
        dir instead meant a project-relative path (`data/stm-demo/test_money.py`)
        never resolved, and the agent's own "run the tests" call reported
        "no tests ran" - a false negative that looks like a broken test suite.

        The canonical workspace root lives in
        ``nexus.infrastructure.adapters.execution.extended_tools.get_workspace_root``
        (the same ``NEXUS_WORKSPACE_ROOT`` knob); it is read here directly to
        avoid importing the tool registry from the sandbox.
        """
        started = time.monotonic()
        tmpdir = tempfile.mkdtemp(prefix="nexus-subproc-run-")
        workdir = _workspace_root() or tmpdir
        try:
            script_path = Path(tmpdir) / "script.py"
            script_path.write_text(code, encoding="utf-8")
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._python_bin,
                    str(script_path),
                    cwd=str(workdir),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_timeout(timeout))
            except TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return {
                    "output": "",
                    "error": "sandbox timeout",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                }
            except Exception as e:
                return {
                    "output": "",
                    "error": str(e),
                    "duration_ms": int((time.monotonic() - started) * 1000),
                }
        finally:
            _cleanup_temp_dir(tmpdir)

        out_str = stdout.decode(errors="replace")
        err_str = stderr.decode(errors="replace")
        elapsed = int((time.monotonic() - started) * 1000)
        ret = {"output": out_str, "duration_ms": elapsed}
        if proc.returncode != 0 or err_str:
            ret["error"] = err_str or f"Process exited with code {proc.returncode}"
        return ret

    async def run_project(
        self, files: dict[str, str], test_command: str = "python -m pytest -q", timeout: int = 120
    ) -> dict[str, Any]:
        started = time.monotonic()

        tmpdir = tempfile.mkdtemp(prefix="nexus-project-")
        try:
            workdir = Path(tmpdir)
            for rel_path, content in files.items():
                target = workdir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

            # ``test_command`` is a shell command string (the Docker sandbox
            # runs it through ``sh -c``); execute it the same way here so
            # quoted interpreter paths survive intact.
            try:
                proc = await asyncio.create_subprocess_shell(
                    test_command,
                    cwd=str(workdir),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_timeout(timeout))
            except TimeoutError:
                return {"error": "sandbox timeout", "duration_ms": int((time.monotonic() - started) * 1000)}
            except Exception as e:
                return {
                    "error": f"subprocess spawn failed: {e}",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                }
        finally:
            _cleanup_temp_dir(tmpdir)

        stdout_text = stdout.decode(errors="replace") if stdout else ""
        stderr_text = stderr.decode(errors="replace") if stderr else ""
        return {
            "output": stdout_text[-2000:],
            "error": (stderr_text or stdout_text)[-2000:] if proc.returncode else "",
            "returncode": proc.returncode,
            "duration_ms": int((time.monotonic() - started) * 1000),
        }
