"""Memory scoring, as the application uses it.

Retrieval asks storage for candidate memories; scoring decides which of them
are actually relevant. Only the second half lives behind
:class:`MemoryScoringPort`, because the first half is already a repository
concern.

This service is the seam between the use case and whatever does the ranking
- a TF-IDF scorer today, a cross-encoder or a native core tomorrow. The
application never learns which.
"""

from __future__ import annotations

from collections.abc import Sequence

from nexus.domain.ports.memory_scoring import MemoryScoringPort
from nexus.domain.value_objects.memory_scoring import (
    MemoryCandidate,
    MemoryScoringRequest,
    MemoryScoringResponse,
)


class MemoryScoringService:
    """The use case: rank candidate memories against a question."""

    def __init__(self, port: MemoryScoringPort) -> None:
        self._port = port

    @property
    def port(self) -> MemoryScoringPort:
        """The implementation behind this service (for the operator view)."""
        return self._port

    async def score(
        self,
        query: str,
        candidates: Sequence[MemoryCandidate],
        *,
        limit: int = 10,
        alpha: float = 0.0,
    ) -> MemoryScoringResponse:
        """Rank the candidates against the question.

        An empty candidate list is not an error - it is an answer with no
        hits.
        """
        if not query.strip():
            raise ValueError("scoring needs a question")
        request = MemoryScoringRequest(
            query=query.strip(),
            candidates=tuple(candidates),
            limit=max(1, int(limit)),
            alpha=min(1.0, max(0.0, float(alpha))),
        )
        return await self._port.score(request)

    async def score_texts(
        self,
        query: str,
        texts: Sequence[tuple[str, str]],
        *,
        limit: int = 10,
        alpha: float = 0.0,
    ) -> MemoryScoringResponse:
        """Rank plain ``(memory_id, text)`` pairs - the shape most callers have."""
        candidates = tuple(
            MemoryCandidate(
                memory_id=memory_id or f"memory-{index}",
                text=text,
            )
            for index, (memory_id, text) in enumerate(texts)
            if text and text.strip()
        )
        return await self.score(query, candidates, limit=limit, alpha=alpha)

    def describe(self) -> dict[str, str]:
        """What the current implementation is."""
        return self._port.describe()
