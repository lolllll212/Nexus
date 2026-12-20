"""Value objects for memory scoring.

Memory recall asks two different questions: *which* memories could be
relevant, and *how relevant* is each one. The first is storage's job (the
memory repository retrieves candidates); the second is scoring's job, and it
is the part that is worth swapping out.

The scoring contract is deliberately small: a query, a list of candidates,
and a ranked answer. A native core can implement it; a different model can
implement it; and both can be compared against each other byte for byte.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: The contract version of the memory-scoring payload.
MEMORY_SCORING_CONTRACT_VERSION = 1

#: Longest candidate text the scorer will look at.
MAX_CANDIDATE_CHARS = 20_000


@dataclass(frozen=True)
class MemoryCandidate:
    """One memory that might answer the query."""

    memory_id: str
    text: str
    kind: str = "episodic"
    created_at: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.memory_id:
            raise ValueError("memory_id cannot be empty")
        if not self.text.strip():
            raise ValueError(f"memory {self.memory_id!r} has no text")
        if len(self.text) > MAX_CANDIDATE_CHARS:
            raise ValueError(f"memory {self.memory_id!r} exceeds {MAX_CANDIDATE_CHARS} characters")

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "text": self.text,
            "kind": self.kind,
            "created_at": self.created_at,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True)
class ScoredMemory:
    """One memory with the score it earned."""

    memory_id: str
    score: float
    lexical_score: float = 0.0
    semantic_score: float | None = None
    rank: int = 0

    def __post_init__(self) -> None:
        if self.score < 0.0:
            raise ValueError("score cannot be negative")
        if self.rank < 0:
            raise ValueError("rank cannot be negative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "score": round(self.score, 6),
            "lexical_score": round(self.lexical_score, 6),
            "semantic_score": (round(self.semantic_score, 6) if self.semantic_score is not None else None),
            "rank": self.rank,
        }


@dataclass(frozen=True)
class MemoryScoringRequest:
    """A query plus the memories that may answer it."""

    query: str
    candidates: tuple[MemoryCandidate, ...] = ()
    limit: int = 10
    #: Weight of the semantic score when one is available (0 = lexical only).
    alpha: float = 0.0
    contract_version: int = MEMORY_SCORING_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query cannot be empty")
        if self.limit <= 0:
            raise ValueError("limit must be positive")
        if not 0.0 <= self.alpha <= 1.0:
            raise ValueError("alpha must be between 0 and 1")
        if self.contract_version != MEMORY_SCORING_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported scoring contract version {self.contract_version}; "
                f"this host speaks {MEMORY_SCORING_CONTRACT_VERSION}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "candidates": [candidate.to_dict() for candidate in self.candidates],
            "limit": self.limit,
            "alpha": self.alpha,
            "contract_version": self.contract_version,
        }


@dataclass(frozen=True)
class MemoryScoringResponse:
    """The ranked answer."""

    query: str
    scored: tuple[ScoredMemory, ...] = ()
    total_matches: int = 0
    candidates_scored: int = 0
    contract_version: int = MEMORY_SCORING_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != MEMORY_SCORING_CONTRACT_VERSION:
            raise ValueError(
                f"unsupported scoring contract version {self.contract_version}; "
                f"this host speaks {MEMORY_SCORING_CONTRACT_VERSION}"
            )

    @property
    def memory_ids(self) -> tuple[str, ...]:
        return tuple(item.memory_id for item in self.scored)

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "scored": [item.to_dict() for item in self.scored],
            "total_matches": self.total_matches,
            "candidates_scored": self.candidates_scored,
            "contract_version": self.contract_version,
        }
