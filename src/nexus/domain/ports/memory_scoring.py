"""The memory-scoring port.

Retrieval asks storage for candidates; scoring decides which of them are
actually relevant. Only the second half lives behind this port, because the
first half is already a repository concern.

The contract is the smallest useful one: a query, the candidate memories, and
a ranked answer. A different model, a compiled scorer or a hosted service
can all implement it, and the parity tests hold them to the same answer.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from nexus.domain.value_objects.memory_scoring import (
    MemoryScoringRequest,
    MemoryScoringResponse,
)


class MemoryScoringPort(ABC):
    """Ranks candidate memories against a question."""

    @abstractmethod
    async def score(self, request: MemoryScoringRequest) -> MemoryScoringResponse:
        """Rank the request's candidate memories.

        Implementations must:

        * return at most ``request.limit`` memories,
        * order them by descending score, breaking ties by ``memory_id``,
        * assign each returned memory a 1-based ``rank``,
        * count every match in ``total_matches``, not only the returned ones,
        * never raise for an empty candidate list - an empty result is a
          valid answer.
        """

    @abstractmethod
    def describe(self) -> dict[str, str]:
        """What this implementation is (for the operator view and the logs)."""
