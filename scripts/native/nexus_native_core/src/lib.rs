//! nexus-native-core: zero-dependency Rust TF-IDF scorer (C ABI cdylib).
//!
//! Matches `nexus.infrastructure.adapters.search.tfidf_repo_search` and
//! `nexus.infrastructure.adapters.memory.tfidf_memory_scorer` rule for rule:
//! - Word pattern: `[A-Za-z][A-Za-z0-9_]*`
//! - CamelCase split: `(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])`
//! - Stop words identical to `STOP_WORDS`
//! - `idf(t) = ln((N + 1) / (df(t) + 1)) + 1`
//! - Ascending token summation via `BTreeMap` for reproducible cosine scores
//! - Exact identifier bonus capped at `1.0`
//! - Sorted descending by score, ties broken ascending by `doc_id`

use std::collections::{BTreeMap, HashMap, HashSet};
use std::ffi::CStr;
use std::os::raw::c_char;

fn is_stop_word(word: &str) -> bool {
    matches!(
        word,
        "a" | "an"
            | "and"
            | "are"
            | "as"
            | "at"
            | "be"
            | "but"
            | "by"
            | "for"
            | "from"
            | "how"
            | "in"
            | "is"
            | "it"
            | "of"
            | "on"
            | "or"
            | "that"
            | "the"
            | "then"
            | "there"
            | "these"
            | "this"
            | "to"
            | "was"
            | "what"
            | "when"
            | "where"
            | "which"
            | "who"
            | "why"
            | "will"
            | "with"
    )
}

fn find_words(text: &str) -> Vec<&str> {
    let bytes = text.as_bytes();
    let mut words = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i].is_ascii_alphabetic() {
            let start = i;
            i += 1;
            while i < bytes.len() && (bytes[i].is_ascii_alphanumeric() || bytes[i] == b'_') {
                i += 1;
            }
            words.push(&text[start..i]);
        } else {
            i += 1;
        }
    }
    words
}

fn split_camel(raw: &str) -> Vec<&str> {
    let bytes = raw.as_bytes();
    if bytes.len() <= 1 {
        return vec![raw];
    }
    let mut parts = Vec::new();
    let mut start = 0;
    for i in 1..bytes.len() {
        let prev = bytes[i - 1];
        let curr = bytes[i];
        let next_is_lower = i + 1 < bytes.len() && bytes[i + 1].is_ascii_lowercase();
        let boundary = ((prev.is_ascii_lowercase() || prev.is_ascii_digit()) && curr.is_ascii_uppercase())
            || (prev.is_ascii_uppercase() && curr.is_ascii_uppercase() && next_is_lower);
        if boundary {
            if i > start {
                parts.push(&raw[start..i]);
            }
            start = i;
        }
    }
    if start < bytes.len() {
        parts.push(&raw[start..]);
    }
    parts
}

fn tokenize(text: &str) -> Vec<String> {
    let mut tokens = Vec::new();
    for raw in find_words(text) {
        let lowered = raw.to_ascii_lowercase();
        if is_stop_word(&lowered) {
            continue;
        }
        let parts = split_camel(raw);
        tokens.push(lowered.clone());
        if parts.len() > 1 {
            for part in parts {
                let p = part.to_ascii_lowercase();
                if is_stop_word(&p) || p == lowered {
                    continue;
                }
                tokens.push(p);
            }
        }
    }
    tokens
}

fn exact_terms(query: &str) -> HashSet<String> {
    let mut terms = HashSet::new();
    for raw in find_words(query) {
        if raw.contains('_') || raw.bytes().any(|b| b.is_ascii_digit()) {
            terms.insert(raw.to_ascii_lowercase());
            continue;
        }
        if split_camel(raw).len() > 1 {
            terms.insert(raw.to_ascii_lowercase());
        }
    }
    terms
}

