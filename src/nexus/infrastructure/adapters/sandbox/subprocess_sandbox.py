"""Subprocess sandbox adapter - runs untrusted code in an isolated child process."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from nexus.domain.ports.sandbox import Sandbox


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

        with tempfile.TemporaryDirectory(prefix="nexus-subproc-") as tmp:
            script_path = Path(tmp) / "runner.py"
            script_path.write_text(script, encoding="utf-8")
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._python_bin,
                    str(script_path),
                    json.dumps(inputs),
                    cwd=tmp,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return {"error": "sandbox timeout", "duration_ms": int((time.monotonic() - started) * 1000)}

        if stderr:
            return {"error": stderr.decode()[:2000], "duration_ms": int((time.monotonic() - started) * 1000)}

        try:
            result = json.loads(stdout.decode())
        except Exception:
            return {"error": stdout.decode()[:2000], "duration_ms": int((time.monotonic() - started) * 1000)}

        result["duration_ms"] = int((time.monotonic() - started) * 1000)
        return result

    async def run_code(self, code: str, timeout: int = 30) -> dict[str, Any]:
        """Execute raw python code in a temporary directory subprocess."""
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="nexus-subproc-run-") as tmp:
            script_path = Path(tmp) / "script.py"
            script_path.write_text(code, encoding="utf-8")
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._python_bin,
                    str(script_path),
                    cwd=tmp,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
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

        with tempfile.TemporaryDirectory(prefix="nexus-project-") as tmp:
            workdir = Path(tmp)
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
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            except TimeoutError:
                return {"error": "sandbox timeout", "duration_ms": int((time.monotonic() - started) * 1000)}

            return {
                "output": stdout.decode()[-2000:],
                "error": (stderr.decode() or stdout.decode())[-2000:] if proc.returncode else "",
                "returncode": proc.returncode,
                "duration_ms": int((time.monotonic() - started) * 1000),
            }


def _indent(code: str, spaces: int) -> str:
    return "\n".join(" " * spaces + line if line.strip() else line for line in code.splitlines())
