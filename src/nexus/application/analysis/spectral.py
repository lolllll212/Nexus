"""Spectral coupling analysis: how entangled is a change with the repo?

Two questions an agent needs answered before it starts patching:

* **Where does this change land?**  :class:`RepoScanner` parses a repository
  into a qualified import/call graph and :func:`build_coupling` turns that graph
  into a bipartite incidence matrix (rows = entities, columns = constraints).
* **Can this be done locally?**  The squared singular values of that matrix are
  the Schmidt weights of the bipartition, and their Shannon entropy is the
  *measured* coupling complexity:

  - *area law* -- entropy stays small as the system grows; the problem
    decomposes along its boundary and truncating at ``chi_max`` costs almost
    nothing, so a local patch is a reasonable plan.
  - *volume law* -- entropy grows with system size; weight is spread over many
    modes, truncation error explodes, and naive local patching is hopeless.

``truncation_error`` is the discarded weight beyond bond dimension ``chi_max``,
i.e. the exact price of pretending the problem is modular.  That number is the
one worth quoting at a user: it is a measurement, not a vibe.
"""

from __future__ import annotations

import ast
import hashlib
import os
import posixpath
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

__all__ = [
    "IGNORED_DIRS",
    "CallRef",
    "Constraint",
    "CouplingMatrix",
    "EntanglementReport",
    "ModuleInfo",
    "RepoGraph",
    "RepoScanner",
    "build_coupling",
    "compare_coupling",
    "entanglement_report",
    "matrix_fingerprint",
    "participation_ratio",
    "renyi_entropy_bits",
    "schmidt_weights",
    "shannon_entropy_bits",
    "spectral_entropy_bits",
    "text_entropy_bits",
]

NOISE_FLOOR = 1e-12

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "__pycache__",
        ".venv",
        "venv",
        ".tox",
        "node_modules",
        "build",
        "dist",
        "htmlcov",
        "target",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "site-packages",
    }
)


@dataclass(frozen=True)
class EntanglementReport:
    """Measured coupling complexity of one bipartition."""

    spectral_entropy_bits: float  # S_SVD: coupling complexity across active modes
    truncation_error: float  # weight discarded beyond chi_max
    effective_rank: int  # modes above the noise floor
    is_volume_law: bool  # True when coupling overflows the bond dimension
    max_entropy_bits: float = 0.0  # log2(rank) ceiling, for context
    top_weight: float = 0.0  # weight of the dominant mode
    renyi2_entropy_bits: float = 0.0  # collision entropy -log2(sum w_i^2)
    participation_ratio: float = 0.0  # inverse purity 1 / sum(w_i^2)

    @property
    def saturation(self) -> float:
        """0.0 = rank-1 (fully disentangled), 1.0 = maximally mixed."""

        if self.max_entropy_bits <= 0.0:
            return 0.0
        return min(1.0, max(0.0, self.spectral_entropy_bits / self.max_entropy_bits))

    def as_dict(self) -> dict[str, Any]:
        return {
            "spectral_entropy_bits": round(self.spectral_entropy_bits, 6),
            "renyi2_entropy_bits": round(self.renyi2_entropy_bits, 6),
            "participation_ratio": round(self.participation_ratio, 6),
            "truncation_error": round(self.truncation_error, 6),
            "effective_rank": self.effective_rank,
            "is_volume_law": self.is_volume_law,
            "max_entropy_bits": round(self.max_entropy_bits, 6),
            "top_weight": round(self.top_weight, 6),
            "saturation": round(self.saturation, 6),
        }


def _as_matrix(coupling_matrix: Any) -> np.ndarray:
    array = np.asarray(coupling_matrix, dtype=np.float64)
    if array.ndim == 1:
        array = array.reshape(1, -1)
    if array.ndim != 2:
        raise ValueError(f"coupling matrix must be 1-D or 2-D, got shape {array.shape}")
    return array


def schmidt_weights(coupling_matrix: Any) -> np.ndarray:
    """Normalised squared singular values, noise-floor filtered."""

    array = _as_matrix(coupling_matrix)
    if array.size == 0:
        return np.zeros(0, dtype=np.float64)
    if not np.all(np.isfinite(array)):
        array = np.nan_to_num(array, nan=0.0, posinf=0.0, neginf=0.0)
    try:
        singular = np.linalg.svd(array, compute_uv=False)
    except np.linalg.LinAlgError:  # pragma: no cover - pathological input
        return np.zeros(0, dtype=np.float64)
    if singular.size == 0 or singular[0] <= 0.0:
        return np.zeros(0, dtype=np.float64)
    singular = singular[singular > max(singular[0] * 1e-10, NOISE_FLOOR)]
    weights = singular**2
    return weights / weights.sum()