fn cstr_to_lossy(ptr: *const c_char) -> String {
    if ptr.is_null() {
        return String::new();
    }
    unsafe { CStr::from_ptr(ptr).to_string_lossy().into_owned() }
}

fn score_tfidf_impl(
    query: *const c_char,
    extra_exact: *const *const c_char,
    extra_exact_count: usize,
    doc_ids: *const *const c_char,
    doc_texts: *const *const c_char,
    doc_count: usize,
    exact_bonus: f64,
    limit: usize,
    out_indices: *mut usize,
    out_scores: *mut f64,
) -> usize {
    if doc_count == 0 || doc_ids.is_null() || doc_texts.is_null() {
        return 0;
    }
    let query_str = cstr_to_lossy(query);
    let query_tokens = tokenize(&query_str);
    if query_tokens.is_empty() {
        return 0;
    }

    let mut ids = Vec::with_capacity(doc_count);
    let mut doc_tokens = Vec::with_capacity(doc_count);
    let mut doc_freq: HashMap<String, usize> = HashMap::new();

    for i in 0..doc_count {
        let id = unsafe { cstr_to_lossy(*doc_ids.add(i)) };
        let text = unsafe { cstr_to_lossy(*doc_texts.add(i)) };
        let tokens = tokenize(&text);
        let unique: HashSet<&String> = tokens.iter().collect();
        for tok in unique {
            *doc_freq.entry(tok.clone()).or_insert(0) += 1;
        }
        ids.push(id);
        doc_tokens.push(tokens);
    }

    let n_docs = doc_count as f64;
    let idf = |tok: &str| -> f64 {
        let df = *doc_freq.get(tok).unwrap_or(&0) as f64;
        ((n_docs + 1.0) / (df + 1.0)).ln() + 1.0
    };

    let mut query_counts: BTreeMap<String, usize> = BTreeMap::new();
    for tok in &query_tokens {
        *query_counts.entry(tok.clone()).or_insert(0) += 1;
    }
    let qlen = query_tokens.len() as f64;
    let mut query_vec: BTreeMap<String, f64> = BTreeMap::new();
    let mut q_sum_sq = 0.0;
    for (tok, count) in &query_counts {
        let w = (*count as f64 / qlen) * idf(tok);
        q_sum_sq += w * w;
        query_vec.insert(tok.clone(), w);
    }
    let q_norm_raw = q_sum_sq.sqrt();
    let query_norm = if q_norm_raw == 0.0 { 1.0 } else { q_norm_raw };

    let mut wanted = exact_terms(&query_str);
    if !extra_exact.is_null() {
        for i in 0..extra_exact_count {
            let term = unsafe { cstr_to_lossy(*extra_exact.add(i)) };
            if !term.is_empty() {
                wanted.insert(term);
            }
        }
    }
    let mut scored: Vec<(f64, usize)> = Vec::new();

    for (idx, tokens) in doc_tokens.iter().enumerate() {
        if tokens.is_empty() {
            continue;
        }
        let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
        for tok in tokens {
            *counts.entry(tok.as_str()).or_insert(0) += 1;
        }
        let dlen = tokens.len() as f64;
        let mut doc_vec: BTreeMap<&str, f64> = BTreeMap::new();
        let mut d_sum_sq = 0.0;
        for (tok, count) in &counts {
            let w = (*count as f64 / dlen) * idf(tok);
            d_sum_sq += w * w;
            doc_vec.insert(*tok, w);
        }
        let d_norm_raw = d_sum_sq.sqrt();
        let doc_norm = if d_norm_raw == 0.0 { 1.0 } else { d_norm_raw };

        let mut dot = 0.0;
        for (tok, qw) in &query_vec {
            if let Some(dw) = doc_vec.get(tok.as_str()) {
                dot += qw * dw;
            }
        }
        let mut score = if query_norm > 0.0 && doc_norm > 0.0 {
            dot / (query_norm * doc_norm)
        } else {
            0.0
        };
        if score <= 0.0 {
            continue;
        }
        if !wanted.is_empty() && wanted.iter().any(|w| counts.contains_key(w.as_str())) {
            score = (score + exact_bonus).min(1.0);
        }
        scored.push((score, idx));
    }

    scored.sort_by(|a, b| {
        b.0.total_cmp(&a.0)
            .then_with(|| ids[a.1].cmp(&ids[b.1]))
    });

    let total_matches = scored.len();
    let to_write = total_matches.min(limit);
    if !out_indices.is_null() && !out_scores.is_null() {
        for (pos, (score, idx)) in scored.into_iter().take(to_write).enumerate() {
            unsafe {
                *out_indices.add(pos) = idx;
                *out_scores.add(pos) = score;
            }
        }
    }
    total_matches
}

