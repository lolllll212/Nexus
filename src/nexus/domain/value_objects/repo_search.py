"""Value objects for repository search.

A search request is *data*, not a query object: it carries the documents to
rank and the question to rank them against. That shape is what makes the
capability native-ready - a compiled implementation can be handed the same
plain values over FFI, gRPC or a queue and has to produce the same answers.

Everything here is frozen and hashable, so a request can be cached, logged
or replayed without surprises.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: The contract version of the search payload. A native core that speaks a
#: different version says so instead of guessing.
SEARCH_CONTRACT_VERSION = 1

#: Longest document a single hit may carry. The snippets are for humans;
#: the full text stays in the repository.
MAX_SNIPPET_CHARS = 400


@dataclass(frozen=True)
class RepoDocument:
    """One candidate unit of text: a file, a chunk, a symbol.

    ``document_id`` is the stable identity of the unit. ``path`` is where it
    lives (for humans), and ``text`` is what it says (for the ranker).
    """

    document_id: str
    text: str
    path: str = ""
    line: int = 0
    language: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.document_id:
            raise ValueError("document_id cannot be empty")
        if not self.text:
            raise ValueError(f"document {self.document_id!r} has no text")

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "path": self.path,
            "line": self.line,
            "language": self.language,
            "text": self.text,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class RepoSearchRequest:
    """A question plus the documents that may answer it."""

    query: str
    documents: tuple[RepoDocument, ...] = ()
    limit: int = 10
    #: Identifiers the query names exactly (e.g. a class name). A hit on one
    #: of these is stronger evidence than a bag of its pieces.
    exact_terms: tuple[str, ...] = ()
    contract_version: int = SEARCH_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query cannot be empty")
        if self.limit <= 0:
            raise ValueError("limit must be positive")
        if self.contract_version != SEARCH_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported search contract version {self.contract_version}; "
                f"this host speaks {SEARCH_CONTRACT_VERSION}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "documents": [document.to_dict() for document in self.documents],
            "limit": self.limit,
            "exact_terms": list(self.exact_terms),
            "contract_version": self.contract_version,
        }


@dataclass(frozen=True)
class RepoSearchHit:
    """One ranked document."""

    document_id: str
    score: float
    path: str = ""
    line: int = 0
    snippet: str = ""
    lexical_score: float = 0.0
    semantic_score: float | None = None

    def __post_init__(self) -> None:
        if self.score < 0.0:
            raise ValueError("score cannot be negative")
        if len(self.snippet) > MAX_SNIPPET_CHARS:
            raise ValueError(f"snippet exceeds {MAX_SNIPPET_CHARS} characters")

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "score": round(self.score, 6),
            "path": self.path,
            "line": self.line,
            "snippet": self.snippet,
            "lexical_score": round(self.lexical_score, 6),
            "semantic_score": (round(self.semantic_score, 6) if self.semantic_score is not None else None),
        }


@dataclass(frozen=True)
class RepoSearchResponse:
    """The ranked answer.

    ``total_matches`` counts every document that matched, not only the ones
    that fit in ``limit`` - a caller needs to know whether it is looking at
    the whole corpus or the top of it.
    """

    query: str
    hits: tuple[RepoSearchHit, ...] = ()
    total_matches: int = 0
    documents_scored: int = 0
    contract_version: int = SEARCH_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != SEARCH_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported search contract version {self.contract_version}; "
                f"this host speaks {SEARCH_CONTRACT_VERSION}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "hits": [hit.to_dict() for hit in self.hits],
            "total_matches": self.total_matches,
            "documents_scored": self.documents_scored,
            "contract_version": self.contract_version,
        }
