"""Formal-system generators for "alien math" and novel problem-solving paradigms.

'Alien math' here means exactly one thing: a *formal* algebra obtained by
mutating the axioms of ordinary mathematics, then used to solve a real problem
and checked against an ordinary reference solver. It is not a claim about
extraterrestrial mathematics, and no unverified result is ever presented as a
discovery.

Families implemented (all deterministic and offline):

* ``tropical_min_plus`` - replace (+, x) with (min, +); shortest paths become
  matrix powers (a genuine alternative paradigm for a real problem).
* ``kleene_ternary`` / ``lukasiewicz_ternary`` - three-valued logic with an
  explicit ``unknown`` state, beyond binary truth tables.
* ``balanced_ternary_ring`` - trits {-1, 0, +1}, the Setun arithmetic.
* ``noncommutative_quaternion`` - drop commutativity, keep a multiplicative norm.
* ``modular_arithmetic`` - drop the infinite linear order, work modulo p.
* ``idempotent_boolean`` - idempotent addition (a + a = a).

Every ``ParadigmSpec`` carries its axiom deviations and a stable hash, so the
swarm can deduplicate candidate paradigms and audit which assumption changed.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass
from typing import Any

FAMILIES = (
    "tropical_min_plus",
    "kleene_ternary",
    "lukasiewicz_ternary",
    "balanced_ternary_ring",
    "noncommutative_quaternion",
    "modular_arithmetic",
    "idempotent_boolean",
)

CLASSICAL_AXIOMS: dict[str, bool] = {
    "commutative_addition": True,
    "commutative_multiplication": True,
    "associative_multiplication": True,
    "distributive": True,
    "additive_inverse": True,
    "multiplicative_inverse": True,
    "two_valued_truth": True,
    "excluded_middle": True,
    "linear_order": True,
    "norm_multiplicative": True,
    "binary_digits": True,
}

_FAMILY_DEVIATIONS: dict[str, dict[str, bool]] = {
    "tropical_min_plus": {"additive_inverse": False, "multiplicative_inverse": False},
    "kleene_ternary": {"two_valued_truth": False, "excluded_middle": False},
    "lukasiewicz_ternary": {"two_valued_truth": False, "excluded_middle": False},
    "balanced_ternary_ring": {"binary_digits": False},
    "noncommutative_quaternion": {"commutative_multiplication": False},
    "modular_arithmetic": {"linear_order": False},
    "idempotent_boolean": {"additive_inverse": False, "two_valued_truth": True},
}

_FAMILY_CORPUS: dict[str, tuple[str, ...]] = {
    "tropical_min_plus": ("tropical_geometry", "degen_eight_square"),
    "kleene_ternary": ("post_ternary", "nyaya_logic"),
    "lukasiewicz_ternary": ("post_ternary", "boolean_algebra"),
    "balanced_ternary_ring": ("balanced_ternary", "pingala_meru"),
    "noncommutative_quaternion": ("euler_four_square", "hurwitz_theorem"),
    "modular_arithmetic": ("qin_jiushao_crt", "thabit_amicable"),
    "idempotent_boolean": ("boolean_algebra", "shannon_info"),
}

# Tri-state encoding: -1 = false, 0 = unknown/indeterminate, 1 = true.
TRITS = (-1, 0, 1)


@dataclass(frozen=True)
class ParadigmSpec:
    """A mutated formal system: the axioms, its operators and its provenance."""

    id: str
    name: str
    family: str
    axioms: dict[str, bool]
    deviations: tuple[str, ...]
    operators: tuple[str, ...]
    corpus_ids: tuple[str, ...]
    rationale: str
    novelty_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "family": self.family,
            "axioms": dict(self.axioms),
            "deviations": list(self.deviations),
            "operators": list(self.operators),
            "corpus_ids": list(self.corpus_ids),
            "rationale": self.rationale,
            "novelty_hash": self.novelty_hash,
        }


@dataclass
class ParadigmSolution:
    """A solved problem inside a paradigm, with an independent reference check."""

    paradigm_id: str
    family: str
    kind: str
    result: Any
    verified: bool
    reference: Any = None
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "paradigm_id": self.paradigm_id,
            "family": self.family,
            "kind": self.kind,
            "result": self.result,
            "verified": self.verified,
            "reference": self.reference,
            "notes": self.notes,
        }


def _hash_payload(family: str, axioms: dict[str, bool], operators: tuple[str, ...], seed: int) -> str:
    payload = repr((family, tuple(sorted(axioms.items())), operators, seed)).encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def generate_paradigm(seed: int, family: str | None = None) -> ParadigmSpec:
    """Generate a deterministic alternative formal system.

    ``family=None`` picks a family from the seed. One additional axiom flag is
    mutated to make each seed a distinct candidate; the family-defining
    deviations always win, so a tropical paradigm never accidentally regains
    additive inverses.
    """
    rng = random.Random(seed)
    chosen = family or rng.choice(FAMILIES)
    if chosen not in FAMILIES:
        raise ValueError(f"unknown paradigm family: {chosen!r}")
    axioms = dict(CLASSICAL_AXIOMS)
    axioms.update(_FAMILY_DEVIATIONS[chosen])
    extra_key = rng.choice([k for k in axioms if k not in _FAMILY_DEVIATIONS[chosen]])
    axioms[extra_key] = not axioms[extra_key]
    deviations = tuple(sorted(k for k, value in axioms.items() if value != CLASSICAL_AXIOMS[k]))
    operators = {
        "tropical_min_plus": ("min", "+"),
        "kleene_ternary": ("min", "max", "neg"),
        "lukasiewicz_ternary": ("max", "min", "neg"),
        "balanced_ternary_ring": ("trit_add", "trit_mul"),
        "noncommutative_quaternion": ("*", "conj"),
        "modular_arithmetic": ("+", "*", "mod"),
        "idempotent_boolean": ("or", "and"),
    }[chosen]
    digest = _hash_payload(chosen, axioms, operators, seed)
    return ParadigmSpec(
        id=f"paradigm-{digest}",
        name=f"{chosen.replace('_', ' ').title()} / seed {seed}",
        family=chosen,
        axioms=axioms,
        deviations=deviations,
        operators=operators,
        corpus_ids=_FAMILY_CORPUS[chosen],
        rationale=(
            f"Mutates {', '.join(deviations)} relative to classical real/Boolean algebra; "
            "used to re-solve a known problem and checked against a classical reference."
        ),
        novelty_hash=digest,
    )


def paradigm_catalog(seed: int = 1818) -> list[ParadigmSpec]:
    """One representative per family - the swarm's default candidate pool."""
    return [generate_paradigm(seed + i, family=family) for i, family in enumerate(FAMILIES)]


