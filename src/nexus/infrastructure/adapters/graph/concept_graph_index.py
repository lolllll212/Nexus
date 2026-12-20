"""The reference graph-index adapter: a term co-occurrence graph.

This is the Python implementation of :class:`GraphIndexPort`. It is the
*reference*, not the only one: the parity tests hold it to the same answers
as an independently written implementation, so a native core can replace it
without changing what the agent sees.

The rules are deliberately small enough to be re-implemented elsewhere
without reading this file, because the whole point of the port is that two
implementations can agree:

**Indexing**

* A document's *key terms* are the five most frequent tokens in it (ties are
  broken by the term, ascending). Tokens are the ones the repository search
  adapter produces: identifiers are kept whole *and* split on camelCase, and
  common English words are dropped.
* A **node** is a key term. Its ``document_ids`` are the documents that named
  it, sorted; its ``weight`` is the total number of times the term occurs in
  those documents (an integer count).
* An **edge** joins two key terms of the same document. Its ``weight`` is the
  number of documents that hold both terms. The pair is stored once, with the
  smaller label first.
* A document with no usable tokens is *skipped*, not fatal - it is named in
  ``skipped_documents``.
* Nodes are ordered by label, edges by (source, target).

**Querying**

* The seed is the requested label, matched case-insensitively against the node
  labels; if that misses, the first token of the label is tried.
* The seed itself is a hit at distance 0. Every neighbour reached in one hop
  is at distance 1, and so on, up to ``depth`` hops.
* A hit's weight is the *node's* weight, and its relation is the edge that
  reached it (empty for the seed).
* Hits are ordered by distance ascending, then weight descending, then label
  ascending.

Indexing replaces the previous index: the graph is derived state, so a run
always rebuilds it from the documents it was given.
"""

from __future__ import annotations

from collections import Counter

from nexus.domain.ports.graph_index import GraphIndexPort
from nexus.domain.value_objects.graph_index import (
    GraphDocument,
    GraphEdge,
    GraphIndexReport,
    GraphNode,
    GraphQueryHit,
    GraphQueryRequest,
    GraphQueryResponse,
)
from nexus.infrastructure.adapters.search.tfidf_repo_search import tokenize

#: How many terms of a document become nodes.
KEY_TERMS_PER_DOCUMENT = 5

#: The relation every co-occurrence edge carries.
RELATION = "mentions"


class ConceptGraphIndex(GraphIndexPort):
    """Builds a term co-occurrence graph out of documents."""

    def __init__(self, *, key_terms_per_document: int = KEY_TERMS_PER_DOCUMENT) -> None:
        self._key_terms_per_document = max(1, key_terms_per_document)
        self._nodes: dict[str, GraphNode] = {}
        self._adjacency: dict[str, dict[str, float]] = {}
        self._indexed_documents = 0

    async def index(self, documents: tuple[GraphDocument, ...]) -> GraphIndexReport:
        """Rebuild the graph from the documents and report what it produced."""
        node_documents: dict[str, list[str]] = {}
        node_weights: dict[str, int] = {}
        pair_counts: Counter[tuple[str, str]] = Counter()
        skipped: list[str] = []

        for document in documents:
            counts = Counter(tokenize(document.text))
            if not counts:
                skipped.append(document.document_id)
                continue

            key_terms = self._key_terms_of(counts)
            for term in key_terms:
                node_documents.setdefault(term, []).append(document.document_id)
                node_weights[term] = node_weights.get(term, 0) + counts[term]

            for index, left in enumerate(key_terms):
                for right in key_terms[index + 1 :]:
                    pair_counts[(left, right)] += 1

        nodes = tuple(
            GraphNode(
                label=term,
                kind="concept",
                document_ids=tuple(sorted(node_documents[term])),
                weight=float(node_weights[term]),
            )
            for term in sorted(node_documents)
        )

        edges = tuple(
            GraphEdge(
                source=source,
                target=target,
                relation=RELATION,
                weight=float(count),
            )
            for (source, target), count in sorted(pair_counts.items())
        )

        adjacency: dict[str, dict[str, float]] = {}
        for edge in edges:
            adjacency.setdefault(edge.source, {})[edge.target] = edge.weight
            adjacency.setdefault(edge.target, {})[edge.source] = edge.weight

        self._nodes = {node.label: node for node in nodes}
        self._adjacency = adjacency
        self._indexed_documents = len(node_documents)

        return GraphIndexReport(
            indexed_documents=len(documents) - len(skipped),
            nodes=nodes,
            edges=edges,
            skipped_documents=tuple(skipped),
        )

    async def query(self, request: GraphQueryRequest) -> GraphQueryResponse:
        """Answer a question about the indexed graph."""
        seed = self._seed(request.label)
        if seed is None:
            return GraphQueryResponse(label=request.label, hits=())

        hits: list[GraphQueryHit] = [
            GraphQueryHit(
                label=seed,
                kind=self._nodes[seed].kind,
                weight=self._nodes[seed].weight,
                distance=0,
                relation="",
            )
        ]

        seen = {seed}
        frontier = {seed}
        for distance in range(1, request.depth + 1):
            reached: dict[str, float] = {}
            for label in frontier:
                for neighbour, weight in self._adjacency.get(label, {}).items():
                    if neighbour in seen:
                        continue
                    reached[neighbour] = max(reached.get(neighbour, 0.0), weight)
            if not reached:
                break
            frontier = set()
            for neighbour in reached:
                seen.add(neighbour)
                frontier.add(neighbour)
                node = self._nodes[neighbour]
                hits.append(
                    GraphQueryHit(
                        label=neighbour,
                        kind=node.kind,
                        weight=node.weight,
                        distance=distance,
                        relation=RELATION,
                    )
                )

        hits.sort(key=lambda hit: (hit.distance, -hit.weight, hit.label))
        return GraphQueryResponse(label=request.label, hits=tuple(hits[: request.limit]))

    def describe(self) -> dict[str, str]:
        return {
            "implementation": "term_cooccurrence",
            "language": "python",
            "key_terms_per_document": str(self._key_terms_per_document),
            "relation": RELATION,
        }

    # ------------------------------------------------------------------ #

    def _key_terms_of(self, counts: Counter[str]) -> list[str]:
        """The document's most frequent terms, ties broken by the term."""
        ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        return [term for term, _ in ranked[: self._key_terms_per_document]]

    def _seed(self, label: str) -> str | None:
        """The node a query starts from, if the graph has one."""
        candidate = (label or "").strip().lower()
        if candidate in self._nodes:
            return candidate
        tokens = tokenize(candidate)
        if tokens and tokens[0] in self._nodes:
            return tokens[0]
        return None
