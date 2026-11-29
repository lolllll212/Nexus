"""Unit tests for the standard Nexus MCP stdio server (task-041)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

# Ensure scripts is in sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "src"))

import nexus_mcp  # noqa: E402


@pytest.fixture
def mcp_server_process():
    """Spawn the MCP server as a subprocess communicating over stdio."""
    proc = subprocess.Popen(
        [sys.executable, str(REPO_ROOT / "scripts" / "nexus_mcp.py")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()


def _rpc_exchange(proc: subprocess.Popen, payload: dict | str) -> dict:
    """Send a line of JSON/text to MCP server stdin and read the JSON-RPC response."""
    assert proc.stdin is not None
    assert proc.stdout is not None
    if isinstance(payload, dict):
        line = json.dumps(payload) + "\n"
    else:
        line = payload.strip() + "\n"
    proc.stdin.write(line)
    proc.stdin.flush()
    resp_line = proc.stdout.readline()
    assert resp_line, "MCP server closed stdout unexpectedly"
    return json.loads(resp_line.strip())


def test_mcp_subprocess_handshake_and_ping(mcp_server_process):
    """Verify standard MCP initialize handshake returns 2024-11-05 and ping works."""
    # 1. Initialize
    init_req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "clientInfo": {"name": "test-client", "version": "0.1.0"},
        },
    }
    resp = _rpc_exchange(mcp_server_process, init_req)
    assert resp.get("jsonrpc") == "2.0"
    assert resp.get("id") == 1
    result = resp.get("result", {})
    assert result.get("protocolVersion") == "2024-11-05"
    assert result.get("serverInfo", {}).get("name") == "idle"
    assert result.get("serverInfo", {}).get("version") == "1.0.0"
    assert "tools" in result.get("capabilities", {})
    assert "resources" in result.get("capabilities", {})

    # 2. Ping
    ping_resp = _rpc_exchange(mcp_server_process, {"jsonrpc": "2.0", "id": 2, "method": "ping"})
    assert ping_resp.get("jsonrpc") == "2.0"
    assert ping_resp.get("id") == 2
    assert ping_resp.get("result") == {}


def test_mcp_subprocess_tools_list_and_schemas(mcp_server_process):
    """Verify tools/list exposes >= 15 tools with valid input schemas."""
    req = {"jsonrpc": "2.0", "id": 10, "method": "tools/list"}
    resp = _rpc_exchange(mcp_server_process, req)
    assert resp.get("id") == 10
    tools = resp.get("result", {}).get("tools", [])
    assert len(tools) >= 15

    tool_names = {t["name"] for t in tools}
    expected_tools = {
        "next_task",
        "claim_task",
        "resolve_task",
        "heartbeat",
        "progress",
        "ask_ceo",
        "check_inbox",
        "plan_create",
        "plan_begin",
        "plan_step",
        "plan_finish",
        "plan_check_file",
        "memory_put",
        "memory_query",
        "blueprint_save",
        "blueprint_query",
        "blueprint_latest",
        "consensus_propose",
        "consensus_review",
        "consensus_vote",
        "git_status",
        "nexus_chat",
        "nexus_web_search",
        "nexus_memory_search",
        "nexus_status",
    }
    assert expected_tools.issubset(tool_names)

    # Check that each tool has valid schema structure
    for t in tools:
        assert "description" in t
        assert "inputSchema" in t
        assert t["inputSchema"].get("type") == "object"
        assert "properties" in t["inputSchema"]


def test_mcp_subprocess_resources_list_and_read(mcp_server_process):
    """Verify resources/list returns standard URIs and resources/read returns valid JSON."""
    # List resources
    list_resp = _rpc_exchange(mcp_server_process, {"jsonrpc": "2.0", "id": 20, "method": "resources/list"})
    resources = list_resp.get("result", {}).get("resources", [])
    assert len(resources) >= 5
    uris = {r["uri"] for r in resources}
    assert "nexus://tasks/pending" in uris
    assert "nexus://state/current" in uris
    assert "nexus://board/plans" in uris
    assert "nexus://board/consensus" in uris
    assert "nexus://memory/recent" in uris

    # Read pending tasks resource
    read_resp = _rpc_exchange(
        mcp_server_process,
        {
            "jsonrpc": "2.0",
            "id": 21,
            "method": "resources/read",
            "params": {"uri": "nexus://tasks/pending"},
        },
    )
    assert read_resp.get("id") == 21
    contents = read_resp.get("result", {}).get("contents", [])
    assert len(contents) == 1
    assert contents[0].get("uri") == "nexus://tasks/pending"
    assert contents[0].get("mimeType") == "application/json"
    parsed_tasks = json.loads(contents[0]["text"])
    assert isinstance(parsed_tasks, list)


def test_mcp_subprocess_tool_call_next_task(mcp_server_process):
    """Verify tools/call next_task routes capability-based tasks without corrupting stdout."""
    req = {
        "jsonrpc": "2.0",
        "id": 30,
        "method": "tools/call",
        "params": {
            "name": "next_task",
            "arguments": {"agent_id": "tron"},
        },
    }
    resp = _rpc_exchange(mcp_server_process, req)
    assert resp.get("id") == 30
    assert resp.get("result", {}).get("isError") is False
    content = resp.get("result", {}).get("content", [])
    assert len(content) == 1
    assert content[0]["type"] == "text"
    text = content[0]["text"]
    assert "task" in text.lower() or "no pending tasks" in text.lower()


def test_mcp_subprocess_error_handling(mcp_server_process):
    """Verify malformed JSON returns -32700, unknown method returns -32601, invalid URI returns -32602."""
    # 1. Malformed JSON parse error
    resp = _rpc_exchange(mcp_server_process, "NOT VALID JSON")
    assert resp.get("error", {}).get("code") == -32700
    assert "Parse error" in resp.get("error", {}).get("message", "")

    # 2. Unknown method
    resp = _rpc_exchange(mcp_server_process, {"jsonrpc": "2.0", "id": 40, "method": "non_existent_method"})
    assert resp.get("id") == 40
    assert resp.get("error", {}).get("code") == -32601
    assert "Method not found" in resp.get("error", {}).get("message", "")

    # 3. Invalid resource read URI
    resp = _rpc_exchange(
        mcp_server_process,
        {
            "jsonrpc": "2.0",
            "id": 41,
            "method": "resources/read",
            "params": {"uri": "nexus://nonexistent/uri"},
        },
    )
    assert resp.get("id") == 41
    assert resp.get("error", {}).get("code") == -32602


def test_handle_json_rpc_unit():
    """Unit test handle_json_rpc function directly for notifications and tool errors."""
    # Notifications return None
    assert nexus_mcp.handle_json_rpc({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert nexus_mcp.handle_json_rpc({"jsonrpc": "2.0", "method": "cancelled"}) is None

    # Tool error returns isError: True payload
    resp = nexus_mcp.handle_json_rpc(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "invalid_tool", "arguments": {}},
        }
    )
    assert resp is not None
    assert resp.get("id") == 99
    assert resp.get("result", {}).get("isError") is True
    assert "Unknown tool" in resp.get("result", {}).get("content", [])[0]["text"]


def test_handle_tool_call_plan_lifecycle_unit(monkeypatch, tmp_path):
    """The plan tools must drive the real PlanningBoard API: create (with
    steps), begin (freeze), step (in order), finish - no tuple-unpack errors."""
    from nexus.infrastructure.adapters.swarm.planning import PlanningBoard

    planning_path = tmp_path / "planning_state.json"
    monkeypatch.setattr(nexus_mcp, "_planning_board", lambda: PlanningBoard(planning_path))
    title = "mcp lifecycle probe"

    created = nexus_mcp.handle_tool_call(
        "plan_create",
        {
            "agent_id": "astra",
            "title": title,
            "steps": ["edit the file|src/nexus/probe_tmp.py", "verify it|tests/unit/test_probe_tmp.py"],
        },
    )
    assert "Plan created" in created
    plan_id = created.split("Plan created: ")[1].split(" ")[0]
    board = nexus_mcp._planning_board()  # noqa: SLF001
    plan = board.get(plan_id)
    assert plan is not None and len(plan.steps) == 2

    begun = nexus_mcp.handle_tool_call("plan_begin", {"plan_id": plan_id})
    assert "frozen" in begun
    stepped = nexus_mcp.handle_tool_call("plan_step", {"plan_id": plan_id})
    assert "1/2" in stepped
    stepped2 = nexus_mcp.handle_tool_call("plan_step", {"plan_id": plan_id})
    assert "2/2" in stepped2
    finished = nexus_mcp.handle_tool_call("plan_finish", {"plan_id": plan_id})
    assert "finished" in finished
    board = nexus_mcp._planning_board()  # noqa: SLF001
    assert board.get(plan_id).status == "done"

    # Frozen mid-flight: an in_progress plan refuses new steps via MCP.
    created2 = nexus_mcp.handle_tool_call(
        "plan_create",
        {"agent_id": "astra", "title": "mcp freeze probe", "steps": ["s1|src/nexus/probe_tmp.py"]},
    )
    plan2_id = created2.split("Plan created: ")[1].split(" ")[0]
    nexus_mcp.handle_tool_call("plan_begin", {"plan_id": plan2_id})
    frozen = nexus_mcp.handle_tool_call(
        "plan_create",
        {"agent_id": "astra", "title": "mcp freeze probe", "steps": ["s1|src/nexus/probe_tmp.py"]},
    )
    assert "rejected" in frozen or "already" in frozen
    board = nexus_mcp._planning_board()  # noqa: SLF001
    board.abandon(plan2_id, reason="probe done")

    # Gate check via MCP: uncovered file denied, covered file allowed.
    p3, _ = board.create_plan(
        title="mcp gate probe", agent="astra", steps=[("s", ["src/nexus/probe_tmp.py"])]
    )
    board.begin(p3.id)
    denied = nexus_mcp.handle_tool_call("plan_check_file", {"file_path": "src/nexus/unrelated.py"})
    assert denied.startswith("DENIED")
    allowed = nexus_mcp.handle_tool_call("plan_check_file", {"file_path": "src/nexus/probe_tmp.py"})
    assert allowed.startswith("ALLOWED")
    board.abandon(p3.id, reason="probe done")


def test_handle_tool_call_memory_and_consensus_unit():
    """memory_query returns (chunk, score) in the right order; consensus
    review/vote speak the real ConsensusProtocol keywords."""
    _ = nexus_mcp._agent_memory_store()  # noqa: SLF001
    put = nexus_mcp.handle_tool_call(
        "memory_put",
        {
            "agent_id": "astra",
            "kind": "report",
            "text": f"mcp probe: docker sandbox timeout on fresh runners ({id(None)})",
            "tags": "probe",
        },
    )
    assert "memory chunk" in put
    found = nexus_mcp.handle_tool_call("memory_query", {"query": "docker sandbox timeout", "k": 3})
    assert "Found" in found
    # Score precedes the chunk text in each line (tuple order fixed).
    data_lines = [ln for ln in found.splitlines() if ln.strip().startswith("[")]
    assert data_lines and "mcp probe" in found

    cp = nexus_mcp._consensus_protocol()  # noqa: SLF001
    # The automated reviewers (tests-required, bandit) demand tests/ changes
    # when src/ is touched - the probe includes both to reach approval.
    # Unique draft per run: content-addressed ids make a stale review stick
    # to a repeated draft forever, so each run proposes fresh.
    import uuid

    prop = cp.propose(
        title="mcp consensus probe",
        author="xenom",
        draft=f"d-{uuid.uuid4().hex[:8]}",
        files=["src/nexus/x.py", "tests/unit/test_x.py"],
    )
    reviewed = nexus_mcp.handle_tool_call(
        "consensus_review",
        {"agent_id": "astra", "proposal_id": prop.id, "verdict": "approve", "comment": "lgtm"},
    )
    assert "Reviewed" in reviewed and "astra" in reviewed
    voted = nexus_mcp.handle_tool_call(
        "consensus_vote",
        {"ceo_agent": "ceo", "proposal_id": prop.id, "verdict": "yes"},
    )
    assert "Voted" in voted
    # The MCP handler mutates through its own disk-backed instance; re-read.
    final = nexus_mcp._consensus_protocol().get(prop.id)  # noqa: SLF001
    assert final is not None and final.status == "approved"
    # Unknown proposal returns a clean error, not a traceback.
    bad = nexus_mcp.handle_tool_call(
        "consensus_review", {"agent_id": "astra", "proposal_id": "nope", "verdict": "approve"}
    )
    assert "Error" in bad


def _isolated_memory_store(monkeypatch, tmp_path):
    from nexus.infrastructure.adapters.persistence.agent_memory_store import AgentMemoryStore

    store = AgentMemoryStore(tmp_path / "agent_memory.json")
    monkeypatch.setattr(nexus_mcp, "_agent_memory_store", lambda: store)
    return store


def test_handle_tool_call_blueprint_lifecycle_unit(monkeypatch, tmp_path):
    """blueprint_save -> blueprint_query -> blueprint_latest round-trip against
    an isolated store; duplicate content is deduplicated by content addressing."""
    store = _isolated_memory_store(monkeypatch, tmp_path)

    payload = {
        "agent_id": "xenom",
        "title": "Vendor an MCP tool",
        "goal": "Ship a third-party MCP server inside the repo",
        "steps": ["vendor source", "add launcher", "register mcp"],
        "files": ["vendor/rea", "scripts/rea_mcp.py"],
        "verify": ["pytest tests/unit/test_vendor_rea.py -q"],
        "tools": ["rea:open_binary"],
        "tags": "rea,mcp,vendor",
        "task_id": "task-blueprint-probe",
    }
    saved = nexus_mcp.handle_tool_call("blueprint_save", payload)
    assert "Blueprint saved" in saved

    found = nexus_mcp.handle_tool_call("blueprint_query", {"query": "vendor mcp rea", "k": 3})
    assert "BLUEPRINT: Vendor an MCP tool" in found
    assert "VERIFY:" in found and "STEPS:" in found

    latest = nexus_mcp.handle_tool_call("blueprint_latest", {"n": 5})
    assert "Vendor an MCP tool" in latest

    dup = nexus_mcp.handle_tool_call("blueprint_save", payload)
    assert "already stored" in dup
    assert len(store.latest(kind="blueprint", n=10)) == 1


def test_resolve_task_saves_auto_blueprint(monkeypatch, tmp_path):
    """Completing any task auto-saves a blueprint chunk (kind=blueprint) so the
    work is remembered as a reusable recipe."""
    store = _isolated_memory_store(monkeypatch, tmp_path)

    def fake_resolve(args, state):
        print(f"[{args.agent}] resolved task {args.task_id} (pending CEO verification)")

    monkeypatch.setattr(nexus_mcp, "cmd_resolve", fake_resolve)

    result = nexus_mcp.handle_tool_call(
        "resolve_task",
        {
            "agent_id": "xenom",
            "task_id": "task-auto-probe",
            "evidence": "pytest tests/unit/test_rea_agent_tools.py -q: 9 passed",
        },
    )
    assert "resolved task" in result
    assert "Auto-blueprint saved" in result
    blueprints = store.latest(kind="blueprint", n=5)
    assert blueprints and any("task-auto-probe" in b.text for b in blueprints)


def test_resolve_task_failure_does_not_save_blueprint(monkeypatch, tmp_path):
    """A refused resolution must not fabricate a blueprint."""
    store = _isolated_memory_store(monkeypatch, tmp_path)

    def fake_resolve(args, state):
        print(f"Task {args.task_id} not found")

    monkeypatch.setattr(nexus_mcp, "cmd_resolve", fake_resolve)

    result = nexus_mcp.handle_tool_call(
        "resolve_task",
        {"agent_id": "xenom", "task_id": "task-missing", "evidence": "n/a"},
    )
    assert "not found" in result
    assert "Auto-blueprint" not in result
    assert store.latest(kind="blueprint", n=5) == []


# ---------------------------------------------------------------------------
# The NEXUS backend tools - what Claude Desktop / Claude Code call.
# ---------------------------------------------------------------------------


def test_nexus_status_reports_the_backend(monkeypatch):
    """nexus_status surfaces the backend's health without touching stdout."""
    calls = []

    def fake_api(method, path, payload=None, timeout=180.0):
        calls.append((method, path))
        return 200, {
            "status": "healthy",
            "tools_loaded": 86,
            "components": {"llm": "configured"},
        }

    monkeypatch.setattr(nexus_mcp, "_nexus_api", fake_api)

    result = nexus_mcp.handle_tool_call("nexus_status", {})

    assert "NEXUS backend: healthy" in result
    assert "tools loaded: 86" in result
    assert "llm=configured" in result
    assert calls == [("GET", "/v1/system/health")]


