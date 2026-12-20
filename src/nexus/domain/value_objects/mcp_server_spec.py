"""How NEXUS is told about an external MCP server.

A spec is the operator's declaration: which command to run, how to name the
server, and what the imported tools are allowed to be called. The prefix keeps
two servers that expose ``search`` from colliding, and the tool allow-list
stops an MCP server from silently widening NEXUS's own catalog.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
MAX_TOOLS = 64


class MCPServerSpecError(ValueError):
    """Raised when an MCP server declaration is malformed."""


@dataclass(frozen=True)
class MCPServerSpec:
    """One external MCP server NEXUS may import tools from."""

    name: str
    command: str
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    cwd: str = ""
    tool_prefix: str = ""
    allowed_tools: tuple[str, ...] = ()
    timeout: float = 30.0

    def __post_init__(self) -> None:
        if not _NAME.fullmatch(self.name):
            raise MCPServerSpecError("MCP server name must be lowercase kebab/snake case")
        if not self.command.strip():
            raise MCPServerSpecError("MCP server command cannot be empty")
        if self.timeout <= 0:
            raise MCPServerSpecError("MCP server timeout must be positive")
        if len(self.allowed_tools) > MAX_TOOLS:
            raise MCPServerSpecError(f"at most {MAX_TOOLS} allowed tools may be declared")

    @property
    def prefix(self) -> str:
        """The namespace imported tools carry (``mcp_<server>_<tool>``)."""
        return self.tool_prefix or f"mcp_{self.name}"

    def qualified_tool_name(self, tool_name: str) -> str:
        """The NEXUS tool id for one tool of this server."""
        clean = tool_name.strip().replace("-", "_").replace(".", "_")
        if not clean:
            raise MCPServerSpecError("tool name cannot be empty")
        return f"{self.prefix}_{clean}"

    def allows(self, tool_name: str) -> bool:
        """An empty allow-list means "every tool this server offers"."""
        if not self.allowed_tools:
            return True
        return tool_name in self.allowed_tools

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "command": self.command,
            "args": list(self.args),
            "cwd": self.cwd,
            "tool_prefix": self.prefix,
            "allowed_tools": list(self.allowed_tools),
            "timeout": self.timeout,
        }
