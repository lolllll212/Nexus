"""Loaders for the two committed datasets: the corpus and the 110-repo curriculum.

Both datasets are *data*, not code. They live under ``data/`` so they can be
reviewed, versioned and replaced without touching an adapter, and both paths
can be overridden for tests or a different deployment:

* ``NEXUS_DISCOVERY_CORPUS``     -> path to a corpus manifest JSON
* ``NEXUS_CURRICULUM_MANIFEST``  -> path to a curriculum manifest JSON
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from nexus.domain.discovery.corpus import CorpusIndex

_REPO_ROOT = Path(__file__).resolve().parents[5]
_DEFAULT_CORPUS = _REPO_ROOT / "data" / "discovery" / "corpus.json"
_DEFAULT_CURRICULUM = _REPO_ROOT / "data" / "curriculum" / "repositories.json"

ENV_CORPUS = "NEXUS_DISCOVERY_CORPUS"
ENV_CURRICULUM = "NEXUS_CURRICULUM_MANIFEST"


def _repo_root() -> Path:
    """Repo root, resolved from this file rather than the process cwd."""
    return _REPO_ROOT


def corpus_path() -> Path:
    return Path(os.environ.get(ENV_CORPUS) or _DEFAULT_CORPUS)


def curriculum_path() -> Path:
    return Path(os.environ.get(ENV_CURRICULUM) or _DEFAULT_CURRICULUM)


def load_corpus(path: str | Path | None = None) -> CorpusIndex:
    """Load and validate the cross-epoch corpus into a pure ``CorpusIndex``."""
    target = Path(path) if path is not None else corpus_path()
    raw = json.loads(target.read_text(encoding="utf-8"))
    index = CorpusIndex.from_manifest(raw)
    problems = index.validate()
    if problems:
        raise ValueError(f"invalid corpus manifest {target}: {problems[:5]}")
    return index


def load_curriculum(path: str | Path | None = None) -> dict[str, Any]:
    """Load the raw 110-repository curriculum manifest."""
    target = Path(path) if path is not None else curriculum_path()
    raw = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(raw.get("repositories"), list):
        raise ValueError(f"invalid curriculum manifest {target}: missing repositories list")
    return raw