def test_nexus_status_explains_an_unreachable_backend(monkeypatch):
    """A dead backend must say how to start it, not fail silently."""
    monkeypatch.setattr(
        nexus_mcp,
        "_nexus_api",
        lambda *a, **k: (0, {"error": "Connection refused"}),
    )

    result = nexus_mcp.handle_tool_call("nexus_status", {})

    assert "not reachable" in result
    assert "uvicorn" in result


def test_nexus_web_search_formats_the_results(monkeypatch):
    """nexus_web_search returns readable results from the private instance."""
    captured = {}

    def fake_api(method, path, payload=None, timeout=180.0):
        captured["method"] = method
        captured["path"] = path
        captured["payload"] = payload
        return 200, {
            "result": {
                "source": "searxng",
                "results": [
                    {
                        "title": "DAV School Jaddupur (Bhabua).",
                        "url": "https://davbhabua.org/",
                        "snippet": "School website.",
                    }
                ],
            }
        }

    monkeypatch.setattr(nexus_mcp, "_nexus_api", fake_api)

    result = nexus_mcp.handle_tool_call(
        "nexus_web_search", {"query": "dav school bhabua", "max_results": 3}
    )

    assert "source: searxng" in result
    assert "DAV School Jaddupur (Bhabua)." in result
    assert "https://davbhabua.org/" in result
    assert captured["method"] == "POST"
    assert captured["path"] == "/v1/tools/execute"
    assert captured["payload"]["tool_id"] == "web_search"
    assert captured["payload"]["params"]["query"] == "dav school bhabua"


