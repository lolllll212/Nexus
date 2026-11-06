"""
Git repository ingester — auto-learn coding patterns from codebases.

Scans a git repo for Python files, extracts functions/classes with docstrings,
and creates training examples from them.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

from nexus.application.training.coding_store import CodingExample, CodingStore
from nexus.application.training.curriculum import CurriculumIndex


class GitIngester:
    """Extracts coding examples from git repositories."""

    def __init__(self, store: CodingStore) -> None:
        self._store = store

    def ingest_repo(
        self,
        repo_path: str,
        patterns: list[str] | None = None,
        *,
        domain: str = "coding",
        repo_id: str = "",
        curriculum_track: str = "",
        max_examples: int = 0,
    ) -> int:
        """Scan a local repo and create provenance-tagged training examples.

        ``max_examples`` bounds a single repository's contribution so one huge
        codebase cannot dominate the multi-domain curriculum.
        """
        patterns = patterns or ["*.py"]
        repo = Path(repo_path)
        if not repo.exists():
            return 0

        existing_tasks = {e.task for e in self._store.list_all()}
        count = 0

        for pattern in patterns:
            for filepath in repo.rglob(pattern):
                if ".venv" in str(filepath) or "__pycache__" in str(filepath):
                    continue
                examples = self._extract_from_file(filepath, repo)
                for ex in examples:
                    if max_examples and count >= max_examples:
                        return count
                    if ex.task not in existing_tasks:
                        ex.source = "git" if not repo_id else "curriculum"
                        ex.domain = domain
                        ex.repo_id = repo_id or Path(repo_path).name
                        ex.curriculum_track = curriculum_track
                        self._store.add(ex)
                        existing_tasks.add(ex.task)
                        count += 1

        return count

    def _extract_from_file(self, filepath: Path, repo_root: Path) -> list[CodingExample]:
        """Extract function/class definitions as training examples."""
        try:
            source = filepath.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(source)
        except (SyntaxError, Exception):
            return []

        examples = []
        relative_path = str(filepath.relative_to(repo_root))

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ex = self._extract_function(node, source, relative_path)
                if ex:
                    examples.append(ex)
            elif isinstance(node, ast.ClassDef):
                ex = self._extract_class(node, source, relative_path)
                if ex:
                    examples.append(ex)

        return examples

    def _extract_function(self, node, source: str, filepath: str) -> CodingExample | None:
        """Extract a function as a training example."""
        docstring = ast.get_docstring(node) or ""
        if not docstring or len(docstring) < 10:
            return None

        # Extract function source
        lines = source.split("\n")
        start = node.lineno - 1
        end = node.end_lineno or start + 20
        func_source = "\n".join(lines[start:end])

        # Extract type hints for context
        args = []
        for arg in node.args.args:
            if arg.arg != "self" and arg.arg != "cls":
                args.append(arg.arg)

        task = f"Write a function `{node.name}` that {docstring.split('.')[0].lower().rstrip()}"
        explanation = f"From {filepath}. {docstring}"

        return CodingExample(
            task=task,
            solution=func_source,
            language="python",
            category=self._infer_category(node.name, docstring),
            tags=self._extract_tags(node.name, docstring),
            explanation=explanation,
            difficulty=self._infer_difficulty(func_source),
            source="git",
        )

    def _extract_class(self, node, source: str, filepath: str) -> CodingExample | None:
        """Extract a class as a training example."""
        docstring = ast.get_docstring(node) or ""
        if not docstring or len(docstring) < 10:
            return None

        lines = source.split("\n")
        start = node.lineno - 1
        end = node.end_lineno or start + 50
        class_source = "\n".join(lines[start : min(end, start + 80)])

        methods = [n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

        task = f"Implement a `{node.name}` class that {docstring.split('.')[0].lower().rstrip()}"
        explanation = f"From {filepath}. Methods: {', '.join(methods)}. {docstring}"

        return CodingExample(
            task=task,
            solution=class_source,
            language="python",
            category=self._infer_category(node.name, docstring),
            tags=self._extract_tags(node.name, docstring),
            explanation=explanation,
            difficulty=self._infer_difficulty(class_source),
            source="git",
        )

    def _infer_category(self, name: str, docstring: str) -> str:
        text = f"{name} {docstring}".lower()
        if any(w in text for w in ["sort", "search", "binary", "traverse"]):
            return "algorithms"
        if any(w in text for w in ["stack", "queue", "tree", "graph", "list", "map", "cache"]):
            return "data-structures"
        if any(w in text for w in ["api", "endpoint", "route", "server", "http"]):
            return "api"
        if any(w in text for w in ["test", "assert", "mock", "fixture"]):
            return "testing"
        if any(w in text for w in ["parse", "read", "write", "file", "csv", "json"]):
            return "data-processing"
        return "general"

    def _extract_tags(self, name: str, docstring: str) -> list[str]:
        tags = []
        text = f"{name} {docstring}".lower()
        keywords = [
            "async",
            "decorator",
            "generator",
            "context",
            "dataclass",
            "enum",
            "exception",
            "iterator",
            "callback",
            "factory",
            "singleton",
            "adapter",
        ]
        for kw in keywords:
            if kw in text:
                tags.append(kw)
        tags.append("imported")
        return tags

    def _infer_difficulty(self, source: str) -> str:
        lines = len(source.split("\n"))
        if lines < 15:
            return "easy"
        if lines < 40:
            return "medium"
        return "hard"


# ── 110-repository curriculum ingestion ────────────────────────────────────


@dataclass
class CurriculumIngestReport:
    """Passive, local-only indexing result for one curriculum pass."""

    total_repositories: int = 0
    repos_indexed: int = 0
    repos_missing_locally: int = 0
    examples_added: int = 0
    by_track: dict = field(default_factory=dict)
    phase: str = "pre_board"
    gated_reason: str = ""
    errors: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "total_repositories": self.total_repositories,
            "repos_indexed": self.repos_indexed,
            "repos_missing_locally": self.repos_missing_locally,
            "examples_added": self.examples_added,
            "by_track": dict(self.by_track),
            "phase": self.phase,
            "gated_reason": self.gated_reason,
            "errors": list(self.errors),
        }


class CurriculumIngester:
    """Passive multi-domain indexer over the 110-repository curriculum.

    Only repositories that are *already present* under ``repos_root`` are read.
    Nothing is cloned, nothing is fetched and no example is generated by an LLM.
    This is the pre-board-safe counterpart of full training: it builds provenance-
    tagged examples whose ``domain``, ``repo_id`` and ``curriculum_track`` fields
    let the post-board trainer select a balanced multi-domain batch.
    """

    def __init__(self, store: CodingStore, ingester: "GitIngester | None" = None, phase_gate=None) -> None:
        self._store = store
        self._ingester = ingester or GitIngester(store)
        self._phase_gate = phase_gate

    def load_index(self, manifest_path=None) -> CurriculumIndex:
        """Load the manifest with stdlib only, keeping the application layer free
        of infrastructure imports (hexagonal / import-linter contract)."""
        import json
        import os
        from pathlib import Path

        default = Path(__file__).resolve().parents[4] / "data" / "curriculum" / "repositories.json"
        target = Path(manifest_path or os.environ.get("NEXUS_CURRICULUM_MANIFEST") or default)
        raw = json.loads(target.read_text(encoding="utf-8"))
        index = CurriculumIndex.from_manifest(raw)
        problems = index.validate()
        if problems:
            raise ValueError(f"invalid curriculum manifest: {problems[:5]}")
        return index

    def index_manifest(self, manifest_path=None) -> dict:
        """Validate and report on the manifest without touching any repository."""
        return self.load_index(manifest_path).stats()

    def ingest(
        self,
        manifest_path=None,
        repos_root: str | Path = "data/curriculum/checkouts",
        max_examples_per_repo: int = 40,
        limit: int = 0,
    ) -> CurriculumIngestReport:
        """Walk the manifest, indexing locally available clones only."""
        from pathlib import Path

        index = self.load_index(manifest_path)
        report = CurriculumIngestReport(total_repositories=len(index))
        if self._phase_gate is not None:
            decision = self._phase_gate.allow("passive_indexing")
            report.phase = decision.phase.value
            if not decision.allowed:
                report.gated_reason = decision.reason
                return report
        else:
            report.phase = "pre_board"

        root = Path(repos_root)
        entries = index.entries[:limit] if limit else index.entries
        for entry in entries:
            candidates = [root / entry.clone_slug, root / entry.repo]
            repo_path = next((p for p in candidates if p.is_dir()), None)
            if repo_path is None:
                report.repos_missing_locally += 1
                continue
            try:
                count = self._ingester.ingest_repo(
                    str(repo_path),
                    patterns=list(entry.ingest_patterns) or ["*.py"],
                    domain=entry.track,
                    repo_id=entry.repo,
                    curriculum_track=entry.track,
                    max_examples=max_examples_per_repo,
                )
            except Exception as exc:  # one broken clone must not stop the pass
                report.errors.append(f"{entry.repo}: {exc}")
                continue
            report.repos_indexed += 1
            report.examples_added += count
            report.by_track[entry.track] = report.by_track.get(entry.track, 0) + count
        return report
