"""Programmatic tool calling runs one bounded script through workspace tools.

The tests use a fake invoker, so they never touch the host workspace: the
runner owns the subprocess and the bridge, and the fake owns the tool results.
"""

from __future__ import annotations

import asyncio
import contextvars
import json

import pytest

from nexus.infrastructure.adapters.sandbox.programmatic_tool_runner import (
    DEFAULT_SCRIPT_TIMEOUT_SECONDS,
    MAX_SCRIPT_OUTPUT_CHARS,
    MAX_SCRIPT_TIMEOUT_SECONDS,
    MAX_SUB_CALLS_PER_SCRIPT,
    _clamp_timeout,
    run_tool_script,
)


@pytest.fixture(autouse=True)
def _isolated_workspace(monkeypatch, tmp_path):
    """Point the sandbox at a throwaway workspace and drop leaked bridge vars.

    pytest loads the repo ``.env``; without this every run would inherit the
    developer's workspace and any stale bridge configuration.
    """
    for key in (
        "NEXUS_TOOL_BRIDGE_HOST",
        "NEXUS_TOOL_BRIDGE_PORT",
        "NEXUS_TOOL_BRIDGE_TOKEN",
        "NEXUS_TOOL_BRIDGE_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    return tmp_path


class FakeWorkspace:
    """A tiny stand-in for the registry executor."""

    def __init__(self) -> None:
        self.files: dict[str, str] = {}
        self.calls: list[tuple[str, dict]] = []

    async def __call__(self, tool: str, params: dict) -> dict:
        self.calls.append((tool, params))
        if tool == "write_file":
            self.files[params["path"]] = params["content"]
            return {"path": params["path"], "bytes": len(params["content"])}
        if tool == "edit_file":
            original = self.files.get(params["path"], "")
            self.files[params["path"]] = original.replace(params["old_text"], params["new_text"])
            return {"path": params["path"], "edits": 1}
        if tool == "read_file":
            return {
                "content": self.files.get(params["path"], ""),
                "total_lines": len(self.files.get(params["path"], "").splitlines()),
            }
        if tool == "run_python":
            return {"output": "2", "duration_ms": 1}
        return {"error": f"unknown tool {tool}"}


HAPPY_SCRIPT = """
import nexus_tools as nt

nt.write_file("demo.py", "def add(a, b):\\n    return a - b\\n")
nt.edit_file("demo.py", "a - b", "a + b")
content = nt.read_file("demo.py")["content"]
print(content.strip())
print("expected path: ValueError: Negative amounts are not allowed")
"""


async def test_a_script_reads_edits_and_verifies_in_one_call():
    workspace = FakeWorkspace()

    result = await run_tool_script(HAPPY_SCRIPT, timeout_s=10, invoker=workspace)

    assert "error" not in result
    assert "return a + b" in result["output"]
    assert [call["tool"] for call in result["sub_calls"]] == [
        "write_file",
        "edit_file",
        "read_file",
    ]
    assert all(call["ok"] for call in result["sub_calls"])
    assert workspace.files["demo.py"] == "def add(a, b):\n    return a + b\n"


async def test_a_tool_outside_the_allowlist_is_rejected_on_the_host():
    workspace = FakeWorkspace()
    script = """
import nexus_tools as nt

try:
    nt.call("run_shell", command="echo escape")
except nt.NexusToolError as exc:
    print("blocked:", exc)
"""

    result = await run_tool_script(script, timeout_s=10, invoker=workspace)

    assert workspace.calls == []
    assert result["sub_calls"] == []
    assert "not available inside run_tool_script" in result["error"]


async def test_an_approval_required_result_is_never_bypassed():
    class ApprovalWorkspace(FakeWorkspace):
        async def __call__(self, tool: str, params: dict) -> dict:
            self.calls.append((tool, params))
            return {
                "error": "Approval required for write_file on this path.",
                "approval_required": True,
            }

    workspace = ApprovalWorkspace()
    script = """
import nexus_tools as nt

nt.write_file("approved.py", "print('needs approval')")
"""

    result = await run_tool_script(script, timeout_s=10, invoker=workspace)

    assert len(result["sub_calls"]) == 1
    assert result["sub_calls"][0]["ok"] is False
    assert "Approval required" in result["error"]
    assert workspace.files == {}


async def test_the_sub_call_cap_is_enforced_on_the_host():
    workspace = FakeWorkspace()
    script = """
import nexus_tools as nt

for index in range(30):
    try:
        nt.read_file("demo.py")
    except nt.NexusToolError as exc:
        print("stopped:", exc)
        break
"""

    result = await run_tool_script(script, timeout_s=20, invoker=workspace)

    assert len(workspace.calls) == MAX_SUB_CALLS_PER_SCRIPT
    assert len(result["sub_calls"]) == MAX_SUB_CALLS_PER_SCRIPT
    assert f"at most {MAX_SUB_CALLS_PER_SCRIPT}" in result["error"]


async def test_a_syntax_error_is_a_structured_failure():
    result = await run_tool_script("def broken(:\n    pass\n", timeout_s=10, invoker=FakeWorkspace())

    assert "SyntaxError" in result["error"]
    assert result["sub_calls"] == []


async def test_a_runtime_exception_keeps_the_partial_sub_calls():
    workspace = FakeWorkspace()
    workspace.files["demo.py"] = "value = 1\n"
    script = """
import nexus_tools as nt

nt.read_file("demo.py")
raise RuntimeError("boom")
"""

    result = await run_tool_script(script, timeout_s=10, invoker=workspace)

    assert "RuntimeError: boom" in result["error"]
    assert [call["tool"] for call in result["sub_calls"]] == ["read_file"]
    assert result["sub_calls"][0]["ok"] is True


async def test_a_timed_out_script_keeps_its_partial_sub_calls():
    workspace = FakeWorkspace()
    workspace.files["demo.py"] = "value = 1\n"
    script = """
import time
import nexus_tools as nt

nt.read_file("demo.py")
time.sleep(10)
"""

    result = await run_tool_script(script, timeout_s=1, invoker=workspace)

    assert "timed out after 1s" in result["error"]
    assert [call["tool"] for call in result["sub_calls"]] == ["read_file"]


async def test_the_script_gets_fresh_bridge_config_and_the_workspace_cwd(monkeypatch, _isolated_workspace):
    monkeypatch.setenv("NEXUS_TOOL_BRIDGE_PORT", "1")
    monkeypatch.setenv("NEXUS_TOOL_BRIDGE_TOKEN", "stale-token")
    script = """
import os
print(os.environ["NEXUS_TOOL_BRIDGE_PORT"])
print("stale" if os.environ["NEXUS_TOOL_BRIDGE_TOKEN"] == "stale-token" else "fresh")
print(os.getcwd())
"""

    result = await run_tool_script(script, timeout_s=10, invoker=FakeWorkspace())

    assert "error" not in result
    port, token_state, cwd = result["output"].strip().splitlines()
    assert port.isdigit() and port != "1"
    assert token_state == "fresh"
    assert cwd.strip() == str(_isolated_workspace.resolve())


async def test_a_script_can_return_structured_json_without_flooding_the_context():
    script = """
import json
print(json.dumps({"changed": 2, "verified": True}))
"""

    result = await run_tool_script(script, timeout_s=10, invoker=FakeWorkspace())

    assert json.loads(result["output"]) == {"changed": 2, "verified": True}
    assert result["sub_calls"] == []


async def test_bulk_output_is_truncated_to_the_context_budget():
    result = await run_tool_script('print("x" * 7000)', timeout_s=10, invoker=FakeWorkspace())

    assert "error" not in result
    assert "[truncated" in result["output"]
    assert len(result["output"]) < MAX_SCRIPT_OUTPUT_CHARS + 200
    assert result["output"].startswith("x")


def test_the_timeout_is_clamped_between_one_and_thirty_seconds():
    assert _clamp_timeout(0) == 1
    assert _clamp_timeout(-5) == 1
    assert _clamp_timeout(5) == 5
    assert _clamp_timeout(999) == MAX_SCRIPT_TIMEOUT_SECONDS == 30
    assert _clamp_timeout(None) == DEFAULT_SCRIPT_TIMEOUT_SECONDS
    assert _clamp_timeout("not-an-int") == DEFAULT_SCRIPT_TIMEOUT_SECONDS


async def test_concurrent_sub_calls_cannot_exceed_the_host_cap():
    class SlowWorkspace(FakeWorkspace):
        async def __call__(self, tool: str, params: dict) -> dict:
            self.calls.append((tool, params))
            await asyncio.sleep(0.05)
            return {"content": "x", "total_lines": 1}

    workspace = SlowWorkspace()
    script = """
import concurrent.futures
import nexus_tools as nt

def read_one(index):
    try:
        nt.read_file(f"f{index}.py")
        return 1
    except nt.NexusToolError:
        return 0

with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
    done = sum(pool.map(read_one, range(30)))
print(f"ran {done}")
"""

    result = await run_tool_script(script, timeout_s=10, invoker=workspace)

    assert len(workspace.calls) == MAX_SUB_CALLS_PER_SCRIPT
    assert len(result["sub_calls"]) == MAX_SUB_CALLS_PER_SCRIPT
    assert all(call["tool"] == "read_file" for call in result["sub_calls"])
    assert f"at most {MAX_SUB_CALLS_PER_SCRIPT}" in result["error"]
    assert "ran 20" in result["output"]


async def test_contextvars_reach_the_invoker_on_the_bridge_task():
    tenant = contextvars.ContextVar("tenant", default="missing")
    seen: list[str] = []

    async def invoker(tool: str, params: dict) -> dict:
        seen.append(tenant.get())
        return {"content": "ok", "total_lines": 1}

    token = tenant.set("tenant-A")
    try:
        result = await run_tool_script(
            'import nexus_tools as nt\nprint(nt.read_file("demo.py")["content"])',
            timeout_s=10,
            invoker=invoker,
        )
    finally:
        tenant.reset(token)

    assert "error" not in result
    assert seen == ["tenant-A"]
    assert "ok" in result["output"]


async def test_sub_calls_emit_live_start_and_end_events():
    from nexus.infrastructure.adapters.sandbox.programmatic_tool_runner import (
        reset_event_sink,
        set_event_sink,
    )

    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(dict(event))

    token = set_event_sink(sink)
    try:
        result = await run_tool_script(HAPPY_SCRIPT, timeout_s=10, invoker=FakeWorkspace())
    finally:
        reset_event_sink(token)

    assert "error" not in result
    assert [(event["phase"], event["tool"], event.get("index")) for event in events] == [
        ("start", "write_file", 0),
        ("end", "write_file", 0),
        ("start", "edit_file", 1),
        ("end", "edit_file", 1),
        ("start", "read_file", 2),
        ("end", "read_file", 2),
    ]
    assert all(event["type"] == "tool_script" for event in events)
    end_events = [event for event in events if event["phase"] == "end"]
    assert all(event["ok"] is True and event["duration_ms"] >= 0 for event in end_events)


async def test_run_python_helper_is_accepted_by_the_real_tool_schema():
    from nexus.infrastructure.adapters.execution.builtin_tools import core_builtin_tools
    from nexus.infrastructure.adapters.execution.registry_tool_executor import (
        RegistryBackedToolExecutor,
    )
    from tests.fakes import FakeSandbox, FakeToolRegistry

    registry = FakeToolRegistry()
    for tool in core_builtin_tools():
        await registry.register(tool)
    executor = RegistryBackedToolExecutor(registry, FakeSandbox(), {})
    script = """
import nexus_tools as nt

first = nt.run_python("print(1)")
second = nt.run_python("print(2)", timeout=5)
print(first["output"].strip())
print(second["output"].strip())
"""

    result = await run_tool_script(script, timeout_s=10, invoker=executor.execute)

    assert "error" not in result
    assert [call["tool"] for call in result["sub_calls"]] == [
        "run_python",
        "run_python",
    ]
    assert all(call["ok"] for call in result["sub_calls"])
    assert "Fake sandbox executed code successfully" in result["output"]


async def test_a_missing_workspace_root_returns_a_structured_error(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path / "does-not-exist"))

    result = await run_tool_script("print('hi')", timeout_s=10, invoker=FakeWorkspace())

    assert "workspace root is not a directory" in result["error"]
    assert result["sub_calls"] == []