def test_nexus_web_search_needs_a_query(monkeypatch):
    monkeypatch.setattr(
        nexus_mcp,
        "_nexus_api",
        lambda *a, **k: pytest.fail("the backend must not be called without a query"),
    )
    assert "needs a non-empty 'query'" in nexus_mcp.handle_tool_call("nexus_web_search", {})


def test_nexus_chat_returns_the_answer_and_its_provenance(monkeypatch):
    """nexus_chat returns NEXUS's answer plus the model that produced it."""
    captured = {}

    def fake_api(method, path, payload=None, timeout=180.0):
        captured["method"] = method
        captured["path"] = path
        captured["payload"] = payload
        return 200, {
            "response": "The principal is Rajesh Kumar Singh.",
            "session_id": "session-1",
            "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
            "provider_status": "live",
            "tools_used": ["web_search"],
            "memories_recalled": 6,
        }

    monkeypatch.setattr(nexus_mcp, "_nexus_api", fake_api)

    result = nexus_mcp.handle_tool_call(
        "nexus_chat", {"message": "Who is the principal?", "session_id": "session-1"}
    )

    assert "The principal is Rajesh Kumar Singh." in result
    assert "session_id: session-1" in result
    assert "nvidia/nemotron-3.5-lightning-30b-a3b (live)" in result
    assert "tools used: ['web_search']" in result
    assert captured["method"] == "POST"
    assert captured["path"] == "/v1/chat"
    assert captured["payload"]["message"] == "Who is the principal?"
    assert captured["payload"]["session_id"] == "session-1"


