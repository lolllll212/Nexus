"""Graph indexing, as the application uses it.

The application layer asks two questions: *build me a graph out of these
documents* and *what is near this label?*. It does not know how the graph is
stored, how the terms are picked or how the neighbourhood is walked - that
is the adapter's business, behind :class:`GraphIndexPort`.

The graph is derived state, so the service keeps no state of its own: every
call goes to the port, and a rebuild is a rebuild.
"""

from __future__ import annotations

from collections.abc import Sequence

from nexus.domain.ports.graph_index import GraphIndexPort
from nexus.domain.value_objects.graph_index import (
    GraphDocument,
    GraphIndexReport,
    GraphQueryRequest,
    GraphQueryResponse,
)


class GraphIndexService:
    """The use case: index documents and ask the graph questions."""

    def __init__(self, port: GraphIndexPort) -> None:
        self._port = port

    @property
    def port(self) -> GraphIndexPort:
        """The implementation behind this service (for the operator view)."""
        return self._port

    async def index(self, documents: Sequence[GraphDocument]) -> GraphIndexReport:
        """Index the documents and report what was produced."""
        return await self._port.index(tuple(documents))

    async def index_texts(self, texts: Sequence[tuple[str, str]]) -> GraphIndexReport:
        """Index plain ``(path, text)`` pairs - the shape most callers have."""
        documents = tuple(
            GraphDocument(
                document_id=path or f"document-{index}",
                text=text,
                path=path,
            )
            for index, (path, text) in enumerate(texts)
            if text and text.strip()
        )
        return await self.index(documents)

    async def query(
        self,
        label: str,
        *,
        depth: int = 1,
        limit: int = 20,
    ) -> GraphQueryResponse:
        """Answer a question about the indexed graph.

        An unknown label is not an error - it is an answer with no hits.
        """
        if not label.strip():
            raise ValueError("a graph query needs a label")
        request = GraphQueryRequest(
            label=label.strip(),
            depth=max(0, int(depth)),
            limit=max(1, int(limit)),
        )
        return await self._port.query(request)

    def describe(self) -> dict[str, str]:
        """What the current implementation is."""
        return self._port.describe()
