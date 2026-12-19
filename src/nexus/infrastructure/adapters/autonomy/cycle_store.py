"""
In-memory CycleStore implementation.
"""

from __future__ import annotations

from nexus.application.interfaces.subconscious_coordinator import CycleRecord
from nexus.domain.ports.cycle_store import CycleStorePort


class InMemoryCycleStore(CycleStorePort):
    """In-memory cycle store for development and testing."""

    def __init__(self) -> None:
        self._records: dict[str, CycleRecord] = {}
        self._by_source: dict[str, list[CycleRecord]] = {}

    async def get_last_completed(self, source: str) -> float | None:
        """Get timestamp of last completed cycle for a source."""
        records = self._by_source.get(source, [])
        if not records:
            return None
        # Return the period_end of the most recent record
        return max(r.period_end for r in records)

    async def exists(self, idempotency_key: str) -> bool:
        """Check if a cycle with this idempotency key already exists."""
        return idempotency_key in self._records

    async def record(self, record: CycleRecord) -> None:
        """Record a completed cycle."""
        self._records[record.idempotency_key] = record
        if record.source not in self._by_source:
            self._by_source[record.source] = []
        self._by_source[record.source].append(record)
