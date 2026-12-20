"""A failed tool call must not sink the calls that succeeded beside it.

Three failures used to reach the user as one wrong answer:

1. **One call raised.** The turn ran its calls through ``asyncio.gather``, so
   the first exception propagated, cancelled the siblings and ended the turn
   - four good results were lost because a fifth tool crashed.
2. **A failure was counted as a success.** The loop decided "this call worked"
   by looking for an ``error`` key, so ``{"ok": false}``, ``{"success": false}``
   and a non-zero exit code were reported to the model as good results, and
   the model then wrote a success claim the quality gate rejected.
3. **The failure was invisible.** With five parallel calls, a failure text was
   buried among successes and the model answered as if everything worked.

The fix: contain each call, judge failure by the gate's own definition, retry
only transient read-only failures, and carry one turn-level digest that names
every failed call.
"""

from __future__ import annotations

from typing import Any

import pytest

from nexus.domain.entities.tool import Tool
from nexus.domain.value_objects.schema import JSONSchema
from tests.fakes.container import FakeContainer

TOOL_CALL_TMPL = 'TOOL_CALL: {{"tool_id": "{tid}", "params": {{"value": "{value}"}}}}'


class ScriptedLLM:
    """Replays a fixed list of assistant turns and records every call."""

    def __init__(self, turns: list[str]) -> None:
        self.turns = turns
        self.calls: list[list[dict]] = []

    async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None) -> str:
        self.calls.append(messages)
        return self.turns[min(len(self.calls) - 1, len(self.turns) - 1)]

    async def extract_structured(self, content, schema, instructions="") -> dict:
        return {}

    def last_context(self) -> str:
        return "\n".join(str(message.get("content", "")) for message in self.calls[-1])


def _tool(tool_id: str) -> Tool:
    return Tool(
        id=tool_id,
        name=tool_id,
        description="Test tool.",
        input_schema=JSONSchema(
            properties={"value": {"type": "string"}},
            required=["value"],
        ),
        output_schema=JSONSchema(properties={"result": {"type": "string"}}),
    )


def _call(tool_id: str, value: str = "x") -> str:
    return TOOL_CALL_TMPL.format(tid=tool_id, value=value)


async def _wire(llm: ScriptedLLM, tool_ids: list[str], executor: Any) -> FakeContainer:
    fake = FakeContainer()
    for tool_id in tool_ids:
        await fake.tool_registry.register(_tool(tool_id))
    fake.process_message._executor = executor
    fake.process_message._llm = llm
    fake.process_message._tool_retry_attempts = 2
    return fake


class _Executor:
    """Per-tool behaviour: a value, an exception, or a returned payload."""

    def __init__(self, behaviour: dict[str, Any]) -> None:
        self.behaviour = behaviour
        self.calls: list[str] = []

    async def execute(self, tool_id: str, params: dict) -> Any:
        self.calls.append(tool_id)
        outcome = self.behaviour[tool_id]
        if isinstance(outcome, Exception):
            raise outcome
        if callable(outcome):
            return outcome()
        return outcome


async def test_one_raising_call_does_not_lose_its_successful_siblings():
    """The crash is contained, the good result survives, the turn completes."""
    llm = ScriptedLLM(
        [
            _call("read_file", "a") + "\n" + _call("grep", "b"),
            "FINAL ANSWER: The listing was found; the read failed.",
        ]
    )
    executor = _Executor(
        {
            "read_file": RuntimeError("the tool exploded before it could report"),
            "grep": {"ok": True, "result": "three matches"},
        }
    )
    fake = await _wire(llm, ["read_file", "grep"], executor)

    result = await fake.process_message.execute(user_id="u", message="inspect the workspace")

    assert "three matches" in llm.last_context()
    assert "exploded" in llm.last_context()
    assert result.response


async def test_an_ok_false_payload_counts_as_a_failure():
    """`{"ok": false}` is a failure - the old check only looked for "error"."""
    llm = ScriptedLLM([_call("grep", "a"), "FINAL ANSWER: The search was denied."])
    executor = _Executor({"grep": {"ok": False, "error": "permission denied"}})
    fake = await _wire(llm, ["grep"], executor)

    await fake.process_message.execute(user_id="u", message="search the workspace")

    assert "[TURN FAILURE DIGEST]" in llm.last_context()
    assert "grep" in llm.last_context()


async def test_a_transient_failure_is_retried_and_a_permanent_one_is_not():
    """A timeout may succeed on a second try; a missing file never will."""
    llm = ScriptedLLM(
        [
            _call("web_search", "a") + "\n" + _call("read_file", "b"),
            "FINAL ANSWER: The search timed out and the file is missing.",
        ]
    )
    executor = _Executor(
        {
            "web_search": {"error": "upstream request timed out"},
            "read_file": {"error": "file not found: data/x.py"},
        }
    )
    fake = await _wire(llm, ["web_search", "read_file"], executor)

    await fake.process_message.execute(user_id="u", message="search and read")

    assert executor.calls.count("web_search") == 2, "a transient failure must be retried once"
    assert executor.calls.count("read_file") == 1, "a permanent failure must not be retried"


async def test_the_digest_names_the_failed_calls_and_not_the_ones_that_worked():
    llm = ScriptedLLM(
        [
            _call("read_file", "a") + "\n" + _call("grep", "b") + "\n" + _call("list_directory", "c"),
            "FINAL ANSWER: Two calls failed; the directory listing worked.",
        ]
    )
    executor = _Executor(
        {
            "read_file": RuntimeError("boom"),
            "grep": {"ok": False, "error": "permission denied"},
            "list_directory": {"ok": True, "result": "src, tests"},
        }
    )
    fake = await _wire(llm, ["read_file", "grep", "list_directory"], executor)

    await fake.process_message.execute(user_id="u", message="inspect the workspace")

    digest = [
        str(message.get("content", ""))
        for message in llm.calls[-1]
        if "[TURN FAILURE DIGEST]" in str(message.get("content", ""))
    ]
    assert digest, "the turn must carry a failure digest"
    assert "read_file" in digest[0]
    assert "grep" in digest[0]
    assert "list_directory" not in digest[0], "a successful call is not a failure"


async def test_a_turn_with_no_failures_carries_no_digest():
    llm = ScriptedLLM([_call("grep", "a"), "FINAL ANSWER: Found it."])
    executor = _Executor({"grep": {"ok": True, "result": "one match"}})
    fake = await _wire(llm, ["grep"], executor)

    await fake.process_message.execute(user_id="u", message="search the workspace")

    assert "[TURN FAILURE DIGEST]" not in llm.last_context()


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": False},
        {"success": False},
        {"error": "boom"},
        {"returncode": 1},
        {"exit_code": "127"},
        "error: boom",
        "Traceback (most recent call last):",
    ],
)
def test_the_gate_and_the_loop_agree_on_what_a_failure_is(payload):
    """One definition of failure, shared by the quality gate and the loop."""
    from nexus.domain.value_objects.execution_quality import tool_result_failed

    assert tool_result_failed(payload) is True


@pytest.mark.parametrize(
    "payload",
    [
        {"ok": True},
        {"success": True},
        {"returncode": 0},
        {"output": "4 passed, 0 failed", "duration_ms": 12},
        "4 passed, 0 failed",
        "",
        None,
    ],
)
def test_a_successful_result_is_not_a_failure(payload):
    from nexus.domain.value_objects.execution_quality import tool_result_failed

    assert tool_result_failed(payload) is False
