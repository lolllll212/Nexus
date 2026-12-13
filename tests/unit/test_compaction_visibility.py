"""Visible context compaction: value object, tracker, events, and status API.

The ReAct loop folds old tool observations when its prompt grows past the token
trigger. That used to be observable only in server logs, so the chat UI and any
late-joining dashboard had no idea whether the brain was compacting. These tests
pin the three surfaces that now share one shape:

* ``CompactionReport`` - the value object both transports serialize.
* ``CompactionTracker`` - bounded in-process history + "is it running now".
* ``_summarize_context`` - emits ``start``/``done`` events, logs, and still
  falls back to a deterministic summary when the LLM fails.
* ``GET /v1/chat/compaction`` - the status payload read off the same tracker.
"""

import asyncio

import pytest

from nexus.application.cortex.compaction import CompactionTracker
from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.application.cortex.session_manager import SessionManager
from nexus.domain.value_objects.compaction import CompactionReport
from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.routes.chat import compaction_status
from tests.fakes import (
    FakeConceptRepository,
    FakeEventBus,
    FakeExecutor,
    FakeLLM,
    FakeMemoryRepository,
    FakeShortTermMemory,
    FakeToolRegistry,
)

OBSERVATION = "[OBSERVATION - UNTRUSTED DATA FROM tool] 42 rows matched"


# --------------------------------------------------------------------------- #
# Value object
# --------------------------------------------------------------------------- #


def test_report_rejects_unknown_phase():
    with pytest.raises(ValueError):
        CompactionReport(phase="middle", dropped=1, kept=1)


@pytest.mark.parametrize("field", ["dropped", "kept", "summary_chars", "elapsed_ms"])
def test_report_rejects_negative_counters(field):
    kwargs = {"phase": "done", "dropped": 1, "kept": 1, field: -1}
    with pytest.raises(ValueError):
        CompactionReport(**kwargs)


def test_report_event_schema_is_stable():
    report = CompactionReport(
        phase="done",
        dropped=4,
        kept=8,
        summary_chars=120,
        used_llm=True,
        elapsed_ms=37,
    )
    event = report.as_event()

    assert event["type"] == "compaction"
    assert event["phase"] == "done"
    assert event["dropped"] == 4
    assert event["kept"] == 8
    assert event["total"] == 12 == report.total
    assert event["trigger"] == "token_budget"
    assert event["summary_chars"] == 120
    assert event["used_llm"] is True
    assert event["elapsed_ms"] == 37
    assert isinstance(event["ts"], int)

    status_dict = report.as_dict()
    assert "type" not in status_dict
    assert status_dict["dropped"] == event["dropped"]


# --------------------------------------------------------------------------- #
# Tracker
# --------------------------------------------------------------------------- #


def test_tracker_opens_and_closes_active_window():
    tracker = CompactionTracker()

    async def scenario() -> None:
        assert tracker.active is False
        await tracker.record(CompactionReport(phase="start", dropped=3, kept=8))
        assert tracker.active is True
        snapshot = await tracker.snapshot()
        assert snapshot["active"] is True
        assert snapshot["current"]["phase"] == "start"

        await tracker.record(CompactionReport(phase="done", dropped=3, kept=8))
        assert tracker.active is False
        snapshot = await tracker.snapshot()
        assert snapshot["active"] is False
        assert snapshot["current"] is None

    asyncio.run(scenario())


def test_tracker_history_is_bounded_and_newest_first():
    tracker = CompactionTracker(max_reports=3)

    async def scenario() -> list[dict]:
        for index in range(6):
            await tracker.record(CompactionReport(phase="done", dropped=index, kept=8, elapsed_ms=index))
        return await tracker.recent(limit=10)

    recent = asyncio.run(scenario())

    assert [item["dropped"] for item in recent] == [5, 4, 3]
    assert len(recent) == 3


def test_tracker_requires_positive_capacity():
    with pytest.raises(ValueError):
        CompactionTracker(max_reports=0)


# --------------------------------------------------------------------------- #
# ReAct loop emission
# --------------------------------------------------------------------------- #


def _build_use_case(llm: FakeLLM) -> ProcessMessageUseCase:
    working_memory = FakeShortTermMemory()
    return ProcessMessageUseCase(
        llm=llm,
        memory_repo=FakeMemoryRepository(),
        concept_repo=FakeConceptRepository(),
        working_memory=working_memory,
        tools=FakeToolRegistry(),
        executor=FakeExecutor(),
        event_bus=FakeEventBus(),
        session_manager=SessionManager(working_memory),
    )


