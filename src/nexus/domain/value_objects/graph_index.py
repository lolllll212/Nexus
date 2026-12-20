"""Value objects for graph indexing.

Indexing a document into a graph means two things: name the things it is
about (nodes) and say how they relate (edges). Both are plain values here so
the same payload can be indexed by the Python adapter or by a native core,
and so the result of an indexing run can be compared across implementations.

The rule the whole module encodes: an index is a *derived* structure. It may
be rebuilt from the documents at any time, so every node and edge carries the
document it came from.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: The contract version of the graph-index payload.
GRAPH_CONTRACT_VERSION = 1

#: Longest node label the index accepts.
MAX_LABEL_CHARS = 200


@dataclass(frozen=True)
class GraphDocument:
    """A document to index: an id, some text, and optional metadata."""

    document_id: str
    text: str
    path: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.document_id:
            raise ValueError("document_id cannot be empty")
        if not self.text.strip():
            raise ValueError(f"document {self.document_id!r} has no text")

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "path": self.path,
            "text": self.text,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class GraphNode:
    """One named thing in the graph."""

    label: str
    kind: str = "concept"
    document_ids: tuple[str, ...] = ()
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("label cannot be empty")
        if len(self.label) > MAX_LABEL_CHARS:
            raise ValueError(f"label exceeds {MAX_LABEL_CHARS} characters")
        if self.weight < 0.0:
            raise ValueError("weight cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind,
            "document_ids": list(self.document_ids),
            "weight": round(self.weight, 6),
        }


@dataclass(frozen=True)
class GraphEdge:
    """A relation between two nodes."""

    source: str
    target: str
    relation: str = "mentions"
    weight: float = 1.0

    def __post_init__(self) -> None:
        if not self.source.strip() or not self.target.strip():
            raise ValueError("an edge needs a source and a target")
        if self.weight < 0.0:
            raise ValueError("weight cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "relation": self.relation,
            "weight": round(self.weight, 6),
        }


@dataclass(frozen=True)
class GraphIndexReport:
    """What one indexing run produced."""

    indexed_documents: int = 0
    nodes: tuple[GraphNode, ...] = ()
    edges: tuple[GraphEdge, ...] = ()
    skipped_documents: tuple[str, ...] = ()
    contract_version: int = GRAPH_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != GRAPH_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported graph contract version {self.contract_version}; "
                f"this host speaks {GRAPH_CONTRACT_VERSION}"
            )

    @property
    def node_labels(self) -> tuple[str, ...]:
        return tuple(node.label for node in self.nodes)

    @property
    def edge_pairs(self) -> tuple[tuple[str, str, str], ...]:
        return tuple((edge.source, edge.target, edge.relation) for edge in self.edges)

    def to_dict(self) -> dict[str, Any]:
        return {
            "indexed_documents": self.indexed_documents,
            "nodes": [node.to_dict() for node in self.nodes],
            "edges": [edge.to_dict() for edge in self.edges],
            "skipped_documents": list(self.skipped_documents),
            "contract_version": self.contract_version,
        }


@dataclass(frozen=True)
class GraphQueryRequest:
    """A question about the graph."""

    label: str
    depth: int = 1
    limit: int = 20
    contract_version: int = GRAPH_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise ValueError("label cannot be empty")
        if self.depth < 0:
            raise ValueError("depth cannot be negative")
        if self.limit <= 0:
            raise ValueError("limit must be positive")
        if self.contract_version != GRAPH_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported graph contract version {self.contract_version}; "
                f"this host speaks {GRAPH_CONTRACT_VERSION}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "depth": self.depth,
            "limit": self.limit,
            "contract_version": self.contract_version,
        }


@dataclass(frozen=True)
class GraphQueryHit:
    """One node found by a graph query, with how it was reached."""

    label: str
    kind: str = "concept"
    weight: float = 1.0
    distance: int = 1
    relation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "kind": self.kind,
            "weight": round(self.weight, 6),
            "distance": self.distance,
            "relation": self.relation,
        }


@dataclass(frozen=True)
class GraphQueryResponse:
    """The answer to a graph query."""

    label: str
    hits: tuple[GraphQueryHit, ...] = ()
    contract_version: int = GRAPH_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != GRAPH_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported graph contract version {self.contract_version}; "
                f"this host speaks {GRAPH_CONTRACT_VERSION}"
            )

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(hit.label for hit in self.hits)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "hits": [hit.to_dict() for hit in self.hits],
            "contract_version": self.contract_version,
        }