def spectral_entropy_bits(coupling_matrix: Any) -> float:
    """Shannon entropy of the Schmidt spectrum, in bits."""

    weights = schmidt_weights(coupling_matrix)
    if weights.size == 0:
        return 0.0
    # max() also normalises the rank-1 case, where -sum() returns -0.0
    return float(max(0.0, -np.sum(weights * np.log2(np.maximum(weights, np.finfo(float).tiny)))))


def shannon_entropy_bits(values: Sequence[float] | Mapping[Any, float]) -> float:
    """Shannon entropy (bits) of non-negative counts or probability weights."""
    raw = list(values.values()) if isinstance(values, Mapping) else list(values)
    positives = [float(v) for v in raw if v is not None and float(v) > 0.0]
    if not positives:
        return 0.0
    total = sum(positives)
    if total <= 0.0:
        return 0.0
    probs = [v / total for v in positives]
    return float(max(0.0, -sum(p * np.log2(max(p, np.finfo(float).tiny)) for p in probs)))


def text_entropy_bits(text: str) -> float:
    """Token-level Shannon entropy (bits) — low values flag boilerplate/repetition."""
    tokens = [tok for tok in (text or "").lower().split() if tok]
    if len(tokens) <= 1:
        return 0.0
    return shannon_entropy_bits(Counter(tokens))


def renyi_entropy_bits(coupling_matrix: Any, alpha: float = 2.0) -> float:
    """Rényi entropy of order ``alpha`` over the Schmidt spectrum, in bits."""
    if alpha < 0.0:
        raise ValueError("alpha must be >= 0")
    weights = schmidt_weights(coupling_matrix)
    if weights.size == 0:
        return 0.0
    if abs(alpha - 1.0) < 1e-9:
        return float(max(0.0, -np.sum(weights * np.log2(np.maximum(weights, np.finfo(float).tiny)))))
    if np.isinf(alpha):
        return float(max(0.0, -np.log2(max(float(weights[0]), np.finfo(float).tiny))))
    summed = float(np.sum(np.power(weights, alpha)))
    if summed <= 0.0:
        return 0.0
    return float(max(0.0, np.log2(summed) / (1.0 - alpha)))


def participation_ratio(coupling_matrix: Any) -> float:
    """Effective dimension ``1 / sum(w_i^2)`` of the coupling spectrum."""
    weights = schmidt_weights(coupling_matrix)
    if weights.size == 0:
        return 0.0
    purity = float(np.sum(weights**2))
    return 0.0 if purity <= 0.0 else float(1.0 / purity)


def compare_coupling(before: EntanglementReport, after: EntanglementReport) -> dict[str, Any]:
    """Compare coupling reports before and after a change."""
    entropy_delta = after.spectral_entropy_bits - before.spectral_entropy_bits
    trunc_delta = after.truncation_error - before.truncation_error
    if before.is_volume_law and not after.is_volume_law:
        shift = "volume->area"
    elif not before.is_volume_law and after.is_volume_law:
        shift = "area->volume"
    else:
        shift = "unchanged"
    return {
        "entropy_delta_bits": round(entropy_delta, 6),
        "truncation_delta": round(trunc_delta, 6),
        "rank_delta": after.effective_rank - before.effective_rank,
        "regime_shift": shift,
        "improved": bool(trunc_delta < -1e-9 or (abs(trunc_delta) <= 1e-9 and entropy_delta < -1e-9)),
    }


def entanglement_report(
    coupling_matrix: Any,
    chi_max: int = 4,
    tau: float = 0.15,
) -> EntanglementReport:
    """Measure coupling complexity and classify the entanglement regime."""

    if chi_max < 1:
        raise ValueError("chi_max must be >= 1")
    weights = schmidt_weights(coupling_matrix)
    if weights.size == 0:
        return EntanglementReport(0.0, 0.0, 0, False)

    entropy = float(max(0.0, -np.sum(weights * np.log2(np.maximum(weights, np.finfo(float).tiny)))))
    purity = float(np.sum(weights**2))
    renyi2 = float(max(0.0, -np.log2(max(purity, np.finfo(float).tiny)))) if purity > 0.0 else 0.0
    part_ratio = float(1.0 / purity) if purity > 0.0 else 0.0
    truncation = float(np.sum(weights[chi_max:])) if weights.size > chi_max else 0.0
    effective_rank = int(np.count_nonzero(weights > 1e-3))
    max_entropy = float(np.log2(weights.size)) if weights.size > 1 else 0.0

    return EntanglementReport(
        spectral_entropy_bits=entropy,
        truncation_error=truncation,
        effective_rank=effective_rank,
        is_volume_law=bool(truncation > tau),
        max_entropy_bits=max_entropy,
        top_weight=float(weights[0]),
        renyi2_entropy_bits=renyi2,
        participation_ratio=part_ratio,
    )