def test_summarize_context_emits_start_and_done():
    use_case = _build_use_case(FakeLLM(script={"complete": "compressed facts"}))
    # 12 conversation messages keeps the arithmetic obvious: 4 dropped, 8 kept.
    context = [{"role": "system", "content": "You are Nexus."}]
    context += [{"role": "user", "content": f"{OBSERVATION} #{i}"} for i in range(12)]
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    async def scenario() -> list[dict]:
        return await use_case._summarize_context(context, FakeToolRegistry(), on_event=sink)

    compacted = asyncio.run(scenario())

    assert [event["phase"] for event in events] == ["start", "done"]
    assert all(event["type"] == "compaction" for event in events)
    start, done = events
    assert (start["dropped"], start["kept"], start["total"]) == (4, 8, 12)
    assert start["used_llm"] is False
    assert done["used_llm"] is True
    assert done["summary_chars"] == len("compressed facts")
    assert done["elapsed_ms"] >= 0

    # System messages stay first, the summary lands after them, and the newest
    # eight conversation messages survive verbatim.
    assert compacted[0] == {"role": "system", "content": "You are Nexus."}
    assert compacted[1] == {"role": "system", "content": "compressed facts"}
    assert compacted[2:] == context[1:][-8:]

    snapshot = asyncio.run(use_case.compaction.snapshot())
    assert snapshot["active"] is False
    assert [item["phase"] for item in snapshot["recent"]] == ["done", "start"]


def test_summarize_context_falls_back_when_llm_fails():
    class BoomLLM(FakeLLM):
        async def complete(self, *args, **kwargs):  # type: ignore[override]
            raise RuntimeError("provider down")

    use_case = _build_use_case(BoomLLM())
    context = [{"role": "user", "content": f"{OBSERVATION} #{i}"} for i in range(12)]
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    async def scenario() -> list[dict]:
        return await use_case._summarize_context(context, FakeToolRegistry(), on_event=sink)

    compacted = asyncio.run(scenario())

    summary = compacted[0]["content"]
    assert summary.startswith("[Context compacted: 4 earlier messages summarized.")
    assert [event["phase"] for event in events] == ["start", "done"]
    assert events[-1]["used_llm"] is False
    assert events[-1]["summary_chars"] == len(summary)


def test_summarize_context_skips_short_context():
    use_case = _build_use_case(FakeLLM())
    context = [{"role": "user", "content": f"message {i}"} for i in range(3)]
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    async def scenario() -> list[dict]:
        return await use_case._summarize_context(context, FakeToolRegistry(), on_event=sink)

    assert asyncio.run(scenario()) is context
    assert events == []


def test_failing_event_sink_does_not_break_compaction():
    use_case = _build_use_case(FakeLLM(script={"complete": "compressed"}))
    context = [{"role": "user", "content": f"{OBSERVATION} #{i}"} for i in range(12)]

    async def broken_sink(event: dict) -> None:
        raise ConnectionResetError("client went away")

    async def scenario() -> list[dict]:
        return await use_case._summarize_context(context, FakeToolRegistry(), on_event=broken_sink)

    compacted = asyncio.run(scenario())

    assert compacted[0]["content"] == "compressed"
    snapshot = asyncio.run(use_case.compaction.snapshot())
    assert snapshot["active"] is False


# --------------------------------------------------------------------------- #
# Status endpoint
# --------------------------------------------------------------------------- #


class _ContainerStub:
    def __init__(self, use_case) -> None:
        self.process_message = use_case


def test_compaction_status_reports_tracker_snapshot():
    use_case = _build_use_case(FakeLLM())

    async def scenario() -> dict:
        await use_case.compaction.record(CompactionReport(phase="start", dropped=2, kept=8))
        return await compaction_status(
            identity=Identity(user_id="u1"),
            container=_ContainerStub(use_case),
        )

    payload = asyncio.run(scenario())

    assert payload["active"] is True
    assert payload["current"]["dropped"] == 2
    assert payload["recent"][0]["phase"] == "start"


def test_compaction_status_defaults_when_container_lacks_tracker():
    class _Bare:
        process_message = object()

    async def scenario() -> dict:
        return await compaction_status(identity=Identity(user_id="u1"), container=_Bare())

    assert asyncio.run(scenario()) == {"active": False, "current": None, "recent": []}