/// Scores documents against `query` using exact TF-IDF cosine similarity.
///
/// Writes up to `limit` top results into `out_indices` and `out_scores`, sorted
/// descending by score with ties broken ascending by `doc_ids[i]`.
/// Returns the total number of matching documents (`score > 0.0`).
#[no_mangle]
pub extern "C" fn nexus_score_tfidf(
    query: *const c_char,
    doc_ids: *const *const c_char,
    doc_texts: *const *const c_char,
    doc_count: usize,
    exact_bonus: f64,
    limit: usize,
    out_indices: *mut usize,
    out_scores: *mut f64,
) -> usize {
    score_tfidf_impl(
        query,
        std::ptr::null(),
        0,
        doc_ids,
        doc_texts,
        doc_count,
        exact_bonus,
        limit,
        out_indices,
        out_scores,
    )
}

/// Variant for `RepoSearchPort` accepting caller-provided `exact_terms`.
#[no_mangle]
pub extern "C" fn nexus_score_repo_tfidf(
    query: *const c_char,
    extra_exact: *const *const c_char,
    extra_exact_count: usize,
    doc_ids: *const *const c_char,
    doc_texts: *const *const c_char,
    doc_count: usize,
    exact_bonus: f64,
    limit: usize,
    out_indices: *mut usize,
    out_scores: *mut f64,
) -> usize {
    score_tfidf_impl(
        query,
        extra_exact,
        extra_exact_count,
        doc_ids,
        doc_texts,
        doc_count,
        exact_bonus,
        limit,
        out_indices,
        out_scores,
    )
}

fn cosine_similarity(a: &[f64], b: &[f64]) -> f64 {
    let mut dot = 0.0;
    let mut norm_a = 0.0;
    let mut norm_b = 0.0;
    for (x, y) in a.iter().zip(b.iter()) {
        dot += x * y;
        norm_a += x * x;
        norm_b += y * y;
    }
    let denom = norm_a.sqrt() * norm_b.sqrt();
    if denom == 0.0 || !denom.is_finite() {
        0.0
    } else {
        (dot / denom).clamp(-1.0, 1.0)
    }
}

