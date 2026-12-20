"""Build MCP clients from operator-declared server specs.

The declaration is a JSON map in ``NEXUS_MCP_SERVERS``::

    {"github": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"],
                "env": {"GITHUB_TOKEN": "..."}, "allowed_tools": ["search_issues"]}}

Every entry is validated before a process is spawned, and a malformed entry is
skipped with a warning instead of failing the whole brain.
"""

from __future__ import annotations

import logging
from typing import Any

from nexus.domain.ports.mcp_client import MCPClient
from nexus.domain.value_objects.mcp_server_spec import MCPServerSpec, MCPServerSpecError
from nexus.infrastructure.adapters.mcp.client import StdioMCPClient

logger = logging.getLogger("nexus.mcp.factory")

DEFAULT_TIMEOUT = 30.0


def parse_specs(raw: dict[str, Any]) -> list[MCPServerSpec]:
    """Parse the JSON declaration into validated specs, skipping bad entries."""
    specs: list[MCPServerSpec] = []
    for name, payload in (raw or {}).items():
        if not isinstance(payload, dict):
            logger.warning("MCP server %s is not an object; skipped", name)
            continue
        env = payload.get("env") or {}
        if not isinstance(env, dict):
            logger.warning("MCP server %s has a non-object env; skipped", name)
            continue
        args = payload.get("args") or []
        if not isinstance(args, list):
            logger.warning("MCP server %s has non-list args; skipped", name)
            continue
        allowed = payload.get("allowed_tools") or []
        if not isinstance(allowed, list):
            logger.warning("MCP server %s has non-list allowed_tools; skipped", name)
            continue
        try:
            specs.append(
                MCPServerSpec(
                    name=str(name),
                    command=str(payload.get("command") or ""),
                    args=tuple(str(item) for item in args),
                    env={str(k): str(v) for k, v in env.items()},
                    cwd=str(payload.get("cwd") or ""),
                    tool_prefix=str(payload.get("tool_prefix") or ""),
                    allowed_tools=tuple(str(item) for item in allowed),
                    timeout=float(payload.get("timeout") or DEFAULT_TIMEOUT),
                )
            )
        except (MCPServerSpecError, TypeError, ValueError) as exc:
            logger.warning("MCP server %s is invalid (%s); skipped", name, exc)
    return specs


def build_client(spec: MCPServerSpec) -> MCPClient:
    """Create the transport client for one spec."""
    return StdioMCPClient(
        command=spec.command,
        args=list(spec.args),
        env=dict(spec.env) if spec.env else None,
        cwd=spec.cwd or None,
        timeout=spec.timeout,
    )
