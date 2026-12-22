"""Compaction report - the observable shape of a context compaction.

The ReAct loop drops old tool observations when the prompt grows past its
token trigger and replaces them with one compressed paragraph. This value
object is the machine-readable record of that step: how many messages were
folded, how many were kept verbatim, whether an LLM produced the summary, and
how long it took. The SSE ``compaction`` frame, the status endpoint, and the
web status pill all render this same shape, so the three surfaces cannot drift.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

PHASES = ("start", "done")


@dataclass(frozen=True, slots=True)
class CompactionReport:
    """One compaction phase, exposed to events, logs and the status endpoint."""

    phase: str
    dropped: int
    kept: int
    trigger: str = "token_budget"
    summary_chars: int = 0
    used_llm: bool = False
    elapsed_ms: int = 0
    occurred_at: float = field(default_factory=time.time)
    context_buckets: dict[str, int] | None = None
    context_urgency: str | None = None
    eviction_candidates: tuple[dict[str, Any], ...] = ()

    def __post_init__(self) -> None:
        if self.phase not in PHASES:
            raise ValueError(f"phase must be one of {PHASES}, got {self.phase!r}")
        if self.dropped < 0 or self.kept < 0:
            raise ValueError("dropped and kept must not be negative")
        if self.summary_chars < 0:
            raise ValueError("summary_chars must not be negative")
        if self.elapsed_ms < 0:
            raise ValueError("elapsed_ms must not be negative")

    @property
    def total(self) -> int:
        return self.dropped + self.kept

    def as_event(self) -> dict:
        """The SSE frame payload (``type`` is added by the emitter)."""
        payload: dict[str, Any] = {
            "type": "compaction",
            "phase": self.phase,
            "dropped": self.dropped,
            "kept": self.kept,
            "total": self.total,
            "trigger": self.trigger,
            "summary_chars": self.summary_chars,
            "used_llm": self.used_llm,
            "elapsed_ms": self.elapsed_ms,
            "ts": int(self.occurred_at * 1000),
        }
        if self.context_buckets:
            payload["context_buckets"] = dict(self.context_buckets)
        if self.context_urgency:
            payload["context_urgency"] = self.context_urgency
        if self.eviction_candidates:
            payload["eviction_candidates"] = list(self.eviction_candidates)
        return payload

    def as_dict(self) -> dict:
        payload = self.as_event()
        payload.pop("type", None)
        return payload