/// Computes exact cosine similarity over flat row-major `doc_count x dim` vectors.
///
/// Writes up to `limit` top indices and scores sorted descending by score with
/// ties broken ascending by document index. Returns the number of entries written.
#[no_mangle]
pub extern "C" fn nexus_cosine_topk(
    query_vec: *const f64,
    dim: usize,
    doc_vecs: *const f64,
    doc_count: usize,
    limit: usize,
    out_indices: *mut usize,
    out_scores: *mut f64,
) -> usize {
    if query_vec.is_null() || doc_vecs.is_null() || dim == 0 || doc_count == 0 || limit == 0 {
        return 0;
    }
    let query = unsafe { std::slice::from_raw_parts(query_vec, dim) };
    let docs = unsafe { std::slice::from_raw_parts(doc_vecs, doc_count * dim) };
    let mut scored: Vec<(f64, usize)> = (0..doc_count)
        .map(|i| {
            let row = &docs[i * dim..(i + 1) * dim];
            (cosine_similarity(query, row), i)
        })
        .collect();
    scored.sort_by(|a, b| b.0.total_cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    let to_write = scored.len().min(limit);
    if !out_indices.is_null() && !out_scores.is_null() {
        for (pos, (score, idx)) in scored.into_iter().take(to_write).enumerate() {
            unsafe {
                *out_indices.add(pos) = idx;
                *out_scores.add(pos) = score;
            }
        }
    }
    to_write
}

/// Hybrid dense-vector + k-hop CSR graph propagation ranker.
///
/// Propagates seed activation (`1.0`) up to `max_hops` using max-path decay
/// (`act * max(weight, 0) * decay`), normalizes graph scores to `[0, 1]`,
/// blends `vector_weight * vec_score + (1.0 - vector_weight) * graph_score`,
/// and writes up to `limit` top `(index, score)` pairs deterministically.
#[no_mangle]
pub extern "C" fn nexus_hybrid_graph_rank(
    query_vec: *const f64,
    dim: usize,
    node_vecs: *const f64,
    node_count: usize,
    row_offsets: *const usize,
    col_indices: *const usize,
    edge_weights: *const f64,
    edge_count: usize,
    seed_indices: *const usize,
    seed_count: usize,
    max_hops: usize,
    decay: f64,
    vector_weight: f64,
    limit: usize,
    out_indices: *mut usize,
    out_scores: *mut f64,
) -> usize {
    if node_count == 0 || limit == 0 {
        return 0;
    }
    let vw = if vector_weight.is_finite() {
        vector_weight.clamp(0.0, 1.0)
    } else {
        0.6
    };
    let hop_decay = if decay.is_finite() {
        decay.clamp(0.0, 1.0)
    } else {
        0.5
    };

    let mut vec_scores = vec![0.0f64; node_count];
    if !query_vec.is_null() && !node_vecs.is_null() && dim > 0 {
        let query = unsafe { std::slice::from_raw_parts(query_vec, dim) };
        let nodes = unsafe { std::slice::from_raw_parts(node_vecs, node_count * dim) };
        for i in 0..node_count {
            let row = &nodes[i * dim..(i + 1) * dim];
            vec_scores[i] = cosine_similarity(query, row).max(0.0);
        }
    }

    let mut activation = vec![0.0f64; node_count];
    if !seed_indices.is_null() && seed_count > 0 {
        let seeds = unsafe { std::slice::from_raw_parts(seed_indices, seed_count) };
        for &s in seeds {
            if s < node_count {
                activation[s] = 1.0;
            }
        }
        if !row_offsets.is_null() && !col_indices.is_null() && edge_count > 0 {
            let offsets = unsafe { std::slice::from_raw_parts(row_offsets, node_count + 1) };
            let cols = unsafe { std::slice::from_raw_parts(col_indices, edge_count) };
            let weights_opt = if !edge_weights.is_null() {
                Some(unsafe { std::slice::from_raw_parts(edge_weights, edge_count) })
            } else {
                None
            };
            let mut frontier = activation.clone();
            for _ in 0..max_hops {
                let mut next_frontier = vec![0.0f64; node_count];
                for u in 0..node_count {
                    let act = frontier[u];
                    if act <= 0.0 {
                        continue;
                    }
                    let start = offsets[u].min(edge_count);
                    let end = offsets[u + 1].min(edge_count);
                    if end <= start {
                        continue;
                    }
                    for e in start..end {
                        let v = cols[e];
                        if v >= node_count {
                            continue;
                        }
                        let w = match weights_opt {
                            Some(ws) if ws[e].is_finite() && ws[e] > 0.0 => ws[e],
                            Some(_) => 0.0,
                            None => 1.0,
                        };
                        let propagated = act * w * hop_decay;
                        if propagated > next_frontier[v] {
                            next_frontier[v] = propagated;
                        }
                        if propagated > activation[v] {
                            activation[v] = propagated;
                        }
                    }
                }
                frontier = next_frontier;
            }
        }
    }

    let max_act = activation.iter().copied().fold(0.0f64, f64::max);
    let mut scored: Vec<(f64, usize)> = (0..node_count)
        .map(|i| {
            let g_score = if max_act > 0.0 {
                activation[i] / max_act
            } else {
                0.0
            };
            let blended = vw * vec_scores[i] + (1.0 - vw) * g_score;
            (blended, i)
        })
        .collect();
    scored.sort_by(|a, b| b.0.total_cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
    let to_write = scored.len().min(limit);
    if !out_indices.is_null() && !out_scores.is_null() {
        for (pos, (score, idx)) in scored.into_iter().take(to_write).enumerate() {
            unsafe {
                *out_indices.add(pos) = idx;
                *out_scores.add(pos) = score;
            }
        }
    }
    to_write
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ffi::CString;

    #[test]
    fn camel_case_and_identifiers() {
        let toks = tokenize("CheckoutButton uses trust_gate and v2");
        assert!(toks.contains(&"checkoutbutton".to_string()));
        assert!(toks.contains(&"checkout".to_string()));
        assert!(toks.contains(&"button".to_string()));
        assert!(toks.contains(&"trust_gate".to_string()));
        assert!(toks.contains(&"v2".to_string()));
        let terms = exact_terms("CheckoutButton trust_gate plain");
        assert!(terms.contains("checkoutbutton"));
        assert!(terms.contains("trust_gate"));
        assert!(!terms.contains("plain"));
    }

    #[test]
    fn exact_identifier_ranks_above_split_words() {
        let q = CString::new("CheckoutButton").unwrap();
        let id0 = CString::new("a").unwrap();
        let id1 = CString::new("b").unwrap();
        let t0 = CString::new("checkout button layout").unwrap();
        let t1 = CString::new("def CheckoutButton(): pass").unwrap();
        let ids = [id0.as_ptr(), id1.as_ptr()];
        let texts = [t0.as_ptr(), t1.as_ptr()];
        let mut out_idx = [0usize; 2];
        let mut out_scores = [0.0f64; 2];
        let n = nexus_score_tfidf(
            q.as_ptr(),
            ids.as_ptr(),
            texts.as_ptr(),
            2,
            0.05,
            2,
            out_idx.as_mut_ptr(),
            out_scores.as_mut_ptr(),
        );
        assert_eq!(n, 2);
        assert_eq!(out_idx[0], 1);
        assert!(out_scores[0] >= out_scores[1]);
    }

    #[test]
    fn hybrid_graph_blends_vector_and_hops() {
        let q = [1.0f64, 0.0];
        let vecs = [
            1.0f64, 0.0, // node 0: high vector match (seed)
            0.0, 1.0,    // node 1: orthogonal vector, 1-hop neighbor of 0
            0.0, 1.0,    // node 2: orthogonal vector, isolated
        ];
        let row_offsets = [0usize, 1, 1, 1];
        let col_indices = [1usize];
        let edge_weights = [1.0f64];
        let seeds = [0usize];
        let mut out_idx = [0usize; 3];
        let mut out_scores = [0.0f64; 3];
        let n = nexus_hybrid_graph_rank(
            q.as_ptr(),
            2,
            vecs.as_ptr(),
            3,
            row_offsets.as_ptr(),
            col_indices.as_ptr(),
            edge_weights.as_ptr(),
            1,
            seeds.as_ptr(),
            1,
            2,
            0.5,
            0.5,
            3,
            out_idx.as_mut_ptr(),
            out_scores.as_mut_ptr(),
        );
        assert_eq!(n, 3);
        assert_eq!(out_idx, [0, 1, 2]);
        assert!(out_scores[0] > out_scores[1]);
        assert!(out_scores[1] > out_scores[2]);
    }
}
