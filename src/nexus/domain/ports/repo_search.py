"""The repository-search port.

The application layer asks a question and gets ranked documents back. It does
not know how the ranking is done - not whether it is TF-IDF, an embedding
model, a compiled inverted index, or a hosted service.

That is the whole point: the contract is *data in, data out*, with a version
number and a deterministic order. Two implementations that satisfy it must
produce the same answer for the same request, which is what the parity tests
check.

The port does no I/O. Deciding which files to search is the caller's job -
that keeps the implementation swappable and testable without a filesystem.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from nexus.domain.value_objects.repo_search import (
    RepoSearchRequest,
    RepoSearchResponse,
)


class RepoSearchPort(ABC):
    """Ranks documents against a question."""

    @abstractmethod
    async def search(self, request: RepoSearchRequest) -> RepoSearchResponse:
        """Rank the request's documents and return the best ones.

        Implementations must:

        * return at most ``request.limit`` hits,
        * order them by descending score, and break ties by
          ``document_id`` so the answer is stable,
        * count every match in ``total_matches``, not only the returned ones,
        * put the matching line in ``snippet`` - the first line of the
          document that contains a query term, stripped and cut to 240
          characters (with ``...`` when it was cut); when no line matches,
          the first non-empty line,
        * never raise for an empty document list - an empty result is a
          valid answer.
        """

    @abstractmethod
    def describe(self) -> dict[str, str]:
        """What this implementation is (for the operator view and the logs)."""
