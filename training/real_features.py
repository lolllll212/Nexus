#!/usr/bin/env python3
"""Real feature extraction for code-repair tasks.

Features are learned from the actual task corpus with scikit-learn:
TF-IDF over code-aware tokens followed by TruncatedSVD.  Nothing here is
random: fitting on the training split and transforming held-out tasks is the
standard train/test protocol.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

import joblib
import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer

from training.real_tasks import MutationTask, load_tasks

logger = logging.getLogger(__name__)

# Keep identifiers, numbers and operators: operator tokens are the signal.
CODE_TOKEN_PATTERN = r"[A-Za-z_][A-Za-z0-9_]*|[<>=!+\-*/%]+|\d+"


class CodeFeaturizer:
    """TF-IDF + SVD featurizer fitted on real repair tasks."""

    def __init__(
        self,
        n_components: int = 128,
        max_features: int = 30_000,
        ngram_range: Tuple[int, int] = (1, 2),
        seed: int = 42,
    ):
        self.n_components = n_components
        self.max_features = max_features
        self.ngram_range = ngram_range
        self.seed = seed
        self.vectorizer: Optional[TfidfVectorizer] = None
        self.svd: Optional[TruncatedSVD] = None
        self.dim: int = 0

    # ------------------------------------------------------------------
    # Document construction
    # ------------------------------------------------------------------

    @staticmethod
    def _read_test(repo_root: Path, task: MutationTask, limit: int = 4_000) -> str:
        path = Path(repo_root) / task.test
        try:
            return path.read_text(encoding="utf-8", errors="ignore")[:limit]
        except OSError:
            return ""

    def context_doc(self, repo_root: Path, task: MutationTask) -> str:
        test_source = self._read_test(repo_root, task)
        return (
            f"{task.module} {task.qualname} {task.test}\n"
            f"{test_source}\n{task.failing_output}"
        )

    @staticmethod
    def candidate_doc(task: MutationTask, source: str) -> str:
        return f"{task.qualname} {task.test}\n{source}"

    # ------------------------------------------------------------------
    # Fit / transform
    # ------------------------------------------------------------------

    def fit(self, repo_root: Path, tasks: Sequence[MutationTask]) -> "CodeFeaturizer":
        if not tasks:
            raise ValueError("cannot fit featurizer on zero tasks")
        docs: List[str] = []
        for task in tasks:
            docs.append(self.context_doc(repo_root, task))
            docs.extend(self.candidate_doc(task, c) for c in task.candidates)

        self.vectorizer = TfidfVectorizer(
            token_pattern=CODE_TOKEN_PATTERN,
            lowercase=True,
            ngram_range=self.ngram_range,
            max_features=self.max_features,
            min_df=1,
        )
        matrix = self.vectorizer.fit_transform(docs)
        max_components = max(1, min(matrix.shape) - 1)
        self.dim = max(1, min(self.n_components, max_components))
        self.svd = TruncatedSVD(n_components=self.dim, random_state=self.seed)
        self.svd.fit(matrix)
        logger.info(
            "Fitted featurizer: %d docs, %d tf-idf features -> %d dims",
            len(docs),
            matrix.shape[1],
            self.dim,
        )
        return self

    def transform_task(
        self, repo_root: Path, task: MutationTask
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Return (context_vector, candidate_matrix) with shapes (D,), (K, D)."""
        if self.vectorizer is None or self.svd is None:
            raise RuntimeError("featurizer is not fitted")
        docs = [self.context_doc(repo_root, task)]
        docs.extend(self.candidate_doc(task, c) for c in task.candidates)
        matrix = self.vectorizer.transform(docs)
        reduced = self.svd.transform(matrix)
        return reduced[0].astype(np.float32), reduced[1:].astype(np.float32)

    def transform_many(
        self, repo_root: Path, tasks: Sequence[MutationTask]
    ) -> List[Tuple[np.ndarray, np.ndarray]]:
        return [self.transform_task(repo_root, t) for t in tasks]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, path: Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(
            {
                "vectorizer": self.vectorizer,
                "svd": self.svd,
                "dim": self.dim,
                "n_components": self.n_components,
                "max_features": self.max_features,
                "ngram_range": self.ngram_range,
                "seed": self.seed,
            },
            path,
        )
        return path

    @classmethod
    def load(cls, path: Path) -> "CodeFeaturizer":
        payload = joblib.load(path)
        featurizer = cls(
            n_components=payload["n_components"],
            max_features=payload["max_features"],
            ngram_range=tuple(payload["ngram_range"]),
            seed=payload["seed"],
        )
        featurizer.vectorizer = payload["vectorizer"]
        featurizer.svd = payload["svd"]
        featurizer.dim = payload["dim"]
        return featurizer


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument(
        "--output", type=Path, default=Path("training/models/featurizer.joblib")
    )
    parser.add_argument("--components", type=int, default=128)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    tasks = load_tasks(args.tasks)
    featurizer = CodeFeaturizer(n_components=args.components).fit(args.repo, tasks)
    featurizer.save(args.output)
    context, candidates = featurizer.transform_task(args.repo, tasks[0])
    print(
        json.dumps(
            {
                "tasks": len(tasks),
                "dim": featurizer.dim,
                "context_shape": list(context.shape),
                "candidates_shape": list(candidates.shape),
                "output": str(args.output),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