# --------------------------------------------------------------------------- #
#  The textual TOOL_CALL parser must survive a real script payload
# --------------------------------------------------------------------------- #


def _parse(reasoning: str):
    from nexus.application.cortex.process_message import ProcessMessageUseCase

    use_case = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    return use_case._parse_tool_calls(reasoning)


def test_the_parser_accepts_raw_newlines_and_braces_inside_the_script_code():
    """Models write code with real newlines and dict/set/f-string braces.

    The old parser counted every brace, including the ones inside the JSON
    string, and ``json.loads`` rejected the raw newlines - so a perfectly
    valid run_tool_script call came back as an unparseable reply.
    """
    code = (
        "import nexus_tools as nt\n"
        "values = {'a': 1}\n"
        "print(values['a'])\n"
        "nt.write_file('demo.py', 'x = {1, 2}')\n"
    )
    reasoning = 'TOOL_CALL: {"tool_id": "run_tool_script", "params": {"code": "' + code + '"}}'

    calls = _parse(reasoning)

    assert len(calls) == 1
    assert calls[0]["tool_id"] == "run_tool_script"
    assert calls[0]["params"]["code"] == code


def test_the_parser_keeps_an_unbalanced_brace_inside_a_string():
    """``print("{")`` must not truncate the call at the brace in the string."""
    reasoning = "TOOL_CALL: " + json.dumps({"tool_id": "run_tool_script", "params": {"code": 'print("{")'}})

    calls = _parse(reasoning)

    assert len(calls) == 1
    assert calls[0]["params"]["code"] == 'print("{")'


