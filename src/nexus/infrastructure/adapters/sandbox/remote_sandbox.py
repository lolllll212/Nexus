"""Remote HTTP sandbox adapter - eliminates mounting /var/run/docker.sock.

Forwards untrusted code execution over authenticated HTTP JSON RPC to an
isolated sandbox runner (e.g., Firecracker, gVisor, Sysbox, or a dedicated
sandbox microservice). Configured via:

* ``NEXUS_SANDBOX_BACKEND=remote``
* ``NEXUS_REMOTE_SANDBOX_URL=https://sandbox.internal:8080``
* ``NEXUS_REMOTE_SANDBOX_TOKEN=<bearer-secret>`` (optional in local dev)
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

from nexus.domain.ports.sandbox import Sandbox


class RemoteSandbox(Sandbox):
    """Sandbox adapter backed by a remote isolated execution service."""

    def __init__(
        self,
        base_url: str | None = None,
        token: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        raw_url = base_url if base_url is not None else os.getenv("NEXUS_REMOTE_SANDBOX_URL", "")
        self._base_url = raw_url.rstrip("/")
        if not self._base_url:
            raise ValueError("NEXUS_REMOTE_SANDBOX_URL must be set when using RemoteSandbox")
        self._token = token if token is not None else os.getenv("NEXUS_REMOTE_SANDBOX_TOKEN", "").strip()
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _security_metadata(self) -> dict[str, Any]:
        return {
            "backend": "remote",
            "docker_socket_mounted": False,
            "endpoint": self._base_url,
        }

    async def _post(self, path: str, payload: dict[str, Any], timeout: int) -> dict[str, Any]:
        started = time.monotonic()
        url = f"{self._base_url}{path}"
        req_timeout = httpx.Timeout(max(1.0, float(timeout)) + 5.0)
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=req_timeout) as client:
                resp = await client.post(url, json=payload, headers=self._headers())
        except httpx.TimeoutException:
            return {
                "error": "remote sandbox timeout",
                "duration_ms": int((time.monotonic() - started) * 1000),
                "security": self._security_metadata(),
            }
        except httpx.HTTPError as exc:
            return {
                "error": f"remote sandbox unreachable: {exc}",
                "duration_ms": int((time.monotonic() - started) * 1000),
                "security": self._security_metadata(),
            }

        duration_ms = int((time.monotonic() - started) * 1000)
        if resp.status_code >= 400:
            return {
                "error": f"remote sandbox HTTP {resp.status_code}: {resp.text[:1000]}",
                "duration_ms": duration_ms,
                "security": self._security_metadata(),
            }
        try:
            data = resp.json()
        except ValueError:
            return {
                "error": f"remote sandbox returned non-JSON body: {resp.text[:1000]}",
                "duration_ms": duration_ms,
                "security": self._security_metadata(),
            }
        if not isinstance(data, dict):
            return {
                "error": "remote sandbox returned unexpected JSON payload",
                "duration_ms": duration_ms,
                "security": self._security_metadata(),
            }
        data.setdefault("duration_ms", duration_ms)
        data.setdefault("security", self._security_metadata())
        return data

    async def run(self, code: str, inputs: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
        return await self._post(
            "/v1/sandbox/run",
            {"code": code, "inputs": inputs or {}, "timeout": timeout},
            timeout=timeout,
        )

    async def run_code(self, code: str, timeout: int = 30) -> dict[str, Any]:
        return await self._post(
            "/v1/sandbox/run_code",
            {"code": code, "timeout": timeout},
            timeout=timeout,
        )

    async def run_project(
        self, files: dict[str, str], test_command: str = "python -m pytest -q", timeout: int = 120
    ) -> dict[str, Any]:
        return await self._post(
            "/v1/sandbox/run_project",
            {"files": files, "test_command": test_command, "timeout": timeout},
            timeout=timeout,
        )
