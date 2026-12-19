"""Native Rust TF-IDF repository search backed by ``nexus_native_core`` (ctypes).

Loads ``nexus_score_repo_tfidf`` from the shared zero-dependency Rust library
built by ``scripts/build_native.py`` and falls back transparently to
:class:`TfidfRepoSearch` when the library is not present on the current host.
"""

from __future__ import annotations

import ctypes
import logging
from pathlib import Path

from nexus.domain.ports.repo_search import RepoSearchPort
from nexus.domain.value_objects.repo_search import (
    RepoSearchHit,
    RepoSearchRequest,
    RepoSearchResponse,
)
from nexus.infrastructure.adapters.memory.native_memory_scorer import candidate_library_paths
from nexus.infrastructure.adapters.search.tfidf_repo_search import (
    EXACT_MATCH_BONUS,
    TfidfRepoSearch,
    _snippet,
    tokenize,
)

logger = logging.getLogger(__name__)


def _load_repo_library(path: Path | None = None) -> ctypes.CDLL | None:
    candidates = [path] if path is not None else candidate_library_paths()
    for candidate in candidates:
        if candidate is None or not candidate.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(candidate))
            fn = lib.nexus_score_repo_tfidf
            fn.argtypes = [
                ctypes.c_char_p,
                ctypes.POINTER(ctypes.c_char_p),
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_char_p),
                ctypes.POINTER(ctypes.c_char_p),
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_double),
            ]
            fn.restype = ctypes.c_size_t
            return lib
        except (AttributeError, OSError) as exc:
            logger.warning("Failed to load native repo-search library %s: %s", candidate, exc)
    return None


class NativeTfidfRepoSearch(RepoSearchPort):
    """RepoSearchPort powered by Rust ``nexus_native_core`` with Python fallback."""

    def __init__(
        self,
        *,
        exact_bonus: float = EXACT_MATCH_BONUS,
        library_path: Path | None = None,
    ) -> None:
        self._exact_bonus = exact_bonus
        self._lib = _load_repo_library(library_path)
        self._fallback = TfidfRepoSearch(exact_bonus=exact_bonus)

    @property
    def native_loaded(self) -> bool:
        return self._lib is not None

    async def search(self, request: RepoSearchRequest) -> RepoSearchResponse:
        if self._lib is None:
            return await self._fallback.search(request)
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
        count = len(documents)
        limit = max(0, int(request.limit))
        query_b = request.query.encode("utf-8", errors="replace")
        extra_bufs = [t.encode("utf-8", errors="replace") for t in request.exact_terms]
        extra_count = len(extra_bufs)
        c_extra = (ctypes.c_char_p * extra_count)(*extra_bufs) if extra_count else None
        id_bufs = [d.document_id.encode("utf-8", errors="replace") for d in documents]
        text_bufs = [d.text.encode("utf-8", errors="replace") for d in documents]
        c_ids = (ctypes.c_char_p * count)(*id_bufs)
        c_texts = (ctypes.c_char_p * count)(*text_bufs)
        out_cap = max(1, min(count, limit))
        out_indices = (ctypes.c_size_t * out_cap)()
        out_scores = (ctypes.c_double * out_cap)()

        total_matches = int(
            self._lib.nexus_score_repo_tfidf(
                query_b,
                c_extra,
                extra_count,
                c_ids,
                c_texts,
                count,
                float(self._exact_bonus),
                limit,
                out_indices,
                out_scores,
            )
        )
        n_write = min(total_matches, limit)
        hits = tuple(
            RepoSearchHit(
                document_id=documents[out_indices[i]].document_id,
                score=float(out_scores[i]),
                path=documents[out_indices[i]].path,
                line=documents[out_indices[i]].line,
                snippet=_snippet(documents[out_indices[i]].text, query_tokens),
                lexical_score=float(out_scores[i]),
            )
            for i in range(n_write)
        )
        return RepoSearchResponse(
            query=request.query,
            hits=hits,
            total_matches=total_matches,
            documents_scored=count,
        )

    def describe(self) -> dict[str, str]:
        if self._lib is None:
            desc = self._fallback.describe()
            desc["fallback_from"] = "native"
            return desc
        return {
            "implementation": "tfidf",
            "language": "rust",
            "exact_bonus": str(self._exact_bonus),
        }
