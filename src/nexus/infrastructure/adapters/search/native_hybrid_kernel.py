"""Native Rust hybrid dense-vector + k-hop CSR graph kernel (`ctypes`).

Binds ``nexus_cosine_topk`` and ``nexus_hybrid_graph_rank`` from
``nexus_native_core`` (zero-dependency Rust ``cdylib`` built by
``scripts/build_native.py``) and falls back transparently to a byte-for-byte
matching pure-Python implementation when the native library is absent.
"""

from __future__ import annotations

import ctypes
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from nexus.infrastructure.adapters.memory.native_memory_scorer import candidate_library_paths

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CsrGraph:
    """Compressed Sparse Row (CSR) directed weighted graph."""

    node_count: int
    row_offsets: tuple[int, ...]
    col_indices: tuple[int, ...]
    edge_weights: tuple[float, ...]


def build_csr(node_count: int, edges: Sequence[tuple[int, int, float]]) -> CsrGraph:
    """Convert `(src, dst, weight)` edge tuples into a deterministic CSR graph."""
    if node_count < 0:
        raise ValueError("node_count cannot be negative")
    adjacency: list[list[tuple[int, float]]] = [[] for _ in range(node_count)]
    for src, dst, weight in edges:
        if 0 <= src < node_count and 0 <= dst < node_count:
            adjacency[src].append((dst, float(weight)))
    offsets = [0]
    cols: list[int] = []
    weights: list[float] = []
    for bucket in adjacency:
        bucket.sort(key=lambda pair: pair[0])
        for dst, weight in bucket:
            cols.append(dst)
            weights.append(weight)
        offsets.append(len(cols))
    return CsrGraph(
        node_count=node_count,
        row_offsets=tuple(offsets),
        col_indices=tuple(cols),
        edge_weights=tuple(weights),
    )


def _cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for x, y in zip(a, b, strict=False):
        dot += x * y
        norm_a += x * x
        norm_b += y * y
    denom = math.sqrt(norm_a) * math.sqrt(norm_b)
    if denom == 0.0 or not math.isfinite(denom):
        return 0.0
    return max(-1.0, min(1.0, dot / denom))


def _load_hybrid_library(path: Path | None = None) -> ctypes.CDLL | None:
    candidates = [path] if path is not None else candidate_library_paths()
    for candidate in candidates:
        if candidate is None or not candidate.is_file():
            continue
        try:
            lib = ctypes.CDLL(str(candidate))
            cos_fn = lib.nexus_cosine_topk
            cos_fn.argtypes = [
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_double),
            ]
            cos_fn.restype = ctypes.c_size_t

            hyb_fn = lib.nexus_hybrid_graph_rank
            hyb_fn.argtypes = [
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_double),
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.c_size_t,
                ctypes.c_size_t,
                ctypes.c_double,
                ctypes.c_double,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(ctypes.c_double),
            ]
            hyb_fn.restype = ctypes.c_size_t
            return lib
        except (AttributeError, OSError) as exc:
            logger.warning("Failed to load native hybrid kernel %s: %s", candidate, exc)
    return None


def _python_cosine_topk(
    query: Sequence[float],
    vectors: Sequence[Sequence[float]],
    limit: int,
) -> list[tuple[int, float]]:
    if not query or not vectors or limit <= 0:
        return []
    scored = [(_cosine_similarity(query, vec), idx) for idx, vec in enumerate(vectors)]
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [(idx, score) for score, idx in scored[:limit]]


def _python_hybrid_graph_rank(
    query: Sequence[float] | None,
    node_vectors: Sequence[Sequence[float]] | None,
    graph: CsrGraph,
    seed_indices: Sequence[int],
    *,
    max_hops: int = 2,
    decay: float = 0.5,
    vector_weight: float = 0.6,
    limit: int = 10,
) -> list[tuple[int, float]]:
    n = graph.node_count
    if n == 0 or limit <= 0:
        return []
    vw = max(0.0, min(1.0, float(vector_weight))) if math.isfinite(vector_weight) else 0.6
    hop_decay = max(0.0, min(1.0, float(decay))) if math.isfinite(decay) else 0.5

    vec_scores = [0.0] * n
    if query and node_vectors and len(node_vectors) == n:
        for i in range(n):
            vec_scores[i] = max(0.0, _cosine_similarity(query, node_vectors[i]))

    activation = [0.0] * n
    for seed in seed_indices:
        if 0 <= seed < n:
            activation[seed] = 1.0

    edge_count = len(graph.col_indices)
    if seed_indices and edge_count > 0 and max_hops > 0:
        frontier = list(activation)
        for _ in range(max_hops):
            next_frontier = [0.0] * n
            for u in range(n):
                act = frontier[u]
                if act <= 0.0:
                    continue
                start = min(graph.row_offsets[u], edge_count)
                end = min(graph.row_offsets[u + 1], edge_count)
                for e in range(start, end):
                    v = graph.col_indices[e]
                    if v < 0 or v >= n:
                        continue
                    raw_w = graph.edge_weights[e]
                    w = raw_w if math.isfinite(raw_w) and raw_w > 0.0 else 0.0
                    propagated = act * w * hop_decay
                    if propagated > next_frontier[v]:
                        next_frontier[v] = propagated
                    if propagated > activation[v]:
                        activation[v] = propagated
            frontier = next_frontier

    max_act = max(activation, default=0.0)
    scored: list[tuple[float, int]] = []
    for i in range(n):
        g_score = (activation[i] / max_act) if max_act > 0.0 else 0.0
        blended = vw * vec_scores[i] + (1.0 - vw) * g_score
        scored.append((blended, i))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [(idx, score) for score, idx in scored[:limit]]