def matrix_fingerprint(coupling_matrix: Any, *, digits: int = 6) -> str:
    """Stable digest of a coupling matrix, for reproducible records."""

    array = np.round(_as_matrix(coupling_matrix), digits) + 0.0  # +0.0 kills -0.0
    digest = hashlib.sha256()
    digest.update(repr(array.shape).encode("utf-8"))
    digest.update(np.ascontiguousarray(array, dtype="<f8").tobytes())
    return digest.hexdigest()


@dataclass(frozen=True)
class Constraint:
    """A named region of the repository that coupling is measured against."""

    id: str
    kind: str = "constraint"
    paths: tuple[str, ...] = ()
    entities: tuple[str, ...] = ()
    description: str = ""

    def matches(self, entity: str) -> bool:
        if entity in self.entities:
            return True
        module = entity.split("::", 1)[0].replace("\\", "/")
        for prefix in self.paths:
            clean = posixpath.normpath(prefix.replace("\\", "/").strip()).lstrip("/")
            if clean in ("", "."):
                return True
            if module == clean or module.startswith(clean + "/"):
                return True
        return False


@dataclass(frozen=True)
class CallRef:
    name: str
    qualifier: str | None = None


@dataclass
class ModuleInfo:
    path: str
    imports: tuple[str, ...] = ()
    aliases: dict[str, str] = field(default_factory=dict)
    functions: tuple[str, ...] = ()
    calls: dict[str, tuple[CallRef, ...]] = field(default_factory=dict)
    names: tuple[str, ...] = ()
    syntax_error: str | None = None


@dataclass
class RepoGraph:
    root: Path
    modules: dict[str, ModuleInfo]
    edges: dict[str, Counter[str]]
    entities: tuple[str, ...]
    truncated: bool = False

    def dependents(self, entity: str) -> Counter[str]:
        return self.edges.get(entity, Counter())

    def fan_in(self, entity: str) -> int:
        return sum(1 for src in self.edges.values() if entity in src)

    def coupling(
        self,
        constraints: Sequence[Constraint] = (),
        *,
        gates: Mapping[str, Sequence[str]] | None = None,
    ) -> CouplingMatrix:
        columns = list(constraints)
        for name, paths in (gates or {}).items():
            columns.append(
                Constraint(
                    id=f"gate:{name}",
                    kind="constraint",
                    paths=tuple(paths),
                    description="scoped verification region",
                )
            )
        if not columns:
            columns.append(
                Constraint(
                    id="constraint:all",
                    kind="constraint",
                    paths=(".",),
                    description="whole repository",
                )
            )
        return build_coupling(self, columns)


@dataclass(frozen=True)
class CouplingMatrix:
    """Rows = entities, columns = constraints, values = interaction weight."""

    matrix: np.ndarray
    rows: tuple[str, ...]
    cols: tuple[str, ...]
    meta: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.matrix.shape != (len(self.rows), len(self.cols)):
            raise ValueError(
                f"shape {self.matrix.shape} does not match "
                f"{len(self.rows)} entities x {len(self.cols)} constraints"
            )

    def report(self, chi_max: int = 4, tau: float = 0.15) -> EntanglementReport:
        return entanglement_report(self.matrix, chi_max=chi_max, tau=tau)

    def fingerprint(self) -> str:
        return matrix_fingerprint(self.matrix)

    def density(self) -> float:
        if not self.matrix.size:
            return 0.0
        return float(np.count_nonzero(self.matrix)) / float(self.matrix.size)

    def top_rows(self, constraint: str | None = None, *, k: int = 5) -> list[tuple[str, float]]:
        if not self.rows:
            return []
        if constraint is not None:
            if constraint not in self.cols:
                raise KeyError(f"unknown constraint {constraint!r}")
            column = self.matrix[:, self.cols.index(constraint)]
        else:
            column = self.matrix.sum(axis=1)
        order = np.argsort(-column, kind="stable")
        return [(self.rows[i], float(column[i])) for i in order[:k] if column[i] > 0]

    def top_cols(self, *, k: int = 5) -> list[tuple[str, float]]:
        if not self.cols:
            return []
        totals = self.matrix.sum(axis=0)
        order = np.argsort(-totals, kind="stable")
        return [(self.cols[i], float(totals[i])) for i in order[:k] if totals[i] > 0]

    def as_dict(self, chi_max: int = 4, tau: float = 0.15) -> dict[str, Any]:
        report = self.report(chi_max, tau)
        return {
            "shape": list(self.matrix.shape),
            "entities": list(self.rows),
            "constraints": list(self.cols),
            "density": round(self.density(), 6),
            "fingerprint": self.fingerprint(),
            "meta": dict(self.meta),
            "entanglement": report.as_dict(),
        }

    def summary(self, chi_max: int = 4, tau: float = 0.15) -> str:
        report = self.report(chi_max, tau)
        top = ", ".join(f"{name} ({weight:.1f})" for name, weight in self.top_rows(k=3))
        return (
            f"{len(self.rows)} entities x {len(self.cols)} constraints | "
            f"S_SVD={report.spectral_entropy_bits:.2f} bits | "
            f"trunc={report.truncation_error:.2f} | rank={report.effective_rank} | "
            f"{'VOLUME-LAW' if report.is_volume_law else 'area-law'} | top: {top or '<none>'}"
        )


