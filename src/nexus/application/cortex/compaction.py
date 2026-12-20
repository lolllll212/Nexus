"""Bounded in-process tracker for context compaction progress.

The ReAct loop compacts its prompt in the middle of a turn, often while the
client is waiting on an SSE stream. Without shared state the only record is a
log line: a late-joining dashboard or a ``GET /v1/chat/compaction`` caller
cannot tell whether the brain is currently folding context. This tracker keeps
the last few reports and the currently running phase, bounded so a long-lived
process cannot grow it.

It deliberately lives in the application layer: the domain value object
carries the shape, the transport adapters only serialize it.
"""

from __future__ import annotations

import asyncio
from collections import deque

from nexus.domain.value_objects.compaction import CompactionReport


class CompactionTracker:
    """Remembers recent compactions and whether one is running now."""

    def __init__(self, max_reports: int = 50) -> None:
        if max_reports <= 0:
            raise ValueError("max_reports must be positive")
        self._reports: deque[CompactionReport] = deque(maxlen=max_reports)
        self._active: CompactionReport | None = None
        self._lock = asyncio.Lock()

    @property
    def active(self) -> bool:
        return self._active is not None

    async def record(self, report: CompactionReport) -> None:
        """Append a report; a ``start`` phase opens the active window."""
        async with self._lock:
            self._reports.append(report)
            self._active = report if report.phase == "start" else None

    async def recent(self, limit: int = 10) -> list[dict]:
        async with self._lock:
            reports = list(self._reports)[-max(0, limit) :]
        return [report.as_dict() for report in reversed(reports)]

    async def snapshot(self) -> dict:
        """Status endpoint payload: active phase plus newest reports first."""
        async with self._lock:
            current = self._active.as_dict() if self._active else None
            reports = [report.as_dict() for report in reversed(self._reports)]
        return {
            "active": current is not None,
            "current": current,
            "recent": reports[:10],
        }