class NativeHybridKernel:
    """Hybrid dense-vector + k-hop CSR graph ranker backed by Rust with Python fallback."""

    def __init__(self, *, library_path: Path | None = None) -> None:
        self._lib = _load_hybrid_library(library_path)

    @property
    def native_loaded(self) -> bool:
        return self._lib is not None

    def cosine_topk(
        self,
        query: Sequence[float],
        vectors: Sequence[Sequence[float]],
        limit: int = 10,
    ) -> list[tuple[int, float]]:
        if self._lib is None:
            return _python_cosine_topk(query, vectors, limit)
        dim = len(query)
        count = len(vectors)
        if dim == 0 or count == 0 or limit <= 0:
            return []
        flat: list[float] = []
        for vec in vectors:
            if len(vec) != dim:
                raise ValueError(f"vector length mismatch: expected {dim}, got {len(vec)}")
            flat.extend(float(x) for x in vec)
        c_query = (ctypes.c_double * dim)(*(float(x) for x in query))
        c_docs = (ctypes.c_double * len(flat))(*flat)
        out_cap = min(count, int(limit))
        out_indices = (ctypes.c_size_t * out_cap)()
        out_scores = (ctypes.c_double * out_cap)()
        written = int(
            self._lib.nexus_cosine_topk(c_query, dim, c_docs, count, out_cap, out_indices, out_scores)
        )
        return [(int(out_indices[i]), float(out_scores[i])) for i in range(written)]

    def hybrid_graph_rank(
        self,
        query: Sequence[float] | None,
        node_vectors: Sequence[Sequence[float]] | None,
        graph: CsrGraph,
        seed_indices: Sequence[int],
        *,
        max_hops: int = 2,
        decay: float = 0.5,
        vector_weight: float = 0.6,
        limit: int = 10,
    ) -> list[tuple[int, float]]:
        if self._lib is None:
            return _python_hybrid_graph_rank(
                query,
                node_vectors,
                graph,
                seed_indices,
                max_hops=max_hops,
                decay=decay,
                vector_weight=vector_weight,
                limit=limit,
            )
        n = graph.node_count
        if n == 0 or limit <= 0:
            return []
        dim = len(query) if query else 0
        c_query = (ctypes.c_double * dim)(*(float(x) for x in query)) if query and dim else None
        if query and node_vectors and len(node_vectors) == n and dim > 0:
            flat: list[float] = []
            for vec in node_vectors:
                if len(vec) != dim:
                    raise ValueError(f"node vector length mismatch: expected {dim}, got {len(vec)}")
                flat.extend(float(x) for x in vec)
            c_nodes = (ctypes.c_double * len(flat))(*flat)
        else:
            c_nodes = None
        edge_count = len(graph.col_indices)
        c_offsets = (ctypes.c_size_t * (n + 1))(*graph.row_offsets)
        c_cols = (ctypes.c_size_t * edge_count)(*graph.col_indices) if edge_count else None
        c_weights = (ctypes.c_double * edge_count)(*graph.edge_weights) if edge_count else None
        seed_count = len(seed_indices)
        c_seeds = (ctypes.c_size_t * seed_count)(*seed_indices) if seed_count else None
        out_cap = min(n, int(limit))
        out_indices = (ctypes.c_size_t * out_cap)()
        out_scores = (ctypes.c_double * out_cap)()
        written = int(
            self._lib.nexus_hybrid_graph_rank(
                c_query,
                dim,
                c_nodes,
                n,
                c_offsets,
                c_cols,
                c_weights,
                edge_count,
                c_seeds,
                seed_count,
                max(0, int(max_hops)),
                float(decay),
                float(vector_weight),
                out_cap,
                out_indices,
                out_scores,
            )
        )
        return [(int(out_indices[i]), float(out_scores[i])) for i in range(written)]

    def describe(self) -> dict[str, str]:
        return {
            "implementation": "hybrid_vector_csr_graph",
            "language": "rust" if self._lib is not None else "python",
            "fallback": "false" if self._lib is not None else "true",
        }