def _walk_python_files(root: Path, *, max_files: int) -> tuple[list[str], bool]:
    """Bounded, symlink-free enumeration of ``root``'s Python files."""

    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            name for name in dirnames if name not in IGNORED_DIRS and not name.startswith(".")
        )
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            full = Path(dirpath) / name
            if full.is_symlink():
                continue
            try:
                found.append(full.relative_to(root).as_posix())
            except ValueError:  # pragma: no cover - os.walk stays under root
                continue
            if len(found) >= max_files:
                return found, True
    return found, False


class RepoScanner:
    """Parse a repository into a qualified import/call dependency graph."""

    def __init__(self, root: str | Path, *, max_files: int = 200, max_entities: int = 500) -> None:
        self.root = Path(root).resolve()
        self.max_files = max(1, max_files)
        self.max_entities = max(1, max_entities)

    def files(self) -> list[Path]:
        relatives, _ = _walk_python_files(self.root, max_files=self.max_files)
        return [self.root / relative for relative in relatives]

    def scan(self) -> RepoGraph:
        relatives, truncated = _walk_python_files(self.root, max_files=self.max_files)
        modules: dict[str, ModuleInfo] = {}
        dotted: dict[str, str] = {}

        for module_id in relatives:
            dotted[self._dotted(module_id)] = module_id
        for module_id in relatives:
            modules[module_id] = self._parse(self.root / module_id, module_id, dotted)

        edges: dict[str, Counter[str]] = defaultdict(Counter)
        for module_id, info in modules.items():
            for imported in info.imports:
                if imported != module_id:
                    edges[module_id][imported] += 1

        functions_by_module: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for module_id, info in modules.items():
            for entity in info.functions:
                qualified = entity.split("::", 1)[1]
                simple = qualified.split(".")[-1]
                functions_by_module[module_id].append((simple, entity))

        for module_id, info in modules.items():
            for caller, refs in info.calls.items():
                for ref in refs:
                    targets: list[str] = []
                    for simple, entity in functions_by_module.get(module_id, ()):
                        if simple == ref.name and entity != caller:
                            targets.append(entity)
                    if not targets and ref.qualifier is None:
                        for imported in info.imports:
                            for simple, entity in functions_by_module.get(imported, ()):
                                if simple == ref.name and entity != caller:
                                    targets.append(entity)
                    elif ref.qualifier is not None:
                        resolved = info.aliases.get(ref.qualifier)
                        if resolved:
                            for simple, entity in functions_by_module.get(resolved, ()):
                                if simple == ref.name and entity != caller:
                                    targets.append(entity)
                    for target in dict.fromkeys(targets):
                        edges[caller][target] += 1

        entities = self._select_entities(modules, edges)
        return RepoGraph(
            root=self.root,
            modules=modules,
            edges={key: value for key, value in edges.items()},
            entities=entities,
            truncated=truncated,
        )

    @staticmethod
    def _dotted(module_id: str) -> str:
        stem = module_id[:-3] if module_id.endswith(".py") else module_id
        if stem.endswith("/__init__"):
            stem = stem[: -len("/__init__")]
        return stem.replace("/", ".")

    def _parse(self, path: Path, module_id: str, dotted: Mapping[str, str]) -> ModuleInfo:
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError) as exc:
            return ModuleInfo(path=module_id, syntax_error=f"{type(exc).__name__}: {exc}")

        imports: set[str] = set()
        aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    resolved = self._resolve(alias.name, dotted)
                    if resolved:
                        imports.add(resolved)
                        aliases[alias.asname or alias.name.split(".")[-1]] = resolved
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    package = module_id.split("/")[:-1]
                    keep = max(0, len(package) - (node.level - 1))
                    prefix = ".".join(package[:keep])
                    base = f"{prefix}.{base}" if prefix and base else prefix or base
                for alias in node.names:
                    candidate = f"{base}.{alias.name}" if base else alias.name
                    resolved = self._resolve(candidate, dotted) or self._resolve(base, dotted)
                    if resolved:
                        imports.add(resolved)
                        aliases[alias.asname or alias.name] = resolved

        functions: list[str] = []
        calls: dict[str, tuple[CallRef, ...]] = {}
        top_names: list[str] = []

        def visit(node: ast.AST, prefix: str) -> None:
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    qualified = f"{prefix}{child.name}"
                    entity = f"{module_id}::{qualified}"
                    functions.append(entity)
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        refs: list[CallRef] = []
                        for inner in ast.walk(child):
                            if isinstance(inner, ast.Call):
                                target = inner.func
                                if isinstance(target, ast.Name):
                                    refs.append(CallRef(target.id))
                                elif isinstance(target, ast.Attribute):
                                    qualifier = (
                                        target.value.id if isinstance(target.value, ast.Name) else None
                                    )
                                    refs.append(CallRef(target.attr, qualifier))
                        calls[entity] = tuple(refs)
                    visit(child, f"{qualified}.")
                elif isinstance(child, (ast.Assign, ast.AnnAssign)):
                    for target in getattr(child, "targets", [getattr(child, "target", None)]):
                        if isinstance(target, ast.Name):
                            top_names.append(target.id)

        visit(tree, "")
        return ModuleInfo(
            path=module_id,
            imports=tuple(sorted(imports)),
            aliases=aliases,
            functions=tuple(functions),
            calls=calls,
            names=tuple(sorted(set(top_names))),
        )

    @staticmethod
    def _resolve(candidate: str, dotted: Mapping[str, str]) -> str | None:
        if candidate in dotted:
            return dotted[candidate]
        parts = candidate.split(".")
        while len(parts) > 1:
            parts.pop()
            probe = ".".join(parts)
            if probe in dotted:
                return dotted[probe]
        return None

    def _select_entities(
        self, modules: Mapping[str, ModuleInfo], edges: Mapping[str, Counter[str]]
    ) -> tuple[str, ...]:
        scored: list[tuple[int, str]] = [(0, module_id) for module_id in modules]
        for info in modules.values():
            for function in info.functions:
                inbound = sum(1 for src in edges.values() if function in src)
                scored.append((inbound, function))
        scored.sort(key=lambda item: (-item[0], item[1]))
        chosen = [name for _, name in scored[: self.max_entities]]
        return tuple(sorted(chosen))


