"""The reference repository-search adapter: TF-IDF over plain documents.

This is the Python implementation of :class:`RepoSearchPort`. It is the
*reference*, not the only one: the parity tests hold it to the same answers
as an independently written implementation, so a native core can replace it
without changing what the agent sees.

The scoring is textbook TF-IDF with a cosine normalisation, plus a small
bonus for an exact identifier hit (a definition of ``CheckoutButton`` is
better evidence than a bag of its camelCase pieces). The tokenizer splits on
non-alphanumerics and splits camelCase, so ``CheckoutButton`` can be found
by ``checkout button`` too.

**The rules, precisely** - so a second implementation can be written from
this description alone and still agree answer for answer:

* *Tokens.* A word is ``[A-Za-z][A-Za-z0-9_]*``. Every word is lowercased
  and kept whole; if it splits on camelCase, the parts are added too (and
  skipped when they repeat the whole word). Stop words are dropped.
* *Weights.* ``idf(t) = ln((N + 1) / (df(t) + 1)) + 1`` over the documents
  of the request. A vector holds ``(count / length) * idf(t)`` per term.
  The score is the cosine of the query vector and the document vector.
* *The bonus.* An **identifier** is a word carrying an underscore, a digit
  or an internal capital (``trust_gate``, ``v2``, ``CheckoutButton``). The
  request's ``exact_terms`` plus the identifiers of the query form the
  wanted set; a document that contains one of them as a whole token gets
  ``+0.05`` (capped at ``1.0``).
* *The order.* Descending score, ties broken by ``document_id``. Documents
  that do not match at all are not hits.
"""

from __future__ import annotations

import math
import re
from collections import Counter

from nexus.domain.ports.repo_search import RepoSearchPort
from nexus.domain.value_objects.repo_search import (
    RepoSearchHit,
    RepoSearchRequest,
    RepoSearchResponse,
)

#: Words that carry no signal in a code corpus.
STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "then",
        "there",
        "these",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
    }
)

#: How much an exact identifier hit is worth, on top of the TF-IDF score.
EXACT_MATCH_BONUS = 0.05

_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def tokenize(text: str) -> list[str]:
    """Split text into comparable terms.

    Identifiers are kept whole *and* split, so ``CheckoutButton`` matches
    both the exact word and the words ``checkout`` and ``button``.
    """
    tokens: list[str] = []
    for raw in _WORD.findall(text or ""):
        lowered = raw.lower()
        if lowered in STOP_WORDS:
            continue
        tokens.append(lowered)
        parts = [part.lower() for part in _CAMEL.split(raw) if part]
        if len(parts) > 1:
            for part in parts:
                if part in STOP_WORDS or part == lowered:
                    continue
                tokens.append(part)
    return tokens


def exact_terms(query: str) -> tuple[str, ...]:
    """The identifier-shaped words a query names, lowercased.

    A word counts as an identifier when it carries an underscore, a digit or
    an internal capital - ``trust_gate``, ``v2``, ``CheckoutButton``. Plain
    words are *not* identifiers: a document that merely mentions "checkout"
    and "button" is not evidence that it defines ``CheckoutButton``, so only
    the identifier earns the exact-match bonus.
    """
    terms: set[str] = set()
    for raw in _WORD.findall(query or ""):
        if "_" in raw or any(char.isdigit() for char in raw):
            terms.add(raw.lower())
            continue
        if len(_CAMEL.split(raw)) > 1:
            terms.add(raw.lower())
    return tuple(sorted(terms))


class TfidfRepoSearch(RepoSearchPort):
    """Ranks documents with TF-IDF and a cosine similarity."""

    def __init__(self, *, exact_bonus: float = EXACT_MATCH_BONUS) -> None:
        self._exact_bonus = exact_bonus

    async def search(self, request: RepoSearchRequest) -> RepoSearchResponse:
        documents = request.documents
        if not documents:
            return RepoSearchResponse(
                query=request.query,
                hits=(),
                total_matches=0,
                documents_scored=0,
            )

        query_tokens = tokenize(request.query)
        if not query_tokens:
            return RepoSearchResponse(
                query=request.query,
                hits=(),
                total_matches=0,
                documents_scored=len(documents),
            )

        doc_tokens = [tokenize(document.text) for document in documents]
        n_docs = len(documents)

        document_frequency: Counter[str] = Counter()
        for tokens in doc_tokens:
            document_frequency.update(set(tokens))

        def idf(token: str) -> float:
            return math.log((n_docs + 1) / (document_frequency.get(token, 0) + 1)) + 1.0

        query_counts = Counter(query_tokens)
        query_len = len(query_tokens)
        query_vector = {token: (count / query_len) * idf(token) for token, count in query_counts.items()}
        # The sums run in ascending token order so the result is reproducible
        # byte for byte - floating point addition is not associative, and a
        # native core has to be able to match it exactly.
        query_norm = math.sqrt(sum(query_vector[token] ** 2 for token in sorted(query_vector))) or 1.0

        wanted = set(request.exact_terms) | set(exact_terms(request.query))

        scored: list[tuple[float, str, RepoSearchHit]] = []
        for document, tokens in zip(documents, doc_tokens, strict=True):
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
            scored.append(
                (
                    score,
                    document.document_id,
                    RepoSearchHit(
                        document_id=document.document_id,
                        score=score,
                        path=document.path,
                        line=document.line,
                        snippet=_snippet(document.text, query_tokens),
                        lexical_score=score,
                    ),
                )
            )

        # Deterministic order: best score first, then the document id.
        scored.sort(key=lambda item: (-item[0], item[1]))
        hits = tuple(hit for _, _, hit in scored[: request.limit])
        return RepoSearchResponse(
            query=request.query,
            hits=hits,
            total_matches=len(scored),
            documents_scored=n_docs,
        )

    def describe(self) -> dict[str, str]:
        return {
            "implementation": "tfidf",
            "language": "python",
            "exact_bonus": str(self._exact_bonus),
        }


def _snippet(text: str, query_tokens: list[str], width: int = 240) -> str:
    """A short excerpt around the first matching term."""
    lines = text.splitlines()
    lowered = [line.lower() for line in lines]
    for index, line in enumerate(lowered):
        if any(token in line for token in query_tokens):
            excerpt = lines[index].strip()
            if len(excerpt) > width:
                excerpt = excerpt[: width - 3] + "..."
            return excerpt
    first = next((line.strip() for line in lines if line.strip()), "")
    return first[:width]
