#!/usr/bin/env python3
"""Build a real code-repair task corpus from this repository.

Every task is grounded in executable evidence:

1. A source function/method is located with :mod:`ast`.
2. The test file that covers it is discovered from ``tests/``.
3. The unmodified test file must PASS (baseline, real pytest run).
4. A semantic mutation is applied to the function (operator swap, boolean
   flip, ...).  The mutated test file must FAIL (real pytest run) - otherwise
   the mutant is equivalent and is discarded.
5. The task's candidates are the original (gold) function plus the verified
   failing mutants.  Picking the gold candidate and applying it makes the
   real test pass again.

No random rewards, no simulated environment: every label is produced by
running pytest against a temporary copy of ``src/`` and ``tests/``.
"""

from __future__ import annotations

import argparse
import ast
import atexit
import hashlib
import io
import json
import logging
import os
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

MAX_SEGMENT_CHARS = 4_000
BASELINE_TIMEOUT = 10
MUTANT_TIMEOUT = 60
BASELINE_MAX_SECONDS = 8.0
MAX_MUTANTS_PER_TARGET = 3
MAX_MUTATION_ATTEMPTS = 12

# (old, new, difficulty) - text-level, so formatting/indentation is preserved.
OPERATORS: Tuple[Tuple[str, str, float], ...] = (
    # comparisons
    ("==", "!=", 0.30),
    ("!=", "==", 0.30),
    ("<=", "<", 0.50),
    (">=", ">", 0.50),
    ("<", "<=", 0.50),
    (">", ">=", 0.50),
    # boolean logic
    (" and ", " or ", 0.60),
    (" or ", " and ", 0.60),
    ("True", "False", 0.70),
    ("False", "True", 0.70),
    ("not ", "", 0.75),
    # membership
    (" in ", " not in ", 0.70),
    ("is not None", "is None", 0.80),
    ("is None", "is not None", 0.80),
    # arithmetic
    (" + ", " - ", 0.40),
    (" - ", " + ", 0.40),
    ("*", "/", 0.45),
    ("//", "/", 0.45),
    ("%", "//", 0.45),
    # constants and builtins
    ("0", "1", 0.55),
    ("1", "0", 0.55),
    (" + 1", " + 2", 0.50),
    (" - 1", " - 2", 0.50),
    ("min(", "max(", 0.65),
    ("max(", "min(", 0.65),
)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class Target:
    """A function/method plus the test that covers it."""

    module: str  # posix path relative to the repo root, e.g. src/nexus/...
    qualname: str
    test: str  # posix path relative to the repo root, e.g. tests/unit/...
    segment: str
    lineno: int
    end_lineno: int


@dataclass
class MutationTask:
    """A real repair task: choose the version of a function that passes tests."""

    id: str
    module: str
    qualname: str
    test: str
    gold_source: str
    candidates: List[str]
    gold_index: int
    active_mutant: int
    failing_output: str
    operator: str
    difficulty: float
    baseline_seconds: float
    lineno: int
    end_lineno: int
    mutants: int = 0

    def to_json(self) -> Dict:
        return asdict(self)

    @classmethod
    def from_json(cls, data: Dict) -> "MutationTask":
        return cls(**data)


# ---------------------------------------------------------------------------
# Sandbox: isolated copy of src/ + tests/, real pytest runs
# ---------------------------------------------------------------------------


