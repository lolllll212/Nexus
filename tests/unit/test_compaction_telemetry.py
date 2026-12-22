"""Tests verifying OpenCode+ context usage telemetry enriches compaction without altering drop logic."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.value_objects.compaction import CompactionReport
from tests.fakes.container import FakeContainer


def test_compaction_report_omits_telemetry_when_absent():
    event = CompactionReport(phase="start", dropped=2, kept=8).as_event()
    assert "context_buckets" not in event
    assert "context_urgency" not in event
    assert "eviction_candidates" not in event


async def test_summarize_context_emits_tool_bucket_telemetry_and_keeps_last_8():
    fake = FakeContainer()
    uc = fake.process_message
    events: list[dict] = []

    async def sink(ev: dict) -> None:
        events.append(ev)

    big_obs = (
        "[OBSERVATION - UNTRUSTED DATA FROM read_file]\n"
        '<tool_output name="read_file">\n'
        + ("def handler():\n    return 42\n" * 160)
        + "\n</tool_output>\n[END OBSERVATION]"
    )
    context: list[dict] = [{"role": "system", "content": "System prompt"}]
    context.append({"role": "user", "content": big_obs})
    for i in range(10):
        context.append({"role": "user", "content": f"turn {i}"})

    compacted = await uc._summarize_context(context, fake.tool_registry, on_event=sink)
    # Exact legacy drop logic preserved: 1 system + 1 summary + last 8 conv msgs = 10.
    assert len(compacted) == 10
    assert compacted[-1]["content"] == "turn 9"

    comp_events = [e for e in events if e.get("type") == "compaction"]
    assert [e["phase"] for e in comp_events] == ["start", "done"]
    start_ev, done_ev = comp_events
    assert start_ev["context_buckets"]["files"] > 500
    assert start_ev["context_urgency"] in {"ok", "watch", "compact_now", "critical"}
    assert start_ev["eviction_candidates"][0]["bucket"] == "files"
    assert start_ev["eviction_candidates"][0]["action"] == "page_to_arena"
    assert done_ev["context_buckets"].get("files", 0) < start_ev["context_buckets"]["files"]