def build_coupling(graph: RepoGraph, constraints: Sequence[Constraint]) -> CouplingMatrix:
    """Project the dependency graph onto the constraint columns."""

    rows = graph.entities
    cols = [constraint.id for constraint in constraints]
    matrix = np.zeros((len(rows), len(cols)), dtype=np.float64)
    scopes: list[set[str]] = []
    for constraint in constraints:
        scopes.append({entity for entity in rows if constraint.matches(entity)})

    for column, scope in enumerate(scopes):
        if not scope:
            continue
        for index, entity in enumerate(rows):
            inbound = float(
                sum(
                    counter.get(entity, 0)
                    for source, counter in graph.edges.items()
                    if source in scope and source != entity
                )
            )
            if entity in scope:
                outbound = float(
                    sum(
                        count
                        for target, count in graph.edges.get(entity, Counter()).items()
                        if target in scope and target != entity
                    )
                )
                matrix[index, column] = 1.0 + inbound + outbound
            else:
                matrix[index, column] = inbound

    meta = {
        "root": str(graph.root),
        "files": len(graph.modules),
        "entities": len(rows),
        "dependencies": sum(len(counter) for counter in graph.edges.values()),
        "dependency_weight": int(sum(sum(counter.values()) for counter in graph.edges.values())),
        "truncated": graph.truncated,
        "syntax_errors": sorted(
            module.path for module in graph.modules.values() if module.syntax_error is not None
        ),
    }
    return CouplingMatrix(matrix=matrix, rows=tuple(rows), cols=tuple(cols), meta=meta)