def test_nexus_chat_needs_a_message(monkeypatch):
    monkeypatch.setattr(
        nexus_mcp,
        "_nexus_api",
        lambda *a, **k: pytest.fail("the backend must not be called without a message"),
    )
    assert "needs a non-empty 'message'" in nexus_mcp.handle_tool_call("nexus_chat", {})


def test_nexus_memory_search_lists_recalled_memories(monkeypatch):
    captured = {}

    def fake_api(method, path, payload=None, timeout=180.0):
        captured["method"] = method
        captured["path"] = path
        return 200, [
            {"id": "m1", "content": "DAV School principal is Rajesh Kumar Singh.", "memory_type": "episodic"}
        ]

    monkeypatch.setattr(nexus_mcp, "_nexus_api", fake_api)

    result = nexus_mcp.handle_tool_call("nexus_memory_search", {"query": "dav school", "limit": 5})

    assert "Rajesh Kumar Singh" in result
    assert captured["method"] == "GET"
    assert captured["path"].startswith("/v1/memory/search?")
    assert "query=dav+school" in captured["path"]
    assert "limit=5" in captured["path"]


def test_nexus_memory_search_says_when_it_knows_nothing(monkeypatch):
    monkeypatch.setattr(nexus_mcp, "_nexus_api", lambda *a, **k: (200, []))
    result = nexus_mcp.handle_tool_call("nexus_memory_search", {"query": "nothing here"})
    assert "remembers nothing" in result


