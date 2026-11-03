"""Stdio-based MCP client adapter.

Connects to third-party MCP servers (Filesystem, GitHub, Slack, etc.) over
standard input/output using the MCP JSON-RPC 2.0 protocol. Each server runs
as a child process; NEXUS sends initialized + tools/list + tools/call messages
and parses the responses.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from pathlib import Path
from typing import Any

from nexus.domain.ports.mcp_client import MCPClient, MCPError

logger = logging.getLogger("nexus.mcp.client")


class StdioMCPClient(MCPClient):
    """MCP client over stdio for a child-process server.

    Spawns the server command as a subprocess and speaks MCP JSON-RPC 2.0
    over its stdin/stdout. Supports the standard initialize handshake,
    tools/list discovery, and tools/call execution.
    """

    def __init__(
        self,
        command: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        cwd: str | Path | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._command = command
        self._args = args or []
        self._env = env
        self._cwd = str(cwd) if cwd else None
        self._timeout = timeout
        self._proc: subprocess.Popen[str] | None = None
        self._initialized = False
        self._lock = asyncio.Lock()
        self._next_id = 1

    async def list_tools(self) -> list[dict[str, Any]]:
        """Return the list of tools offered by the connected MCP server."""
        await self._ensure_initialized()
        result = await self._request("tools/list", {})
        tools = result.get("tools", [])
        return tools if isinstance(tools, list) else []

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Call one tool on the connected MCP server."""
        await self._ensure_initialized()
        result = await self._request(
            "tools/call",
            {"name": name, "arguments": arguments},
        )
        if isinstance(result, dict) and result.get("isError"):
            content = result.get("content", [])
            msg = content[0].get("text", "MCP tool error") if content else "MCP tool error"
            raise MCPError(f"Tool '{name}' failed: {msg}")
        return result if isinstance(result, dict) else {}

    async def close(self) -> None:
        """Close the transport connection to the MCP server."""
        async with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                    self._proc.wait(timeout=5.0)
                except Exception:
                    try:
                        self._proc.kill()
                    except Exception:
                        pass
                self._proc = None
            self._initialized = False

    # ------------------------------------------------------------------ #
    #  Internal
    # ------------------------------------------------------------------ #

    async def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        async with self._lock:
            if self._initialized:
                return
            self._start_process()
            await self._send_initialize()
            self._initialized = True

    def _start_process(self) -> None:
        try:
            self._proc = subprocess.Popen(
                [self._command, *self._args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                cwd=self._cwd,
                env=self._env,
            )
        except FileNotFoundError as exc:
            raise MCPError(f"MCP server command not found: {self._command}") from exc
        except Exception as exc:
            raise MCPError(f"Failed to start MCP server: {exc}") from exc

        if self._proc.stdin is None or self._proc.stdout is None:
            raise MCPError(f"MCP server {self._command} has no stdin/stdout")

    async def _send_initialize(self) -> None:
        await self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "nexus", "version": "1.0.0"},
            },
        )
        # MCP servers may return server info in result; we ignore it for now.
        await self._notify("notifications/initialized", {})

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
            raise MCPError("MCP client not connected")

        request_id = self._next_id
        self._next_id += 1

        message = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": method,
            "params": params,
        }

        async with self._lock:
            if self._proc is None or self._proc.stdin is None or self._proc.stdout is None:
                raise MCPError("MCP client not connected")
            try:
                self._proc.stdin.write(json.dumps(message) + "\n")
                self._proc.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                raise MCPError(f"MCP server {self._command} closed connection") from exc

            # Read until we get a response with matching id
            deadline = asyncio.get_event_loop().time() + self._timeout
            while True:
                remaining = deadline - asyncio.get_event_loop().time()
                if remaining <= 0:
                    raise MCPError(f"MCP server {self._command} timed out on {method}")
                line = await asyncio.wait_for(
                    asyncio.to_thread(self._proc.stdout.readline),
                    timeout=min(remaining, 5.0),
                )
                if not line:
                    raise MCPError(f"MCP server {self._command} closed unexpectedly")
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("id") == request_id:
                    if "error" in obj:
                        err = obj["error"]
                        raise MCPError(
                            f"MCP error {err.get('code', 'unknown')}: {err.get('message', 'unknown error')}"
                        )
                    return obj.get("result", {}) or {}

    async def _notify(self, method: str, params: dict[str, Any]) -> None:
        if self._proc is None or self._proc.stdin is None:
            return
        message = {"jsonrpc": "2.0", "method": method, "params": params}
        try:
            self._proc.stdin.write(json.dumps(message) + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