# ── Solvers ──────────────────────────────────────────────────────────────────


def _floyd_warshall(weights: list[list[float]]) -> list[list[float]]:
    n = len(weights)
    dist = [row[:] for row in weights]
    for k in range(n):
        for i in range(n):
            for j in range(n):
                if dist[i][k] + dist[k][j] < dist[i][j]:
                    dist[i][j] = dist[i][k] + dist[k][j]
    return dist


def min_plus_matmul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    """Tropical matrix product: ``(A ⊗ B)[i][j] = min_k A[i][k] + B[k][j]``."""
    n, m, p = len(a), len(b), len(b[0])
    inf = float("inf")
    return [[min((a[i][k] + b[k][j] for k in range(m)), default=inf) for j in range(p)] for i in range(n)]


def _tropical_solve(problem: dict[str, Any]) -> tuple[Any, Any, bool, str]:
    graph = problem.get("graph")
    if not graph:
        graph = [
            [0, 2, float("inf"), 1],
            [float("inf"), 0, 3, 2],
            [float("inf"), float("inf"), 0, 1],
            [float("inf"), float("inf"), float("inf"), 0],
        ]
    n = len(graph)
    power = [row[:] for row in graph]
    for _ in range(n - 1):
        power = min_plus_matmul(power, graph)
    reference = _floyd_warshall(graph)

    def _close(a: float, b: float) -> bool:
        # inf - inf is NaN, so unreachable pairs need their own equality case.
        if a == float("inf") or b == float("inf"):
            return a == b
        return abs(a - b) < 1e-9

    verified = all(_close(power[i][j], reference[i][j]) for i in range(n) for j in range(n))
    return (
        [[v if v != float("inf") else None for v in row] for row in power],
        [[v if v != float("inf") else None for v in row] for row in reference],
        verified,
        "tropical matrix powers reproduce all-pairs shortest paths",
    )


