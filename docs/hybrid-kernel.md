# Hybrid Vector + Graph Query Kernel

`scripts/native/nexus_native_core` exports two zero-dependency C ABI functions
for dense-vector and multi-hop graph ranking alongside the existing TF-IDF
scorers:

- `nexus_cosine_topk` — exact row-major cosine similarity top-k with
  deterministic tie-breaking (`(-score, index)`).
- `nexus_hybrid_graph_rank` — combines dense cosine similarity with k-hop CSR
  graph wave propagation (`act * max(weight, 0) * decay`, normalized to `[0, 1]`,
  blended via `vector_weight * vec_score + (1 - vector_weight) * graph_score`).

## Python Adapter & Fallback

`src/nexus/infrastructure/adapters/search/native_hybrid_kernel.py` exposes
`build_csr()`, `CsrGraph`, and `NativeHybridKernel`. It discovers the compiled
Rust shared library through `candidate_library_paths()` and falls back
transparently to a matching pure-Python implementation when the native binary is
absent on the host.