def test_nexus_api_reads_its_url_and_key_from_the_environment(monkeypatch):
    """The client must be configurable without editing code."""
    monkeypatch.setenv("NEXUS_API_URL", "http://nexus.internal:9000/")
    monkeypatch.setenv("NEXUS_API_KEY", "sk-other")

    assert nexus_mcp._nexus_api_url() == "http://nexus.internal:9000"
    assert nexus_mcp._nexus_api_key() == "sk-other"


def test_the_claude_desktop_installer_passes_the_windows_essentials():
    """The installed config must carry the env the server needs to start.

    Python on Windows loads the Winsock extension ``_overlapped`` through
    ``%SystemRoot%\\System32`` when ``asyncio`` is imported. Without
    ``SystemRoot`` the MCP server dies at import time with WinError 10106 and
    Claude Desktop only reports a dead server. The installer therefore copies
    these variables into the config's env block.
    """
    installer = REPO_ROOT / "scripts" / "install_claude_desktop_mcp.ps1"
    text = installer.read_text(encoding="utf-8")

    assert "SystemRoot" in text, "the installer must pass SystemRoot to the MCP server"
    for name in ("windir", "SystemDrive", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "APPDATA"):
        assert f'"{name}"' in text, f"{name} must be inherited by the MCP server"
    assert "NEXUS_API_URL" in text
    assert "NEXUS_API_KEY" in text
    assert "claude_desktop_config.json" in text