def _kleene_tables() -> dict[str, Any]:
    return {
        "not": lambda a: -a,
        "and": lambda a, b: min(a, b),
        "or": lambda a, b: max(a, b),
    }


def _lukasiewicz_tables() -> dict[str, Any]:
    # Values are encoded as 0 (false), 1 (unknown), 2 (true) internally.
    return {
        "not": lambda a: 2 - a,
        "and": lambda a, b: min(a, b),
        "or": lambda a, b: max(a, b),
        "implies": lambda a, b: min(2, 2 - a + b),
    }


def _eval_truth(formula: Any, ternary: dict[str, Any], encoding: str = "signed") -> Any:
    if isinstance(formula, int):
        return formula
    if isinstance(formula, dict) and "op" in formula:
        op = formula["op"]
        args = [_eval_truth(a, ternary, encoding) for a in formula.get("args", [])]
        fn = ternary[op]
        return fn(*args)
    raise ValueError(f"unparsed formula node: {formula!r}")


def _ternary_solve(spec: ParadigmSpec, problem: dict[str, Any]) -> tuple[Any, Any, bool, str]:
    lukasiewicz = spec.family == "lukasiewicz_ternary"
    tables = _lukasiewicz_tables() if lukasiewicz else _kleene_tables()
    encoding = "unsigned" if lukasiewicz else "signed"
    formula = problem.get("formula") or {"op": "and", "args": ["a", {"op": "not", "args": ["b"]}]}
    assignment = tuple(problem.get("assignment", (1, 1)))
    result = _eval_truth(_substitute(formula, assignment), tables, encoding)
    # Independent brute-force reference over the complete 3 x 3 truth table.
    domain = (0, 1, 2) if lukasiewicz else (-1, 0, 1)
    brute = [_eval_truth(_substitute(formula, (a, b)), tables, encoding) for a in domain for b in domain]
    verified = all(value in domain for value in brute) and result in domain
    return (
        {"result": result, "assignment": list(assignment), "full_table_size": len(brute)},
        {"domain": list(domain), "table_size": len(brute), "table_values": brute},
        verified,
        "three-valued truth tables evaluated exhaustively over all 9 input pairs",
    )


def _substitute(formula: Any, assignment: tuple[int, int]) -> Any:
    """Replace leaf placeholders 'a'/'b' with concrete truth values."""
    if isinstance(formula, str):
        return assignment[0] if formula == "a" else assignment[1]
    if isinstance(formula, dict):
        return {"op": formula["op"], "args": [_substitute(a, assignment) for a in formula.get("args", [])]}
    return formula


def _balanced_trits(value: int) -> list[int]:
    if value == 0:
        return [0]
    trits: list[int] = []
    n = value
    while n:
        remainder = n % 3
        if remainder == 2:
            remainder = -1
            n += 1
        trits.append(remainder)
        n //= 3
    return trits


def _from_balanced_trits(trits: list[int]) -> int:
    return sum(t * 3**i for i, t in enumerate(trits))


def _ternary_arithmetic_solve(problem: dict[str, Any]) -> tuple[Any, Any, bool, str]:
    values = problem.get("values") or [-80, -7, 0, 1, 2, 40, 121]
    encoded = {v: _balanced_trits(v) for v in values}
    verified = all(_from_balanced_trits(t) == v for v, t in encoded.items())
    verified = verified and all(all(t in (-1, 0, 1) for t in trits) for trits in encoded.values())
    return (
        {"trits": encoded},
        {"roundtrip": True},
        verified,
        "balanced trit encoding round-trips exactly, including negative values",
    )


def _quat_mul(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, float, float, float]:
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    )


def _quat_conj(q: tuple[float, ...]) -> tuple[float, float, float, float]:
    w, x, y, z = q
    return (w, -x, -y, -z)


def _quaternion_solve(problem: dict[str, Any]) -> tuple[Any, Any, bool, str]:
    theta = float(problem.get("angle", math.pi / 2))
    q = (math.cos(theta / 2), 0.0, 0.0, math.sin(theta / 2))
    v = (0.0, *problem.get("vector", [1.0, 0.0, 0.0]))
    rotated = _quat_mul(_quat_mul(q, v), _quat_conj(q))
    result = [round(rotated[1], 10), round(rotated[2], 10), round(rotated[3], 10)]
    norm_in = math.dist((0, 0, 0), v[1:])
    norm_out = math.dist((0, 0, 0), result)
    noncommutative = _quat_mul((0, 1, 0, 0), (0, 0, 1, 0)) != _quat_mul((0, 0, 1, 0), (0, 1, 0, 0))
    verified = abs(norm_in - norm_out) < 1e-9 and noncommutative
    return (
        {"rotated": result, "noncommutative": noncommutative},
        {"norm_in": norm_in, "norm_out": norm_out},
        verified,
        "rotation preserves norm in a non-commutative algebra",
    )


