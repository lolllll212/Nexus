"""Native Rust TF-IDF memory scorer backed by ``nexus_native_core`` (ctypes).

Loads the optional zero-dependency Rust ``cdylib`` built by
``scripts/build_native.py`` and falls back transparently to
:class:`TfidfMemoryScorer` when the library is not built on the current host.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

from nexus.domain.ports.memory_scoring import MemoryScoringPort
from nexus.domain.value_objects.memory_scoring import (
    MemoryScoringRequest,
    MemoryScoringResponse,
    ScoredMemory,
)
from nexus.infrastructure.adapters.memory.tfidf_memory_scorer import TfidfMemoryScorer

logger = logging.getLogger(__name__)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[5]


def candidate_library_paths() -> list[Path]:
    """Return candidate paths for the compiled Rust ``nexus_native_core`` library."""
    paths: list[Path] = []
    override = os.getenv("NEXUS_NATIVE_CORE_LIB", "").strip()
    if override:
        paths.append(Path(override))
    if os.name == "nt":
        name = "nexus_native_core.dll"
    elif sys.platform == "darwin":
        name = "libnexus_native_core.dylib"
    else:
        name = "libnexus_native_core.so"
    base = _repo_root() / "scripts" / "native"
    paths.append(base / "bin" / name)
    paths.append(base / "nexus_native_core" / "target" / "release" / name)
    return paths


def _load_library(path: Path | None = None) -> ctypes.CDLL | None:
    candidates = [path] if path is not None else candidate_library_paths()
    for candidate in candidates:
        if candidate is None or not candidate.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(candidate))
            fn = lib.nexus_score_tfidf
            fn.argtypes = [
                ctypes.c_char_p,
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
        except OSError as exc:
            logger.warning("Failed to load native TF-IDF library %s: %s", candidate, exc)
    return None


class NativeTfidfMemoryScorer(MemoryScoringPort):
    """MemoryScoringPort powered by Rust ``nexus_native_core`` with Python fallback."""

    def __init__(
        self,
        *,
        exact_bonus: float = 0.05,
        library_path: Path | None = None,
    ) -> None:
        self._exact_bonus = exact_bonus
        self._lib = _load_library(library_path)
        self._fallback = TfidfMemoryScorer(exact_bonus=exact_bonus)

    @property
    def native_loaded(self) -> bool:
        return self._lib is not None

    async def score(self, request: MemoryScoringRequest) -> MemoryScoringResponse:
        if self._lib is None:
            return await self._fallback.score(request)
        candidates = request.candidates
        if not candidates:
            return MemoryScoringResponse(
                query=request.query,
                scored=(),
                total_matches=0,
                candidates_scored=0,
            )
        count = len(candidates)
        limit = max(0, int(request.limit))
        query_b = request.query.encode("utf-8", errors="replace")
        id_bufs = [c.memory_id.encode("utf-8", errors="replace") for c in candidates]
        text_bufs = [c.text.encode("utf-8", errors="replace") for c in candidates]
        c_ids = (ctypes.c_char_p * count)(*id_bufs)
        c_texts = (ctypes.c_char_p * count)(*text_bufs)
        out_cap = max(1, min(count, limit))
        out_indices = (ctypes.c_size_t * out_cap)()
        out_scores = (ctypes.c_double * out_cap)()

        total_matches = int(
            self._lib.nexus_score_tfidf(
                query_b,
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
        ranked = tuple(
            ScoredMemory(
                memory_id=candidates[out_indices[i]].memory_id,
                score=float(out_scores[i]),
                lexical_score=float(out_scores[i]),
                rank=i + 1,
            )
            for i in range(n_write)
        )
        return MemoryScoringResponse(
            query=request.query,
            scored=ranked,
            total_matches=total_matches,
            candidates_scored=count,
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
