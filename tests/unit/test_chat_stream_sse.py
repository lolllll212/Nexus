"""SSE contract tests for /v1/chat/stream.

The chat UI treats "stream ended without an answer" as a hard failure. Two
backend behaviours used to produce exactly that:

1. The generator broke out of its read loop after a fixed idle window. A
   Deep/Max-effort model can spend minutes inside one completion, so the
   answer was produced later and dropped on the floor.
2. If the use case finished between the last queue read and the drain, no
   ``answer`` frame was written even though the result carried the text.

These tests pin the contract: the stream stays open with heartbeat comments,
and it always emits the final answer before ``metadata``/``done``.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from fastapi.testclient import TestClient

from nexus.application.cortex.react_prompt import REACT_SYSTEM_PROMPT
from nexus.infrastructure.api.main import create_app
from nexus.infrastructure.api.routes import chat as chat_routes
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def _result(response: str) -> SimpleNamespace:
    return SimpleNamespace(
        response=response,
        session_id="sse-session",
        response_id="sse-response",
        guardrail=None,
        context_sources=[],
        execution=None,
        quality=None,
        coding=None,
        artifacts=[],
        usage=[],
    )


def _client_with(fake: FakeContainer) -> TestClient:
    client = TestClient(create_app())
    client.app.state.container = fake
    return client


def _events(lines: list[str]) -> tuple[list[dict], int]:
    events: list[dict] = []
    heartbeats = 0
    for line in lines:
        if line.startswith(":"):
            heartbeats += 1
        if not line.startswith("data: "):
            continue
        events.append(json.loads(line[len("data: ") :]))
    return events, heartbeats


def test_stream_survives_idle_timeout_and_delivers_answer(monkeypatch):
    """A slow ReAct turn must not end the stream before its answer."""
    monkeypatch.setattr(chat_routes, "SSE_HEARTBEAT_SECONDS", 0.05)
    fake = FakeContainer()

    async def slow_execute(**kwargs):
        on_event = kwargs["on_event"]
        await on_event({"type": "thought", "content": "working on it"})
        # Longer than four heartbeat intervals: the old generator broke here.
        await asyncio.sleep(0.2)
        await on_event({"type": "answer", "content": "slow but real", "response_id": "r1"})
        return _result("slow but real")

    fake.process_message.execute = slow_execute  # type: ignore[method-assign]
    client = _client_with(fake)

    with client.stream(
        "POST",
        "/v1/chat/stream",
        json={"message": "explain conservation of mass", "session_id": "sse-1"},
        headers=AUTH,
    ) as resp:
        assert resp.status_code == 200
        lines = list(resp.iter_lines())

    events, heartbeats = _events(lines)
    types = [e["type"] for e in events]
    assert heartbeats >= 1, "stream must send keepalive comments while the loop is silent"
    assert types[0] == "start"
    assert types[-1] == "done"
    assert "answer" in types
    answer = next(e for e in events if e["type"] == "answer")
    assert answer["content"] == "slow but real"
    # The answer frame carries the model changer metadata like the start frame.
    assert answer["model"] is not None


def test_stream_emits_answer_when_use_case_did_not(monkeypatch):
    """The route must synthesize the answer frame from the result if needed."""
    monkeypatch.setattr(chat_routes, "SSE_HEARTBEAT_SECONDS", 0.05)
    fake = FakeContainer()

    async def silent_execute(**kwargs):
        await kwargs["on_event"]({"type": "thought", "content": "done thinking"})
        return _result("answer from the result object")

    fake.process_message.execute = silent_execute  # type: ignore[method-assign]
    client = _client_with(fake)

    with client.stream(
        "POST",
        "/v1/chat/stream",
        json={"message": "give me the final answer", "session_id": "sse-2"},
        headers=AUTH,
    ) as resp:
        assert resp.status_code == 200
        lines = list(resp.iter_lines())

    events, _ = _events(lines)
    types = [e["type"] for e in events]
    assert "answer" in types, "an answer must never be dropped"
    answer = next(e for e in events if e["type"] == "answer")
    assert answer["content"] == "answer from the result object"
    assert types.index("answer") < types.index("metadata") < types.index("done")


async def test_system_prompt_is_first_and_react_prompt_injected_once():
    """Per-request personas (coding/agent/capability) must reach the model.

    The prompt-store regression dropped the caller's ``system_prompt`` and
    injected the ReAct framework prompt twice. Both change model behaviour.
    """
    fake = FakeContainer()

    class RecordingLLM:
        def __init__(self) -> None:
            self.calls: list[list[dict]] = []

        async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None):
            self.calls.append(messages)
            return "FINAL ANSWER: checklist ready"

        async def extract_structured(self, content, schema, instructions=""):
            return {}

    llm = RecordingLLM()
    fake.process_message._llm = llm  # type: ignore[attr-defined]

    result = await fake.process_message.execute(
        user_id="u1",
        message="Summarize the deployment checklist for the release.",
        tenant_id="t1",
        system_prompt="PERSONA-XYZ: you are the coding specialist.",
    )

    assert result.response
    assert llm.calls, "the ReAct loop must call the model"
    first = llm.calls[0]
    assert first[0]["role"] == "system"
    assert "PERSONA-XYZ" in first[0]["content"]

    react_prompts = [
        m for m in first if m.get("role") == "system" and m.get("content") == REACT_SYSTEM_PROMPT
    ]
    assert len(react_prompts) == 1, "the ReAct framework prompt must not be duplicated"
