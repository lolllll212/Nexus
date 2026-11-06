"""Adapters that load the committed discovery datasets from disk."""

from __future__ import annotations

from nexus.infrastructure.adapters.discovery.loaders import (
    corpus_path,
    curriculum_path,
    load_corpus,
    load_curriculum,
)

__all__ = ["corpus_path", "curriculum_path", "load_corpus", "load_curriculum"]