class Sandbox:
    """Temporary copy of the repository's source and tests."""

    def __init__(self, repo_root: Path):
        self.root = Path(tempfile.mkdtemp(prefix="nexus_mut_"))
        for name in ("src", "tests"):
            src = repo_root / name
            if not src.exists():
                raise FileNotFoundError(f"missing {src}")
            shutil.copytree(
                src,
                self.root / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"),
            )
        for name in ("pytest.ini", "pyproject.toml"):
            src = repo_root / name
            if src.exists():
                shutil.copy2(src, self.root / name)
        self._pristine: Dict[str, str] = {}

    def original(self, module_rel: str) -> str:
        if module_rel not in self._pristine:
            self._pristine[module_rel] = (self.root / module_rel).read_text(
                encoding="utf-8"
            )
        return self._pristine[module_rel]

    def write_module(self, module_rel: str, text: str) -> None:
        path = self.root / module_rel
        path.write_text(text, encoding="utf-8")

    def restore(self, module_rel: str) -> None:
        self.write_module(module_rel, self.original(module_rel))

    def run_test(
        self, test_rel: str, timeout: int = MUTANT_TIMEOUT, fail_fast: bool = False
    ) -> Tuple[int, str, float]:
        env = os.environ.copy()
        env["PYTHONPATH"] = str(self.root / "src")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.setdefault("NEXUS_INFRA_BACKEND", "memory")
        started = time.perf_counter()
        args = [
            sys.executable,
            "-m",
            "pytest",
            test_rel,
            "-q",
            "--no-header",
            "-p",
            "no:cacheprovider",
            "--tb=short",
        ]
        if fail_fast:
            args.append("-x")
        proc = subprocess.run(
            args,
            cwd=self.root,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        elapsed = time.perf_counter() - started
        return proc.returncode, (proc.stdout or "") + "\n" + (proc.stderr or ""), elapsed

    def cleanup(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)


_local = threading.local()
_ALL_SANDBOXES: List[Sandbox] = []


def _sandbox(repo_root: Path) -> Sandbox:
    sandbox = getattr(_local, "sandbox", None)
    if sandbox is None:
        sandbox = Sandbox(repo_root)
        _local.sandbox = sandbox
        _ALL_SANDBOXES.append(sandbox)
    return sandbox


def cleanup_thread_sandbox() -> None:
    """Remove the calling thread's sandbox (safe to call at the end of a run)."""
    sandbox = getattr(_local, "sandbox", None)
    if sandbox is not None:
        sandbox.cleanup()
        if sandbox in _ALL_SANDBOXES:
            _ALL_SANDBOXES.remove(sandbox)
        _local.sandbox = None


@atexit.register
def _cleanup_all_sandboxes() -> None:  # pragma: no cover - interpreter shutdown
    for sandbox in list(_ALL_SANDBOXES):
        sandbox.cleanup()
    _ALL_SANDBOXES.clear()


# ---------------------------------------------------------------------------
# Target discovery
# ---------------------------------------------------------------------------


def _module_dotted(module_rel: str) -> str:
    path = Path(module_rel)
    parts = list(path.with_suffix("").parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    return ".".join(parts)


def _find_test(repo_root: Path, module_rel: str) -> Optional[str]:
    stem = Path(module_rel).stem
    exact = repo_root / "tests" / "unit" / f"test_{stem}.py"
    if exact.exists():
        return exact.relative_to(repo_root).as_posix()

    dotted = _module_dotted(module_rel)
    needle = f"nexus.{dotted.split('.', 1)[1]}" if dotted.startswith("nexus.") else dotted
    for test in sorted((repo_root / "tests" / "unit").rglob("test_*.py")):
        try:
            text = test.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if needle in text:
            return test.relative_to(repo_root).as_posix()
    return None


def discover_targets(repo_root: Path) -> List[Target]:
    """Find (function, covering test) pairs in the real repository."""
    targets: List[Target] = []
    for py in sorted((repo_root / "src" / "nexus").rglob("*.py")):
        if "__pycache__" in py.parts:
            continue
        try:
            source = py.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (OSError, SyntaxError):
            continue
        lines = source.splitlines(keepends=True)
        test = _find_test(repo_root, py.relative_to(repo_root).as_posix())
        if test is None:
            continue
        module_rel = py.relative_to(repo_root).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.name.startswith("__") and node.name.endswith("__"):
                continue
            if node.end_lineno is None or node.end_lineno <= node.lineno:
                continue
            segment = "".join(lines[node.lineno - 1 : node.end_lineno])
            if not (40 <= len(segment) <= MAX_SEGMENT_CHARS):
                continue
            qualname = getattr(node, "name", "?")
            targets.append(
                Target(
                    module=module_rel,
                    qualname=qualname,
                    test=test,
                    segment=segment,
                    lineno=node.lineno,
                    end_lineno=node.end_lineno,
                )
            )
    return targets


# ---------------------------------------------------------------------------
# Mutation + verification
# ---------------------------------------------------------------------------


def _is_word_char(char: str) -> bool:
    return char.isalnum() or char == "_"


def _adjacent_blocks(token_char: str, neighbor: str) -> bool:
    """Does ``neighbor`` make ``token_char`` part of a larger identifier?

    Digits may sit next to other digits (``10`` -> ``11`` is a real numeric
    mutation) but not next to letters or underscores (``x1`` -> ``x0`` would
    only produce a NameError, not a semantic change).
    """
    if token_char.isdigit():
        return neighbor.isalpha() or neighbor == "_"
    return _is_word_char(neighbor)


def _at_word_boundary(segment: str, idx: int, token: str) -> bool:
    """Reject matches that sit inside an identifier (``cannot`` / ``x1``)."""
    end = idx + len(token)
    if (
        _is_word_char(token[0])
        and idx > 0
        and _adjacent_blocks(token[0], segment[idx - 1])
    ):
        return False
    if (
        _is_word_char(token[-1])
        and end < len(segment)
        and _adjacent_blocks(token[-1], segment[end])
    ):
        return False
    return True


def _all_mutations(segment: str) -> List[Tuple[str, str, str, float, int]]:
    """Every distinct single-occurrence mutation of ``segment``.

    Returns ``(old, new, mutated, difficulty, offset)`` where ``offset`` is the
    index in ``segment`` at which the replacement starts.
    """
    seen = set()
    mutations: List[Tuple[str, str, str, float, int]] = []
    for old, new, difficulty in OPERATORS:
        start = 0
        while True:
            idx = segment.find(old, start)
            if idx < 0:
                break
            start = idx + max(1, len(old))
            if not _at_word_boundary(segment, idx, old):
                continue
            mutated = segment[:idx] + new + segment[idx + len(old) :]
            if mutated in seen:
                continue
            seen.add(mutated)
            mutations.append((old, new, mutated, difficulty, idx))
    return mutations


def _change_offset(old: str, new: str) -> int:
    """Offset of the first character that actually differs between old and new."""
    limit = min(len(old), len(new))
    i = 0
    while i < limit and old[i] == new[i]:
        i += 1
    return min(i, max(0, len(old) - 1))


def _mutations(
    segment: str,
    rng: Optional[random.Random] = None,
    limit: int = MAX_MUTATION_ATTEMPTS,
) -> List[Tuple[str, str, str, float, int]]:
    """Sample up to ``limit`` mutations, optionally shuffled by ``rng``.

    Shuffling matters: the operator list is ordered, so without it a function
    containing ``==`` would only ever be tested with ``==`` mutations and the
    corpus would be biased toward whichever operators appear first.
    """
    mutations = _all_mutations(segment)
    if rng is not None:
        rng.shuffle(mutations)
    return mutations[:limit]


# ---------------------------------------------------------------------------
# String / comment masking
# ---------------------------------------------------------------------------


def _literal_spans(module_text: str) -> List[Tuple[Tuple[int, int], Tuple[int, int]]]:
    """Spans of string literals and comments, as ((line, col), (line, col))."""
    spans: List[Tuple[Tuple[int, int], Tuple[int, int]]] = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(module_text).readline)
        for tok in tokens:
            if tok.type in (tokenize.STRING, tokenize.COMMENT):
                spans.append((tok.start, tok.end))
    except (tokenize.TokenError, IndentationError):
        pass
    return spans


def _inside_literal(
    spans: Sequence[Tuple[Tuple[int, int], Tuple[int, int]]],
    line: int,
    col: int,
) -> bool:
    return any(start <= (line, col) < end for start, end in spans)


def _absolute_position(segment: str, offset: int, start_line: int) -> Tuple[int, int]:
    """Map an offset inside ``segment`` to a 1-based (line, 0-based col)."""
    before = segment[:offset]
    line = start_line + before.count("\n")
    col = len(before.rsplit("\n", 1)[-1])
    return line, col


def _replace_segment(module_text: str, target: Target, new_segment: str) -> str:
    lines = module_text.splitlines(keepends=True)
    if not new_segment.endswith("\n"):
        new_segment += "\n"
    return "".join(lines[: target.lineno - 1]) + new_segment + "".join(
        lines[target.end_lineno :]
    )


def _verify_mutant(
    repo_root: Path, target: Target, mutated: str
) -> Optional[Tuple[int, str, float]]:
    sandbox = _sandbox(repo_root)
    module_text = sandbox.original(target.module)
    patched = _replace_segment(module_text, target, mutated)
    try:
        compile(patched, target.module, "exec")
    except SyntaxError:
        return None

    sandbox.write_module(target.module, patched)
    try:
        return sandbox.run_test(target.test, fail_fast=True)
    except subprocess.TimeoutExpired:
        return None
    finally:
        sandbox.restore(target.module)


def _baseline(repo_root: Path, test_rel: str) -> Tuple[bool, float, str]:
    sandbox = _sandbox(repo_root)
    try:
        code, output, seconds = sandbox.run_test(test_rel, timeout=BASELINE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, float(BASELINE_TIMEOUT), "timeout"
    return code == 0 and seconds <= BASELINE_MAX_SECONDS, seconds, output


def build_real_tasks(
    repo_root: Path,
    count: int = 500,
    workers: int = 6,
    seed: int = 42,
    max_targets: Optional[int] = None,
) -> List[MutationTask]:
    """Build up to ``count`` verified repair tasks."""
    repo_root = Path(repo_root).resolve()
    targets = discover_targets(repo_root)
    rng = random.Random(seed)
    rng.shuffle(targets)
    if max_targets is not None:
        targets = targets[:max_targets]

    logger.info("Discovered %d (function, test) targets", len(targets))

    # One pool for the whole build: worker threads keep their sandbox across batches.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # Baseline every unique test file once, in parallel sandboxes.
        test_files = sorted({t.test for t in targets})
        baseline: Dict[str, Tuple[bool, float, str]] = {}
        futures = {pool.submit(_baseline, repo_root, t): t for t in test_files}
        for future, test_rel in futures.items():
            try:
                baseline[test_rel] = future.result()
            except Exception as exc:  # pragma: no cover - defensive
                logger.debug("baseline failed for %s: %s", test_rel, exc)
                baseline[test_rel] = (False, 0.0, str(exc))

        usable = [t for t in targets if baseline.get(t.test, (False,))[0]]
        logger.info(
            "%d/%d test files pass baseline; %d usable targets",
            sum(1 for ok, _, _ in baseline.values() if ok),
            len(baseline),
            len(usable),
        )

        tasks: List[MutationTask] = []
        # Process targets in small batches so verification stays parallel.
        batch_size = max(workers * 2, 4)
        for offset in range(0, len(usable), batch_size):
            if len(tasks) >= count:
                break
            batch = usable[offset : offset + batch_size]
            jobs: List[Tuple[Target, str, str, str, float]] = []
            for target in batch:
                # Never mutate string literals or comments: a mutant that only
                # changes an error message fails the test for the wrong reason.
                literals = _literal_spans(repo_root.joinpath(target.module).read_text(encoding="utf-8"))
                for old, new, mutated, difficulty, idx in _mutations(
                    target.segment, rng=rng
                ):
                    line, col = _absolute_position(
                        target.segment,
                        idx + _change_offset(old, new),
                        target.lineno,
                    )
                    if _inside_literal(literals, line, col):
                        continue
                    jobs.append((target, old, new, mutated, difficulty))

            verified: Dict[int, List[Tuple[str, str, str, str, float]]] = {}
            futures = {
                pool.submit(_verify_mutant, repo_root, target, mutated): (
                    id(target),
                    old,
                    new,
                    mutated,
                    difficulty,
                )
                for target, old, new, mutated, difficulty in jobs
            }
            for future, (key, old, new, mutated, difficulty) in futures.items():
                try:
                    result = future.result()
                except Exception as exc:  # pragma: no cover - defensive
                    logger.debug("mutant verification failed: %s", exc)
                    continue
                if result is None:
                    continue
                code, output, seconds = result
                if code == 0:
                    continue  # equivalent mutant
                verified.setdefault(key, []).append(
                    (old, new, mutated, output, difficulty)
                )

            for target in batch:
                found = verified.get(id(target))
                if not found:
                    continue
                found = found[:MAX_MUTANTS_PER_TARGET]
                gold = target.segment
                mutants = [m for _, _, m, _, _ in found]
                candidates = [gold] + mutants
                order = list(range(len(candidates)))
                rng.shuffle(order)
                shuffled = [candidates[i] for i in order]
                gold_index = shuffled.index(gold)
                old, new, active_source, active_output, _ = found[0]
                task_id = hashlib.sha1(
                    f"{target.module}:{target.qualname}:{active_source}".encode("utf-8")
                ).hexdigest()[:12]
                tasks.append(
                    MutationTask(
                        id=task_id,
                        module=target.module,
                        qualname=target.qualname,
                        test=target.test,
                        gold_source=gold,
                        candidates=shuffled,
                        gold_index=gold_index,
                        active_mutant=shuffled.index(active_source),
                        failing_output=active_output[-2_500:],
                        operator=f"{old}->{new}",
                        difficulty=max(d for _, _, _, _, d in found),
                        baseline_seconds=baseline[target.test][1],
                        lineno=target.lineno,
                        end_lineno=target.end_lineno,
                        mutants=len(mutants),
                    )
                )
                if len(tasks) >= count:
                    break

    logger.info("Built %d verified repair tasks", len(tasks))
    return tasks


# ---------------------------------------------------------------------------
# Execution-based evaluation
# ---------------------------------------------------------------------------


def execute_candidate(repo_root: Path, task: MutationTask, candidate_index: int) -> Tuple[bool, str]:
    """Apply a candidate to a sandbox and run the real test. Returns (passed, output)."""
    sandbox = _sandbox(Path(repo_root).resolve())
    module_text = sandbox.original(task.module)
    target = Target(
        module=task.module,
        qualname=task.qualname,
        test=task.test,
        segment=task.gold_source,
        lineno=task.lineno,
        end_lineno=task.end_lineno,
    )
    patched = _replace_segment(module_text, target, task.candidates[candidate_index])
    sandbox.write_module(task.module, patched)
    try:
        code, output, _ = sandbox.run_test(task.test)
    finally:
        sandbox.restore(task.module)
    return code == 0, output[-2_500:]


# ---------------------------------------------------------------------------
# Persistence / CLI
# ---------------------------------------------------------------------------


def save_tasks(tasks: Sequence[MutationTask], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for task in tasks:
            handle.write(json.dumps(task.to_json(), ensure_ascii=False) + "\n")
    return path


def load_tasks(path: Path) -> List[MutationTask]:
    tasks: List[MutationTask] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                tasks.append(MutationTask.from_json(json.loads(line)))
    return tasks


def summarize(tasks: Sequence[MutationTask]) -> Dict:
    if not tasks:
        return {"tasks": 0}
    ks = [len(t.candidates) for t in tasks]
    return {
        "tasks": len(tasks),
        "modules": len({t.module for t in tasks}),
        "tests": len({t.test for t in tasks}),
        "candidates_min": min(ks),
        "candidates_max": max(ks),
        "candidates_mean": sum(ks) / len(ks),
        "mutants_mean": sum(t.mutants for t in tasks) / len(tasks),
        "difficulty_mean": sum(t.difficulty for t in tasks) / len(tasks),
        "baseline_seconds_mean": sum(t.baseline_seconds for t in tasks) / len(tasks),
        "operators": sorted({t.operator for t in tasks}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-targets", type=int, default=None)
    parser.add_argument(
        "--output", type=Path, default=Path("training/data/real_tasks/tasks.jsonl")
    )
    parser.add_argument("--repo", type=Path, default=Path("."))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    started = time.perf_counter()
    tasks = build_real_tasks(
        repo_root=args.repo,
        count=args.count,
        workers=args.workers,
        seed=args.seed,
        max_targets=args.max_targets,
    )
    save_tasks(tasks, args.output)
    print(json.dumps(summarize(tasks), indent=2))
    print(f"saved {len(tasks)} tasks to {args.output}")
    print(f"elapsed {time.perf_counter() - started:.1f}s")


if __name__ == "__main__":
    main()
