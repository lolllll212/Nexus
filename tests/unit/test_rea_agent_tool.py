"""Unit tests for the REA agent tool and the reusable blueprint memory.

The handlers are exercised directly; only the final end-to-end case needs the
vendored REA build and Node, and it skips cleanly otherwise.
"""

from __future__ import annotations

import json

import pytest

from nexus.infrastructure.adapters.execution import rea_tools
from nexus.infrastructure.adapters.execution.extended_tools import EXTENDED_HANDLERS, TOOL_DEFS
from nexus.infrastructure.adapters.persistence.agent_memory_store import AgentMemoryStore


def _stub_rea_build(root) -> None:
    entry = root / rea_tools.REA_ENTRY_RELATIVE
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text("// stub", encoding="utf-8")
    dist = root / rea_tools.REA_DIST_RELATIVE
    dist.parent.mkdir(parents=True, exist_ok=True)
    dist.write_text("// stub", encoding="utf-8")


def _rea_built() -> bool:
    """The vendored entrypoint AND its build output are present.

    ``vendor/rea/dist`` is gitignored (build output), so a clean checkout has
    the entrypoint but no build - the end-to-end cases must skip there.
    """
    root = rea_tools._repo_root()
    return (
        root is not None
        and (root / rea_tools.REA_ENTRY_RELATIVE).is_file()
        and (root / rea_tools.REA_DIST_RELATIVE).is_file()
        and rea_tools._find_node() is not None
    )


REA_BUILT = _rea_built()
REA_SKIP = pytest.mark.skipif(
    not REA_BUILT,
    reason="vendored REA build (vendor/rea/dist) is missing; run python scripts/setup_rea.py",
)


@pytest.fixture
def blueprint_store(monkeypatch, tmp_path):
    store = AgentMemoryStore(tmp_path / "agent_memory.json")
    monkeypatch.setattr(rea_tools, "_memory_store", lambda: store)
    return store


# ── registration ────────────────────────────────────────────────────────────


def test_tools_are_advertised_and_dispatchable():
    ids = {entry["id"] for entry in TOOL_DEFS}
    for tool_id in ("rea", "rea_mcp", "blueprint_save", "blueprint_query"):
        assert tool_id in ids, f"{tool_id} is not advertised in TOOL_DEFS"
        assert tool_id in EXTENDED_HANDLERS, f"{tool_id} has no handler"


async def test_default_registry_resolves_the_new_tools():
    from nexus.infrastructure.adapters.execution.builtin_tools import (
        BuiltinToolRegistry,
        default_builtin_tools,
    )

    registry = BuiltinToolRegistry(default_builtin_tools())
    for tool_id in ("rea", "rea_mcp", "blueprint_save", "blueprint_query"):
        assert await registry.get(tool_id) is not None


# ── rea guard rails ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "command",
    ["setup", "execute-rizin-command", "extract-artifact", "debug-with-gdb", ""],
)
async def test_rea_rejects_commands_outside_the_read_only_allowlist(command):
    result = await rea_tools.rea_tool({"command": command})
    assert "error" in result
    assert "command" not in result or result.get("command") == ""
    if command:
        assert "not an allowed read-only REA command" in result["error"]
    assert "inspect-artifact" in result["allowed_commands"]


@pytest.mark.parametrize("flag", ["--snapshot", "--overwrite", "--output", "-o=out.json"])
async def test_rea_rejects_arguments_that_write_files(flag):
    result = await rea_tools.rea_tool({"command": "analyze", "args": [flag, "x.json"]})
    assert "read-only" in result["error"]


async def test_rea_reports_a_missing_vendored_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(rea_tools, "_repo_root", lambda: tmp_path)
    result = await rea_tools.rea_tool({"command": "capabilities"})
    assert "python scripts/setup_rea.py" in result["error"]


async def test_rea_reports_a_missing_node_runtime(monkeypatch, tmp_path):
    _stub_rea_build(tmp_path)
    monkeypatch.setattr(rea_tools, "_repo_root", lambda: tmp_path)
    monkeypatch.setattr(rea_tools, "_find_node", lambda: None)
    result = await rea_tools.rea_tool({"command": "capabilities"})
    assert "NEXUS_REA_NODE" in result["error"]


async def test_rea_requires_the_target_to_exist(monkeypatch, tmp_path):
    _stub_rea_build(tmp_path)
    monkeypatch.setattr(rea_tools, "_repo_root", lambda: tmp_path)
    monkeypatch.setattr(rea_tools, "_find_node", lambda: "node")
    result = await rea_tools.rea_tool({"command": "inspect-artifact", "path": "missing.bin"})
    assert "path does not exist" in result["error"]


@REA_SKIP
async def test_rea_capabilities_end_to_end():
    # The real capabilities payload is ~50 KB, above the tool's 24 KB default.
    result = await rea_tools.rea_tool(
        {"command": "capabilities", "timeout": 120, "max_output_chars": 100_000}
    )
    assert result["ok"] is True, result.get("stderr")
    assert result["truncated"] is False
    payload = json.loads(result["stdout"])
    assert isinstance(payload.get("capabilities"), list)


# ── blueprint memory ────────────────────────────────────────────────────────


async def test_blueprint_roundtrip(blueprint_store):
    saved = await rea_tools.blueprint_save(
        {
            "title": "Claude-grade chat answers",
            "goal": "Render markdown answers with working message actions",
            "steps": ["store rewind route", "render markdown", "wire actions", "polish chrome"],
            "files": ["web/src/chat/MarkdownView.tsx"],
            "verify": ["npm run typecheck", "npx vitest run"],
            "tools": ["react-markdown", "edit_file"],
            "tags": "ui,quality",
        }
    )
    assert saved["created"] is True
    assert saved["tags"] == ["quality", "ui"]

    found = await rea_tools.blueprint_query({"query": "chat markdown quality", "k": 3})
    assert found["count"] == 1
    text = found["blueprints"][0]["text"]
    for section in ("BLUEPRINT:", "GOAL:", "STEPS:", "FILES:", "VERIFY:", "TOOLS:"):
        assert section in text