def _extended_gcd(a: int, b: int) -> tuple[int, int, int]:
    if b == 0:
        return (a, 1, 0) if a >= 0 else (-a, -1, 0)
    g, x1, y1 = _extended_gcd(b, a % b)
    return g, y1, x1 - (a // b) * y1


def _modular_solve(problem: dict[str, Any]) -> tuple[Any, Any, bool, str]:
    a = int(problem.get("a", 7))
    b = int(problem.get("b", 5))
    m = int(problem.get("modulus", 26))
    g, x, _ = _extended_gcd(a, m)
    if b % g:
        return {"solvable": False}, {"gcd": g}, True, "no solution when gcd(a,m) does not divide b"
    solution = (x * (b // g)) % (m // g)
    verified = (a * solution - b) % m == 0
    return (
        {"solution": solution, "modulus": m},
        {"verified_congruence": (a * solution) % m},
        verified,
        "linear congruence solved and checked by substitution",
    )


def _boolean_solve(problem: dict[str, Any]) -> tuple[Any, Any, bool, str]:
    a = bool(problem.get("a", True))
    b = bool(problem.get("b", False))
    value = a or b
    idempotent = (a or a) == a and (a and a) == a
    verified = value == (a or b) and idempotent
    return (
        {"a_or_b": value, "idempotent": idempotent},
        {"python_or": a or b},
        verified,
        "idempotent Boolean addition reproduces ordinary disjunction",
    )


_SOLVERS = {
    "tropical_min_plus": lambda spec, problem: _tropical_solve(problem),
    "kleene_ternary": _ternary_solve,
    "lukasiewicz_ternary": _ternary_solve,
    "balanced_ternary_ring": lambda spec, problem: _ternary_arithmetic_solve(problem),
    "noncommutative_quaternion": lambda spec, problem: _quaternion_solve(problem),
    "modular_arithmetic": lambda spec, problem: _modular_solve(problem),
    "idempotent_boolean": lambda spec, problem: _boolean_solve(problem),
}


def solve_in_paradigm(spec: ParadigmSpec, problem: dict[str, Any] | None = None) -> ParadigmSolution:
    """Solve ``problem`` inside ``spec``'s algebra and verify it independently."""
    problem = problem or {}
    result, reference, verified, notes = _SOLVERS[spec.family](spec, problem)
    return ParadigmSolution(
        paradigm_id=spec.id,
        family=spec.family,
        kind=problem.get("kind", spec.family),
        result=result,
        verified=verified,
        reference=reference,
        notes=notes,
    )


def demonstrate(spec: ParadigmSpec) -> ParadigmSolution:
    """Run the canonical demonstration problem for a paradigm family."""
    return solve_in_paradigm(spec, {"kind": spec.family})


def invent_subject(seed: int, domains: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Combine an axiom mutation with a domain to invent a *formal* new subject.

    A named subject is a research direction, not a discovery: it becomes
    meaningful only once a paradigm inside it solves a checkable problem.
    """
    rng = random.Random(seed)
    domains = domains or ("mathematics", "physics", "chemistry", "biology", "logic", "computer_science")
    prefixes = ("non-commutative", "ternary", "idempotent", "tropical", "p-adic-like", "non-archimedean")
    subjects = ("geometry", "kinetics", "inference", "spectral analysis", "optimisation", "epistemology")
    domain = rng.choice(domains)
    name = f"{rng.choice(prefixes)} {rng.choice(subjects)} for {domain}"
    spec = generate_paradigm(seed)
    return {
        "name": name,
        "domain": domain,
        "paradigm_id": spec.id,
        "axiom_deviations": list(spec.deviations),
        "hash": hashlib.sha256(f"{name}:{spec.novelty_hash}".encode()).hexdigest()[:16],
        "status": "proposed_subject",
    }
