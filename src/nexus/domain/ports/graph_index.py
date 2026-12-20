"""The graph-index port.

Indexing turns documents into a graph: nodes for the things a document is
about, edges for how those things relate. The application layer asks for an
index or asks a question about one, and never learns how it was built.

Like the search port, this one is *data in, data out*: documents go in, a
report comes back; a label goes in, the neighbourhood comes back. A native
core can own the graph store, the traversal and the ranking as long as it
honours the contract.

The graph is derived state. It may be rebuilt from the documents at any time,
so every node says which documents it came from.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from nexus.domain.value_objects.graph_index import (
    GraphDocument,
    GraphIndexReport,
    GraphQueryRequest,
    GraphQueryResponse,
)


class GraphIndexPort(ABC):
    """Builds a graph out of documents and answers questions about it."""

    @abstractmethod
    async def index(self, documents: tuple[GraphDocument, ...]) -> GraphIndexReport:
        """Index the documents and report what was produced.

        Implementations must:

        * index every document it can and name the ones it skipped in
          ``skipped_documents`` rather than failing the whole batch,
        * return nodes and edges in a deterministic order - nodes by label,
          edges by (source, target),
        * say which documents a node came from, sorted, and how important
          the node is in its ``weight``,
        * never raise for an empty batch - an empty report is a valid answer.
        """

    @abstractmethod
    async def query(self, request: GraphQueryRequest) -> GraphQueryResponse:
        """Answer a question about the indexed graph.

        Implementations must:

        * return hits ordered by ascending ``distance`` and then by
          descending ``weight``, breaking ties by ``label``,
        * report the seed itself at distance 0 and say which relation
          reached every other hit,
        * never raise for an unknown label - an empty result is a valid
          answer.
        """

    @abstractmethod
    def describe(self) -> dict[str, str]:
        """What this implementation is (for the operator view and the logs)."""