async def test_blueprint_save_is_content_addressed(blueprint_store):
    payload = {"title": "Same recipe", "goal": "Prove idempotence", "steps": ["one"]}
    first = await rea_tools.blueprint_save(payload)
    second = await rea_tools.blueprint_save(payload)
    assert second["created"] is False
    assert first["id"] == second["id"]
    assert len(blueprint_store) == 1


async def test_blueprint_save_requires_title_and_goal(blueprint_store):
    result = await rea_tools.blueprint_save({"title": "No goal"})
    assert "title and goal are required" in result["error"]


async def test_blueprint_query_falls_back_to_latest(blueprint_store):
    await rea_tools.blueprint_save(
        {"title": "Recall fallback", "goal": "Find recent recipes without a keyword hit"}
    )
    found = await rea_tools.blueprint_query({"query": "zzz-unrelated-token"})
    assert found["count"] == 1
    assert "Recall fallback" in found["blueprints"][0]["text"]


async def test_blueprint_query_requires_a_query(blueprint_store):
    result = await rea_tools.blueprint_query({})
    assert "query is required" in result["error"]


# ── executor dispatch (the path the ReAct loop actually uses) ───────────────


def _executor():
    from nexus.infrastructure.adapters.execution.builtin_tools import (
        BuiltinToolRegistry,
        default_builtin_tools,
    )
    from nexus.infrastructure.adapters.execution.registry_tool_executor import (
        RegistryBackedToolExecutor,
    )

    return RegistryBackedToolExecutor(BuiltinToolRegistry(default_builtin_tools()), None, EXTENDED_HANDLERS)


async def test_executor_accepts_action_alias_for_rea():
    """`action` must survive schema validation and still be rejected as a write command."""
    result = await _executor().execute("rea", {"action": "setup"})
    assert "not an allowed read-only REA command" in result["error"]


@REA_SKIP
async def test_executor_runs_rea_with_string_args():
    result = await _executor().execute(
        "rea", {"action": "capabilities", "args": "--json", "max_output_chars": 2000}
    )
    assert result["ok"] is True, result.get("error")
    assert result["truncated"] is True


# ── full REA MCP catalog ────────────────────────────────────────────────────


def test_rea_mcp_is_advertised_and_dispatchable():
    ids = {entry["id"] for entry in TOOL_DEFS}
    assert "rea_mcp" in ids
    assert "rea_mcp" in EXTENDED_HANDLERS


async def test_default_registry_resolves_rea_mcp():
    from nexus.infrastructure.adapters.execution.builtin_tools import (
        BuiltinToolRegistry,
        default_builtin_tools,
    )

    registry = BuiltinToolRegistry(default_builtin_tools())
    assert await registry.get("rea_mcp") is not None


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("inspect_web_page", True),
        ("list_browser_targets", True),
        ("capture_web_screenshot", True),
        ("compare_web_screenshots", True),
        ("extract_artifact", False),
        ("execute_rizin_command", False),
        ("install_adb_package", False),
        ("push_adb_file", False),
        ("export_evidence_bundle", False),
    ],
)
def test_mcp_tools_are_classified_by_side_effect(name, expected):
    assert rea_tools.mcp_tool_is_read_only(name) is expected


async def test_rea_mcp_requires_allow_mutation_for_writing_tools():
    result = await rea_tools.rea_mcp_tool({"tool": "extract_artifact", "arguments": {"path": "x"}})
    assert result["mutation_required"] is True
    assert result["ok"] is False
    assert "allow_mutation" in result["error"]


async def test_rea_mcp_catalog_can_be_filtered(monkeypatch):
    tools = [
        {"name": "inspect_web_page", "description": "Inspect a live page over CDP"},
        {"name": "extract_artifact", "description": "Write extracted files"},
    ]
    monkeypatch.setattr(rea_tools, "_mcp_catalog", lambda timeout=60.0: (tools, None))

    everything = await rea_tools.rea_mcp_tool({})
    assert everything["count"] == 2
    assert everything["total_available"] == 2

    filtered = await rea_tools.rea_mcp_tool({"query": "cdp"})
    assert filtered["count"] == 1
    assert filtered["tools"][0]["name"] == "inspect_web_page"
    assert filtered["tools"][0]["read_only"] is True


async def test_rea_mcp_reports_a_missing_vendored_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(rea_tools, "_repo_root", lambda: tmp_path)
    result = await rea_tools.rea_mcp_tool({})
    assert "python scripts/setup_rea.py" in result["error"]


async def test_rea_mcp_rejects_malformed_arguments():
    result = await rea_tools.rea_mcp_tool({"tool": "inspect_web_page", "arguments": "{not json"})
    assert "JSON object" in result["error"]


@REA_SKIP
async def test_rea_mcp_lists_the_real_catalog():
    result = await rea_tools.rea_mcp_tool({"timeout": 120})
    assert result["count"] >= 200, result
    assert result["total_available"] >= 200
    names = {tool["name"] for tool in result["tools"]}
    assert {"list_browser_targets", "inspect_web_page", "capture_web_screenshot"} <= names
    read_only = {tool["name"] for tool in result["tools"] if tool["read_only"]}
    assert "inspect_web_page" in read_only
    assert "extract_artifact" not in read_only
