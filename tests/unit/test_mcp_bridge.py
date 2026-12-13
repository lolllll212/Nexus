"""MCP tier: importing external MCP servers as first-class NEXUS tools.

The tests pin the contract that keeps an external server from becoming a
liability:

* imported tools are namespaced, so two servers can expose the same name,
* the allow-list bounds what a server may contribute,
* a server that cannot be reached contributes nothing and never raises,
* an MCP failure during a call becomes an error dict, not a dead ReAct loop,
* the container records imported servers as MCP plugins so the trust ledger
  knows about them.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.tools.mcp_bridge import MCPToolBridge
from nexus.domain.ports.mcp_client import MCPClient, MCPError
from nexus.domain.value_objects.mcp_server_spec import MCPServerSpec, MCPServerSpecError
from nexus.infrastructure.adapters.mcp.client_factory import parse_specs

TOOL_LISTING = [
    {
        "name": "search",
        "description": "Search issues.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {"name": "create_issue", "description": "Create an issue."},
]


class FakeMCPClient(MCPClient):
    def __init__(self, tools=None, *, error=None, result=None):
        self._tools = TOOL_LISTING if tools is None else tools
        self._error = error
        self._result = result if result is not None else {"ok": True}
        self.calls: list[tuple[str, dict]] = []

    async def list_tools(self):
        if self._error is not None:
            raise self._error
        return self._tools

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        if self._error is not None:
            raise self._error
        return self._result

    async def close(self):
        return None


def _spec(**overrides) -> MCPServerSpec:
    defaults = {"name": "github", "command": "npx"}
    defaults.update(overrides)
    return MCPServerSpec(**defaults)


# --------------------------------------------------------------------------- #
# Spec
# --------------------------------------------------------------------------- #


def test_spec_validates_name_and_command():
    with pytest.raises(MCPServerSpecError):
        MCPServerSpec(name="Bad Name", command="npx")
    with pytest.raises(MCPServerSpecError):
        MCPServerSpec(name="ok", command="")
    with pytest.raises(MCPServerSpecError):
        MCPServerSpec(name="ok", command="npx", timeout=0)


def test_spec_namespaces_tool_names():
    spec = _spec()
    assert spec.qualified_tool_name("search") == "mcp_github_search"
    assert spec.qualified_tool_name("search-issues") == "mcp_github_search_issues"


def test_spec_allow_list_bounds_imports():
    spec = _spec(allowed_tools=("search",))
    assert spec.allows("search") is True
    assert spec.allows("create_issue") is False
    assert _spec().allows("anything") is True


# --------------------------------------------------------------------------- #
# Bridge
# --------------------------------------------------------------------------- #


def test_bridge_maps_listings_to_tools():
    bridge = MCPToolBridge(_spec(), FakeMCPClient())

    tools = asyncio.run(bridge.discover())

    assert [tool.id for tool in tools] == ["mcp_github_search", "mcp_github_create_issue"]
    search = tools[0]
    assert search.input_schema.required == ["query"]
    assert search.input_schema.properties["query"]["type"] == "string"
    assert search.deployment["remote_tool"] == "search"


def test_bridge_respects_allow_list():
    bridge = MCPToolBridge(_spec(allowed_tools=("search",)), FakeMCPClient())

    tools = asyncio.run(bridge.discover())

    assert [tool.id for tool in tools] == ["mcp_github_search"]


def test_bridge_survives_unreachable_server():
    bridge = MCPToolBridge(_spec(), FakeMCPClient(error=MCPError("command not found")))

    assert asyncio.run(bridge.discover()) == []


def test_bridge_handler_forwards_call():
    client = FakeMCPClient()
    bridge = MCPToolBridge(_spec(), client)
    handler = bridge.handler_for("search")

    result = asyncio.run(handler({"query": "bug"}))

    assert result == {"ok": True}
    assert client.calls == [("search", {"query": "bug"})]


def test_bridge_handler_returns_error_dict_on_failure():
    bridge = MCPToolBridge(_spec(), FakeMCPClient(error=MCPError("server crashed")))

    result = asyncio.run(bridge.handler_for("search")({"query": "x"}))

    assert "error" in result
    assert "server crashed" in result["error"]


# --------------------------------------------------------------------------- #
# Factory
# --------------------------------------------------------------------------- #


def test_parse_specs_reads_the_declaration():
    specs = parse_specs(
        {
            "github": {
                "command": "npx",
                "args": ["-y", "server"],
                "env": {"TOKEN": "x"},
                "allowed_tools": ["search"],
            }
        }
    )

    assert len(specs) == 1
    spec = specs[0]
    assert spec.name == "github"
    assert spec.args == ("-y", "server")
    assert spec.env == {"TOKEN": "x"}
    assert spec.allowed_tools == ("search",)


def test_parse_specs_skips_invalid_entries():
    specs = parse_specs(
        {
            "good": {"command": "npx"},
            "no_command": {},
            "not_an_object": ["nope"],
            "bad_env": {"command": "npx", "env": "nope"},
        }
    )

    assert [spec.name for spec in specs] == ["good"]


# --------------------------------------------------------------------------- #
# Container wiring
# --------------------------------------------------------------------------- #


def test_container_imports_mcp_tools_and_records_plugin():
    import os
    from unittest import mock

    from nexus.domain.ports.plugin_registry import PluginKind
    from nexus.domain.value_objects.trust import TrustState
    from nexus.infrastructure.di.container import Container

    client = FakeMCPClient()
    with mock.patch.dict(
        os.environ,
        {
            "NEXUS_INFRA_BACKEND": "memory",
            "NEXUS_MCP_SERVERS": '{"github": {"command": "npx"}}',
        },
    ):
        container = Container()

    # Swap the transport for the fake, then run discovery.
    container._mcp_clients = [(_spec(), client)]
    imported = asyncio.run(container._discover_mcp_tools())

    assert imported == 2
    tool = asyncio.run(container.tool_registry.get("mcp_github_search"))
    assert tool is not None

    record = container.plugin_registry.get("mcp:github")
    assert record is not None
    assert record.kind is PluginKind.MCP
    assert record.trust is TrustState.PROBATION
    assert set(record.tool_ids) == {"mcp_github_search", "mcp_github_create_issue"}


def test_container_survives_a_broken_mcp_server():
    import os
    from unittest import mock

    from nexus.infrastructure.di.container import Container

    with mock.patch.dict(
        os.environ,
        {
            "NEXUS_INFRA_BACKEND": "memory",
            "NEXUS_MCP_SERVERS": '{"broken": {"command": "npx"}}',
        },
    ):
        container = Container()

    container._mcp_clients = [(_spec(name="broken"), FakeMCPClient(error=MCPError("nope")))]
    assert asyncio.run(container._discover_mcp_tools()) == 0


# --------------------------------------------------------------------------- #
# MCP server resources
# --------------------------------------------------------------------------- #


def test_mcp_server_advertises_agent_card_and_skills():
    from types import SimpleNamespace

    from nexus.application.skills.skill_service import SkillService
    from nexus.domain.value_objects.skill import Skill
    from nexus.infrastructure.adapters.mcp.server import MCPServerAdapter
    from nexus.infrastructure.adapters.skills.filesystem_skills import InMemorySkillRegistry

    class _Card:
        def to_dict(self):
            return {"name": "nexus-core"}

    class _Cards:
        def card(self):
            return _Card()

    container = SimpleNamespace(
        agent_card_service=_Cards(),
        skill_service=SkillService(
            InMemorySkillRegistry([Skill(name="alpha", description="d", instructions="body")])
        ),
    )
    server = MCPServerAdapter(container=container)

    uris = {resource["uri"] for resource in asyncio.run(server.list_resources())}
    assert "a2a://agent-card" in uris
    assert "skills://catalog" in uris

    card = asyncio.run(server.read_resource("a2a://agent-card"))
    assert card["name"] == "nexus-core"

    skills = asyncio.run(server.read_resource("skills://catalog"))
    assert skills["skills"][0]["name"] == "alpha"
    assert "instructions" not in skills["skills"][0]
