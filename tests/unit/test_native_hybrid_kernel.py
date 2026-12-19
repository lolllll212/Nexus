"""Unit tests for the Rust/Python hybrid vector + k-hop CSR graph kernel."""

from __future__ import annotations

import pytest

from nexus.infrastructure.adapters.search.native_hybrid_kernel import (
    NativeHybridKernel,
    build_csr,
)


def test_build_csr_sorts_edges_and_skips_out_of_bounds() -> None:
    graph = build_csr(3, [(0, 2, 0.8), (0, 1, 0.5), (5, 0, 1.0), (1, -1, 1.0)])
    assert graph.node_count == 3
    assert graph.row_offsets == (0, 2, 2, 2)
    assert graph.col_indices == (1, 2)
    assert graph.edge_weights == (0.5, 0.8)

    with pytest.raises(ValueError, match="negative"):
        build_csr(-1, [])


def test_cosine_topk_ordering_zero_vectors_and_empty_inputs() -> None:
    kernel = NativeHybridKernel(library_path=None)
    assert kernel.cosine_topk([], [], 5) == []
    assert kernel.cosine_topk([1.0, 0.0], [], 5) == []
    assert kernel.cosine_topk([1.0, 0.0], [[1.0, 0.0]], 0) == []

    results = kernel.cosine_topk(
        [1.0, 0.0],
        [
            [0.0, 1.0],  # orthogonal: 0.0
            [0.0, 0.0],  # zero vector: 0.0
            [2.0, 0.0],  # collinear: 1.0
            [1.0, 1.0],  # ~0.7071
        ],
        limit=3,
    )
    assert [idx for idx, _ in results] == [2, 3, 0]
    assert results[0][1] == pytest.approx(1.0)
    assert results[1][1] == pytest.approx(0.70710678, rel=1e-5)
    assert results[2][1] == pytest.approx(0.0)


def test_hybrid_graph_rank_hops_cycles_and_blending() -> None:
    # 0 -> 1 -> 2, plus cycle 2 -> 0; node 3 is isolated.
    graph = build_csr(4, [(0, 1, 1.0), (1, 2, 1.0), (2, 0, 1.0)])
    vecs = [
        [1.0, 0.0],  # seed 0: vec=1.0, graph=1.0
        [0.0, 1.0],  # 1-hop:  vec=0.0, graph=0.5
        [0.0, 1.0],  # 2-hop:  vec=0.0, graph=0.25
        [0.0, 1.0],  # isol.:  vec=0.0, graph=0.0
    ]
    kernel = NativeHybridKernel(library_path=None)

    hybrid = kernel.hybrid_graph_rank(
        [1.0, 0.0],
        vecs,
        graph,
        seed_indices=[0],
        max_hops=2,
        decay=0.5,
        vector_weight=0.5,
        limit=4,
    )
    assert [idx for idx, _ in hybrid] == [0, 1, 2, 3]
    assert hybrid[0][1] == pytest.approx(1.0)
    assert hybrid[1][1] == pytest.approx(0.25)
    assert hybrid[2][1] == pytest.approx(0.125)
    assert hybrid[3][1] == pytest.approx(0.0)

    # Pure vector mode ignores graph hops (nodes 1, 2, 3 tie at 0.0, ordered by index).
    vec_only = kernel.hybrid_graph_rank(
        [1.0, 0.0],
        vecs,
        graph,
        seed_indices=[0],
        max_hops=2,
        vector_weight=1.0,
        limit=4,
    )
    assert [idx for idx, _ in vec_only] == [0, 1, 2, 3]
    assert vec_only[1][1] == pytest.approx(0.0)

    # Pure graph mode works with no query vector at all.
    graph_only = kernel.hybrid_graph_rank(
        None,
        None,
        graph,
        seed_indices=[0],
        max_hops=1,
        decay=0.5,
        vector_weight=0.0,
        limit=4,
    )
    assert graph_only[0] == (0, pytest.approx(1.0))
    assert graph_only[1] == (1, pytest.approx(0.5))
    assert graph_only[2][1] == pytest.approx(0.0)

    desc = kernel.describe()
    assert desc["implementation"] == "hybrid_vector_csr_graph"
    assert desc["language"] in {"python", "rust"}