def test_two_markers_still_parse_after_a_script_payload():
    reasoning = (
        'TOOL_CALL: {"tool_id": "run_tool_script", "params": {"code": "print({\'a\': 1})"}}\n'
        'TOOL_CALL: {"tool_id": "read_file", "params": {"path": "demo.py"}}'
    )

    calls = _parse(reasoning)

    assert [call["tool_id"] for call in calls] == ["run_tool_script", "read_file"]


async def test_unlimited_mode_removes_the_sub_call_cap(monkeypatch):
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    workspace = FakeWorkspace()
    script = """
import nexus_tools as nt

for index in range(30):
    nt.read_file("demo.py")
print("all done")
"""

    result = await run_tool_script(script, timeout_s=1, invoker=workspace)

    assert "error" not in result
    assert len(workspace.calls) == 30
    assert len(result["sub_calls"]) == 30
    assert "all done" in result["output"]


async def test_unlimited_mode_skips_output_and_code_truncation(monkeypatch):
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    result = await run_tool_script('print("x" * 7000)', timeout_s=1, invoker=FakeWorkspace())

    assert "error" not in result
    assert "[truncated" not in result["output"]
    assert "x" * 7000 in result["output"]


def test_unlimited_mode_disables_the_timeout_clamp(monkeypatch):
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")

    assert _clamp_timeout(10) is None
    assert _clamp_timeout(None) is None
    assert _clamp_timeout(999) is None
