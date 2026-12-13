"""Turn an MCP server's tool listing into NEXUS tools.

Discovery is server-side truth (``tools/list``), but the NEXUS tool id, the
input schema and the call handler are NEXUS-side decisions, so they live in
the application layer:

* imported tools are namespaced (``mcp_<server>_<tool>``) so two servers can
  expose the same tool name without colliding,
* the MCP input schema becomes a :class:`JSONSchema`, so the normal tool
  validation path applies to imported tools too,
* the handler forwards the call and returns a plain result dict - an MCP
  failure becomes an error dict, never an exception that kills the ReAct loop.
"""

from __future__ import annotations

import logging
from typing import Any

from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.ports.mcp_client import MCPClient, MCPError
from nexus.domain.value_objects.mcp_server_spec import MCPServerSpec
from nexus.domain.value_objects.schema import JSONSchema

logger = logging.getLogger("nexus.mcp.bridge")

MAX_DESCRIPTION_CHARS = 1_000
MAX_DESCRIPTION_PARAMS = 64


def _schema_from_mcp(raw: Any) -> JSONSchema:
    """Convert an MCP ``inputSchema`` into the NEXUS tool contract."""
    if not isinstance(raw, dict):
        return JSONSchema()
    properties = raw.get("properties")
    required = raw.get("required")
    schema_type = raw.get("type")
    return JSONSchema(
        type=str(schema_type) if isinstance(schema_type, str) and schema_type else "object",
        properties=dict(properties) if isinstance(properties, dict) else {},
        required=[str(item) for item in required] if isinstance(required, list) else [],
        description=str(raw.get("description") or "")[:MAX_DESCRIPTION_CHARS],
    )


class MCPToolBridge:
    """Imports one MCP server's tools into the NEXUS catalog."""

    def __init__(self, spec: MCPServerSpec, client: MCPClient) -> None:
        self._spec = spec
        self._client = client

    @property
    def spec(self) -> MCPServerSpec:
        return self._spec

    async def discover(self) -> list[Tool]:
        """List the server's tools and map them onto NEXUS tool entities.

        A server that cannot be reached yields no tools instead of breaking
        startup - one bad MCP server must not take the brain down.
        """
        try:
            listings = await self._client.list_tools()
        except MCPError as exc:
            logger.warning("MCP server %s could not be listed: %s", self._spec.name, exc)
            return []
        except Exception:
            logger.warning("MCP server %s failed unexpectedly", self._spec.name, exc_info=True)
            return []

        tools: list[Tool] = []
        for listing in listings:
            if not isinstance(listing, dict):
                continue
            raw_name = str(listing.get("name") or "").strip()
            if not raw_name:
                continue
            if not self._spec.allows(raw_name):
                logger.info(
                    "MCP server %s tool %s is not in the allow-list; skipped",
                    self._spec.name,
                    raw_name,
                )
                continue
            tools.append(self._to_tool(raw_name, listing))
        return tools

    def handler_for(self, raw_tool_name: str):
        """Build the async handler NEXUS calls to reach one MCP tool."""

        async def handler(params: dict[str, Any]) -> dict[str, Any]:
            try:
                result = await self._client.call_tool(raw_tool_name, dict(params or {}))
            except MCPError as exc:
                return {"error": str(exc)}
            except Exception as exc:  # a broken server must not kill the loop
                logger.warning("MCP call to %s failed", raw_tool_name, exc_info=True)
                return {"error": f"MCP tool {raw_tool_name} failed: {exc}"}
            return result if isinstance(result, dict) else {"result": result}

        return handler

    def _to_tool(self, raw_name: str, listing: dict[str, Any]) -> Tool:
        description = str(listing.get("description") or "").strip()
        if not description:
            description = f"Tool {raw_name} exposed by MCP server {self._spec.name}."
        description = description[:MAX_DESCRIPTION_CHARS]
        return Tool(
            id=self._spec.qualified_tool_name(raw_name),
            name=self._spec.qualified_tool_name(raw_name),
            description=description,
            input_schema=_schema_from_mcp(listing.get("inputSchema")),
            output_schema=JSONSchema(description="Result returned by the MCP server."),
            status=ToolStatus.READY,
            version=self._spec.name,
            deployment={"source": "mcp", "server": self._spec.name, "remote_tool": raw_name},
        )
