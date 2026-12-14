"""Programmatic tool calling runs one bounded script through workspace tools.

The tests use a fake invoker, so they never touch the host workspace: the
runner owns the subprocess and the bridge, and the fake owns the tool results.
"""

from __future__ import annotations

import json

import pytest

from nexus.infrastructure.adapters.sandbox.programmatic_tool_runner import (
    MAX_SUB_CALLS_PER_SCRIPT,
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
            self.files[params["path"]] = original.replace(
                params["old_text"], params["new_text"]
            )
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
    result = await run_tool_script(
        "def broken(:\n    pass\n", timeout_s=10, invoker=FakeWorkspace()
    )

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


async def test_the_script_gets_fresh_bridge_config_and_the_workspace_cwd(
    monkeypatch, _isolated_workspace
):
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
    reasoning = (
        'TOOL_CALL: {"tool_id": "run_tool_script", "params": {"code": "'
        + code
        + '"}}'
    )

    calls = _parse(reasoning)

    assert len(calls) == 1
    assert calls[0]["tool_id"] == "run_tool_script"
    assert calls[0]["params"]["code"] == code


def test_the_parser_keeps_an_unbalanced_brace_inside_a_string():
    """``print("{")`` must not truncate the call at the brace in the string."""
    reasoning = "TOOL_CALL: " + json.dumps(
        {"tool_id": "run_tool_script", "params": {"code": 'print("{")'}}
    )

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
