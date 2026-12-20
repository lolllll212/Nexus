"""Repository search, as the application uses it.

The application layer knows *that* it wants to answer a question about a
corpus of documents. It does not know how the ranking is done - not whether
it is TF-IDF, an embedding model, a compiled inverted index or a hosted
service. That knowledge lives behind :class:`RepoSearchPort`, and this
service is the seam between the two.

Everything here is deliberately free of I/O: the caller decides which files
to look at and hands over the text. A native core can then be swapped in
without the use case changing shape.
"""

from __future__ import annotations

from collections.abc import Sequence

from nexus.domain.ports.repo_search import RepoSearchPort
from nexus.domain.value_objects.repo_search import (
    RepoDocument,
    RepoSearchRequest,
    RepoSearchResponse,
)


class RepoSearchService:
    """The use case: answer a question about a corpus of documents."""

    def __init__(self, port: RepoSearchPort) -> None:
        self._port = port

    @property
    def port(self) -> RepoSearchPort:
        """The implementation behind this service (for the operator view)."""
        return self._port

    async def search(
        self,
        query: str,
        documents: Sequence[RepoDocument],
        *,
        limit: int = 10,
        exact_terms: Sequence[str] = (),
    ) -> RepoSearchResponse:
        """Rank the documents against the question.

        An empty corpus is not an error - it is an answer with no hits.
        """
        if not query.strip():
            raise ValueError("a search needs a question")
        request = RepoSearchRequest(
            query=query.strip(),
            documents=tuple(documents),
            limit=max(1, int(limit)),
            exact_terms=tuple(exact_terms),
        )
        return await self._port.search(request)

    async def search_texts(
        self,
        query: str,
        texts: Sequence[tuple[str, str]],
        *,
        limit: int = 10,
    ) -> RepoSearchResponse:
        """Rank plain ``(path, text)`` pairs - the shape most callers have.

        Empty texts are dropped: a blank document is not evidence.
        """
        documents = tuple(
            RepoDocument(
                document_id=path or f"document-{index}",
                text=text,
                path=path,
            )
            for index, (path, text) in enumerate(texts)
            if text and text.strip()
        )
        return await self.search(query, documents, limit=limit)

    def describe(self) -> dict[str, str]:
        """What the current implementation is."""
        return self._port.describe()
