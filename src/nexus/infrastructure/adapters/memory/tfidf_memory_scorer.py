"""The reference memory-scoring adapter: TF-IDF over candidate memories.

Same shape as the repository-search reference: a plain, deterministic
implementation of :class:`MemoryScoringPort` that the parity tests hold
against an independently written one.

The scorer is deliberately storage-free. It receives candidates, ranks them,
and says nothing about where they came from - that is the repository's job.
"""

from __future__ import annotations

import math
from collections import Counter

from nexus.domain.ports.memory_scoring import MemoryScoringPort
from nexus.domain.value_objects.memory_scoring import (
    MemoryScoringRequest,
    MemoryScoringResponse,
    ScoredMemory,
)
from nexus.infrastructure.adapters.search.tfidf_repo_search import exact_terms, tokenize


class TfidfMemoryScorer(MemoryScoringPort):
    """Ranks memories with TF-IDF and a cosine similarity."""

    def __init__(self, *, exact_bonus: float = 0.05) -> None:
        self._exact_bonus = exact_bonus

    async def score(self, request: MemoryScoringRequest) -> MemoryScoringResponse:
        candidates = request.candidates
        if not candidates:
            return MemoryScoringResponse(
                query=request.query,
                scored=(),
                total_matches=0,
                candidates_scored=0,
            )

        query_tokens = tokenize(request.query)
        if not query_tokens:
            return MemoryScoringResponse(
                query=request.query,
                scored=(),
                total_matches=0,
                candidates_scored=len(candidates),
            )

        candidate_tokens = [tokenize(candidate.text) for candidate in candidates]
        n_docs = len(candidates)

        document_frequency: Counter[str] = Counter()
        for tokens in candidate_tokens:
            document_frequency.update(set(tokens))

        def idf(token: str) -> float:
            return math.log((n_docs + 1) / (document_frequency.get(token, 0) + 1)) + 1.0

        query_counts = Counter(query_tokens)
        query_len = len(query_tokens)
        query_vector = {token: (count / query_len) * idf(token) for token, count in query_counts.items()}
        # Ascending token order, so the floating point sum is reproducible.
        query_norm = math.sqrt(sum(query_vector[token] ** 2 for token in sorted(query_vector))) or 1.0

        # The exact-match bonus follows the same rule as the search
        # reference: only an identifier the query names exactly earns it.
        wanted = set(exact_terms(request.query))

        scored: list[tuple[float, str, float]] = []
        for candidate, tokens in zip(candidates, candidate_tokens, strict=True):
            if not tokens:
                continue
            counts = Counter(tokens)
            doc_len = len(tokens)
            doc_vector = {token: (count / doc_len) * idf(token) for token, count in counts.items()}
            doc_norm = math.sqrt(sum(doc_vector[token] ** 2 for token in sorted(doc_vector))) or 1.0
            dot = sum(
                query_vector[token] * doc_vector[token]
                for token in sorted(query_vector.keys() & doc_vector.keys())
            )
            score = dot / (query_norm * doc_norm) if query_norm > 0 and doc_norm > 0 else 0.0
            if score <= 0.0:
                continue
            if wanted and wanted.intersection(counts):
                score = min(1.0, score + self._exact_bonus)
            scored.append((score, candidate.memory_id, score))

        scored.sort(key=lambda item: (-item[0], item[1]))
        ranked = tuple(
            ScoredMemory(
                memory_id=memory_id,
                score=score,
                lexical_score=lexical,
                rank=index,
            )
            for index, (score, memory_id, lexical) in enumerate(scored[: request.limit], start=1)
        )
        return MemoryScoringResponse(
            query=request.query,
            scored=ranked,
            total_matches=len(scored),
            candidates_scored=n_docs,
        )

    def describe(self) -> dict[str, str]:
        return {
            "implementation": "tfidf",
            "language": "python",
            "exact_bonus": str(self._exact_bonus),
        }
