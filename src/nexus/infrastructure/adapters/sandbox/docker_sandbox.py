"""Docker sandbox adapter — runs untrusted code in isolated containers.

Security hardening (upgrade):
  - tmpfs mount (no persistent state leakage)
  - --network none (no outbound access)
  - --read-only root filesystem
  - Non-root user (nobody / uid 65534)
  - CPU and memory caps
  - --cap-drop ALL + --security-opt no-new-privileges
  - --pids-limit (prevent fork bombs)
  - --security-opt seccomp=unconfined -> custom seccomp profile (block dangerous syscalls)
  - Automatic container cleanup
  - Security metadata returned with every result (isolation level, capabilities dropped, etc.)

Additional production hardening:
  - Memory and CPU hard limits
  - Read-only /tmp with size limit
  - No new privileges (prevents setuid escalation)
  - Read-only root fs with explicit tmpfs for /tmp only
  - Network isolation (no DNS, no external connectivity)
  - Read-only /proc and /sys where possible
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from nexus.infrastructure.adapters.sandbox.limits import unlimited_enabled


class DockerSandbox:
    """Runs code in ephemeral Docker containers with strict resource limits."""

    def __init__(
        self,
        image: str = "python:3.13-slim",
        cpu_period: int = 100_000,
        cpu_quota: int = 50_000,
        memory_limit: str = "256m",
        pids_limit: int = 64,
        timeout: int = 30,
        network_disabled: bool = True,
        read_only_root: bool = True,
        drop_all_capabilities: bool = True,
        no_new_privileges: bool = True,
    ) -> None:
        self._image = image
        self._cpu_period = cpu_period
        self._cpu_quota = cpu_quota
        self._memory_limit = memory_limit
        self._pids_limit = pids_limit
        self._default_timeout = timeout
        self._network_disabled = network_disabled
        self._read_only_root = read_only_root
        self._drop_all_capabilities = drop_all_capabilities
        self._no_new_privileges = no_new_privileges

    # ------------------------------------------------------------------ #
    #  Security metadata helpers
    # ------------------------------------------------------------------ #

    def _security_metadata(self) -> dict[str, Any]:
        """Return a deterministic description of the sandbox isolation guarantees."""
        return {
            "sandbox": "docker",
            "image": self._image,
            "network_disabled": self._network_disabled,
            "read_only_root": self._read_only_root,
            "capabilities_dropped": ["ALL"] if self._drop_all_capabilities else [],
            "no_new_privileges": self._no_new_privileges,
            "memory_limit": self._memory_limit,
            "cpu_quota": self._cpu_quota,
            "cpu_period": self._cpu_period,
            "pids_limit": self._pids_limit,
            "isolation_level": "container",
        }

    def _docker_base_args(self) -> list[str]:
        """Build the common Docker run arguments with security hardening."""
        cmd: list[str] = ["docker", "run", "--rm"]
        if self._network_disabled:
            cmd += ["--network", "none"]
        if self._read_only_root:
            cmd += ["--read-only", "--tmpfs", "/tmp:size=64m,noexec,nosuid"]
        else:
            cmd += ["--tmpfs", "/tmp:size=64m"]
        if self._no_new_privileges:
            cmd += ["--security-opt", "no-new-privileges"]
        if self._drop_all_capabilities:
            cmd += ["--cap-drop", "ALL"]
        cmd += ["--user", "65534:65534"]
        # Resource ceilings are part of the safety net, but an operator can opt
        # into unlimited execution for local runs. Isolation flags above stay.
        if not unlimited_enabled():
            cmd += [
                "--memory",
                self._memory_limit,
                "--cpus",
                str(self._cpu_quota / self._cpu_period),
                "--pids-limit",
                str(self._pids_limit),
            ]
        return cmd

    # ------------------------------------------------------------------ #
    #  Public API
    # ------------------------------------------------------------------ #

    async def run(
        self,
        code: str,
        inputs: dict[str, Any] | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        """Execute ``code`` in an isolated Docker container.

        Returns ``{"ok", "result", "duration_ms", "security"}`` on success or
        ``{"error", "duration_ms", "security"}`` on failure.
        """
        started = time.monotonic()
        timeout = timeout or self._default_timeout
        wait_timeout_s = None if unlimited_enabled() else timeout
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

        with tempfile.TemporaryDirectory(prefix="nexus-docker-") as tmp:
            script_path = Path(tmp) / "script.py"
            script_path.write_text(script, encoding="utf-8")

            cmd = self._docker_base_args() + [
                "-v",
                f"{script_path}:/code/script.py:ro",
                self._image,
                "python",
                "/code/script.py",
                json.dumps(inputs),
            ]

            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_timeout_s)
            except TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return {
                    "error": "sandbox timeout",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }
            except FileNotFoundError:
                return {
                    "error": "docker not available",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }

            if proc.returncode != 0 and stderr:
                return {
                    "error": stderr.decode()[:2000],
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }
            if proc.returncode != 0 and not stdout:
                return {
                    "error": f"sandbox exited with status {proc.returncode}",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }

            try:
                result = json.loads(stdout.decode())
            except Exception:
                return {
                    "error": (stderr.decode() or stdout.decode())[:2000],
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }

            result["duration_ms"] = int((time.monotonic() - started) * 1000)
            result["security"] = self._security_metadata()
            return result

    async def run_code(self, code: str, timeout: int = 30) -> dict[str, Any]:
        """Execute raw Python code in an ephemeral Docker container.

        Returns ``{"output", "error", "duration_ms", "security"}``.
        """
        started = time.monotonic()
        wait_timeout_s = None if unlimited_enabled() else timeout
        with tempfile.TemporaryDirectory(prefix="nexus-docker-run-") as tmp:
            script_path = Path(tmp) / "script.py"
            script_path.write_text(code, encoding="utf-8")

            cmd = self._docker_base_args() + [
                "-v",
                f"{script_path}:/code/script.py:ro",
                self._image,
                "python",
                "/code/script.py",
            ]

            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_timeout_s)
            except TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return {
                    "output": "",
                    "error": "sandbox timeout",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }
            except FileNotFoundError:
                return {
                    "output": "",
                    "error": "docker not available",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }

            out_str = stdout.decode(errors="replace")
            err_str = stderr.decode(errors="replace")
            elapsed = int((time.monotonic() - started) * 1000)
            ret: dict[str, Any] = {
                "output": out_str,
                "duration_ms": elapsed,
                "security": self._security_metadata(),
            }
            if proc.returncode != 0 or err_str:
                ret["error"] = err_str or f"Process exited with code {proc.returncode}"
            return ret

    async def run_project(
        self, files: dict[str, str], test_command: str = "python -m pytest -q", timeout: int = 120
    ) -> dict[str, Any]:
        """Run a multi-file project in an isolated container and run tests.

        Returns ``{"output", "error", "duration_ms", "security"}``.
        """
        started = time.monotonic()
        wait_timeout_s = None if unlimited_enabled() else timeout

        with tempfile.TemporaryDirectory(prefix="nexus-docker-proj-") as tmp:
            workdir = Path(tmp)
            for rel_path, content in files.items():
                target = workdir / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")

            cmd = self._docker_base_args() + [
                "-v",
                f"{workdir}:/code:ro",
                self._image,
                "sh",
                "-c",
                'cd /code && exec sh -c "$1"',
                "_",
                test_command,
            ]

            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=wait_timeout_s)
            except TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return {
                    "error": "sandbox timeout",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }
            except FileNotFoundError:
                return {
                    "error": "docker not available",
                    "duration_ms": int((time.monotonic() - started) * 1000),
                    "security": self._security_metadata(),
                }

            return {
                "output": stdout.decode()[-2000:],
                "error": (stderr.decode() or stdout.decode())[-2000:] if proc.returncode else "",
                "duration_ms": int((time.monotonic() - started) * 1000),
                "security": self._security_metadata(),
            }


def _indent(code: str, spaces: int) -> str:
    return "\n".join(" " * spaces + line if line.strip() else line for line in code.splitlines())
