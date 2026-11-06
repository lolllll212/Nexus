"""Exact algebraic identities used as *verified* discovery primitives.

Many historical identities are composition laws for a norm. Rather than hard-code
an error-prone 64-term expansion of Degen's 1818 eight-square identity, we derive
the bilinear forms from the Cayley-Dickson doubling construction and verify them
with exact integer arithmetic. This gives:

* Brahmagupta-Fibonacci (2 squares, complex numbers, 628 CE)
* Euler's four-square identity (quaternions, 1748)
* Degen's eight-square identity (octonions, 1818) - one example among many
* Hurwitz's 1/2/4/8 bound: the same construction fails at 16 dimensions

Also checked: Sophie Germain's quartic factorisation and Lagrange's identity.
None of this resolves P vs NP or ETH. These are *testbeds*: a candidate
paradigm must at least reproduce a known exact result before it is allowed to
make a new claim. See ``complexity.py`` for the honest assessment rules.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass, field
from typing import Any

COMPOSITION_DIMENSIONS = (1, 2, 4, 8)
MAX_COMPOSITION_LEVEL = 3  # 2**3 = 8, the Hurwitz ceiling


@dataclass(frozen=True)
class IdentitySpec:
    id: str
    name: str
    corpus_id: str
    kind: str
    dimension: int = 0
    note: str = ""


@dataclass
class IdentityCheckResult:
    """Outcome of exact integer verification of one identity."""

    identity_id: str
    passed: bool
    samples: int
    dimension: int = 0
    details: str = ""
    counterexample: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "identity_id": self.identity_id,
            "passed": self.passed,
            "samples": self.samples,
            "dimension": self.dimension,
            "details": self.details,
            "counterexample": self.counterexample,
        }


# ── Cayley-Dickson algebra ───────────────────────────────────────────────────


def _conj(level: int, value: tuple[int, ...]) -> tuple[int, ...]:
    """Conjugate in the algebra of dimension 2**level."""
    if level == 0:
        return value
    half = 2 ** (level - 1)
    head = _conj(level - 1, value[:half])
    tail = tuple(-x for x in value[half:])
    return (*head, *tail)


def _mul(level: int, a: tuple[int, ...], b: tuple[int, ...]) -> tuple[int, ...]:
    """Cayley-Dickson product: ``(a,b)(c,d) = (ac - d b*, a* d + c b)``.

    The order of the two factors in ``d b*`` matters from the quaternion level
    up: getting it backwards silently breaks norm multiplicativity at dimension
    8, which is exactly why Degen's identity must be derived, not transcribed.
    """
    if level == 0:
        return (a[0] * b[0],)
    half = 2 ** (level - 1)
    a1, a2, b1, b2 = a[:half], a[half:], b[:half], b[half:]
    left = _mul(level - 1, a1, b1)
    right = _mul(level - 1, b2, _conj(level - 1, a2))
    first = tuple(x - y for x, y in zip(left, right))
    third = _mul(level - 1, _conj(level - 1, a1), b2)
    fourth = _mul(level - 1, b1, a2)
    second = tuple(x + y for x, y in zip(third, fourth))
    return (*first, *second)


def _norm(value: tuple[int, ...]) -> int:
    return sum(x * x for x in value)


def bilinear_forms(level: int) -> list[list[tuple[int, int, int]]]:
    """Return the exact integer bilinear form for each output coordinate.

    Entry ``(i, j, coefficient)`` in ``forms[k]`` contributes
    ``coefficient * x[i] * y[j]`` to the k-th coordinate of the product.
    Derived from the multiplication table of the algebra, so Degen's 64-term
    identity is generated rather than transcribed.
    """
    dim = 2**level
    forms: list[list[tuple[int, int, int]]] = [[] for _ in range(dim)]
    for i in range(dim):
        ei = tuple(1 if k == i else 0 for k in range(dim))
        for j in range(dim):
            ej = tuple(1 if k == j else 0 for k in range(dim))
            product = _mul(level, ei, ej)
            for k, coefficient in enumerate(product):
                if coefficient:
                    forms[k].append((i, j, coefficient))
    return forms


def compose(level: int, x: tuple[int, ...], y: tuple[int, ...]) -> tuple[int, ...]:
    """Evaluate the derived bilinear composition law on two integer vectors."""
    dim = 2**level
    if len(x) != dim or len(y) != dim:
        raise ValueError(f"expected vectors of length {dim}")
    return tuple(sum(c * x[i] * y[j] for i, j, c in form) for form in bilinear_forms(level))


def _check_composition(level: int, samples: int, seed: int) -> IdentityCheckResult:
    dim = 2**level
    spec_id = {1: "brahmagupta_two_square", 2: "euler_four_square", 3: "degen_eight_square"}.get(
        dim, f"cayley_dickson_{dim}"
    )
    rng = random.Random(seed)
    forms = bilinear_forms(level)
    for n in range(samples):
        x = tuple(rng.randint(-12, 12) for _ in range(dim))
        y = tuple(rng.randint(-12, 12) for _ in range(dim))
        product = tuple(sum(c * x[i] * y[j] for i, j, c in form) for form in forms)
        lhs = _norm(product)
        rhs = _norm(x) * _norm(y)
        if lhs != rhs:
            return IdentityCheckResult(
                identity_id=spec_id,
                passed=False,
                samples=n + 1,
                dimension=dim,
                details="norm(product) != norm(x)*norm(y)",
                counterexample={"x": x, "y": y, "lhs": lhs, "rhs": rhs},
            )
    return IdentityCheckResult(
        identity_id=spec_id,
        passed=True,
        samples=samples,
        dimension=dim,
        details=f"norm multiplicativity holds at dimension {dim} (exact integers)",
    )


def _check_sophie_germain(samples: int, seed: int) -> IdentityCheckResult:
    rng = random.Random(seed)
    for n in range(samples):
        a, b = rng.randint(-30, 30), rng.randint(-30, 30)
        lhs = a**4 + 4 * b**4
        rhs = (a * a - 2 * a * b + 2 * b * b) * (a * a + 2 * a * b + 2 * b * b)
        if lhs != rhs:
            return IdentityCheckResult(
                "sophie_germain",
                False,
                n + 1,
                details="quartic factorisation mismatch",
                counterexample={"a": a, "b": b, "lhs": lhs, "rhs": rhs},
            )
    return IdentityCheckResult("sophie_germain", True, samples, details="a^4+4b^4 factorisation verified")


def _check_lagrange(samples: int, seed: int) -> IdentityCheckResult:
    rng = random.Random(seed)
    for n in range(samples):
        dim = rng.randint(2, 8)
        a = [rng.randint(-9, 9) for _ in range(dim)]
        b = [rng.randint(-9, 9) for _ in range(dim)]
        dot = sum(x * y for x, y in zip(a, b))
        lhs = sum(x * x for x in a) * sum(x * x for x in b) - dot * dot
        rhs = sum((a[i] * b[j] - a[j] * b[i]) ** 2 for i in range(dim) for j in range(i + 1, dim))
        if lhs != rhs:
            return IdentityCheckResult(
                "lagrange",
                False,
                n + 1,
                details="Binet-Cauchy identity mismatch",
                counterexample={"a": a, "b": b, "lhs": lhs, "rhs": rhs},
            )
    return IdentityCheckResult("lagrange", True, samples, details="sum-of-minors identity verified")


def identity_catalog() -> list[IdentitySpec]:
    """All machine-checkable identities in the corpus, with provenance."""
    return [
        IdentitySpec(
            "brahmagupta_two_square",
            "Brahmagupta-Fibonacci two-square identity",
            "brahmagupta_identity",
            "composition",
            2,
            "complex norm; 628 CE and 1225 CE",
        ),
        IdentitySpec(
            "euler_four_square",
            "Euler's four-square identity",
            "euler_four_square",
            "composition",
            4,
            "quaternion norm; 1748",
        ),
        IdentitySpec(
            "degen_eight_square",
            "Degen's 1818 eight-square identity",
            "degen_eight_square",
            "composition",
            8,
            "octonion norm; 1818",
        ),
        IdentitySpec(
            "sophie_germain",
            "Sophie Germain quartic factorisation",
            "sophie_germain_identity",
            "factorisation",
            0,
            "a^4 + 4b^4",
        ),
        IdentitySpec(
            "lagrange",
            "Lagrange / Binet-Cauchy identity",
            "lagrange_identity",
            "inner_product",
            0,
            "Cauchy-Schwarz defect",
        ),
        IdentitySpec(
            "hurwitz_bound",
            "Hurwitz 1-2-4-8 composition bound",
            "hurwitz_theorem",
            "bound",
            8,
            "no 16-square composition identity",
        ),
    ]


def verify_identity(identity_id: str, samples: int = 24, seed: int = 1818) -> IdentityCheckResult:
    """Verify one identity with exact integer arithmetic (no floats, no LLM)."""
    if samples < 1:
        raise ValueError("samples must be >= 1")
    levels = {
        "brahmagupta_two_square": 1,
        "euler_four_square": 2,
        "degen_eight_square": 3,
    }
    if identity_id in levels:
        return _check_composition(levels[identity_id], samples, seed)
    if identity_id == "sophie_germain":
        return _check_sophie_germain(samples, seed)
    if identity_id == "lagrange":
        return _check_lagrange(samples, seed)
    if identity_id == "hurwitz_bound":
        return hurwitz_bound_probe(samples=samples, seed=seed)
    raise KeyError(f"unknown identity: {identity_id}")


def verify_catalog(samples: int = 12, seed: int = 1818) -> dict[str, IdentityCheckResult]:
    """Verify every catalogue entry; used as a discovery-swarm sanity gate."""
    return {spec.id: verify_identity(spec.id, samples=samples, seed=seed) for spec in identity_catalog()}


def hurwitz_bound_probe(samples: int = 8, seed: int = 1818) -> IdentityCheckResult:
    """Show that norm multiplicativity holds for 1/2/4/8 and fails at 16.

    This is an honest, reproducible demonstration of why the historical chain
    of composition identities stops with Degen's eight-square identity.
    """
    rng = random.Random(seed)
    for level in range(MAX_COMPOSITION_LEVEL + 1):
        check = _check_composition(level, samples, seed + level)
        if not check.passed:
            return IdentityCheckResult(
                "hurwitz_bound",
                False,
                check.samples,
                dimension=2**level,
                details=f"unexpected failure at dimension {2**level}",
                counterexample=check.counterexample,
            )
    dim = 16
    forms = bilinear_forms(4)
    for n in range(samples):
        x = tuple(rng.randint(-6, 6) for _ in range(dim))
        y = tuple(rng.randint(-6, 6) for _ in range(dim))
        product = tuple(sum(c * x[i] * y[j] for i, j, c in form) for form in forms)
        lhs, rhs = _norm(product), _norm(x) * _norm(y)
        if lhs != rhs:
            return IdentityCheckResult(
                "hurwitz_bound",
                True,
                n + 1,
                dimension=dim,
                details="norm multiplicativity holds for 1/2/4/8 and fails at 16 as Hurwitz predicts",
                counterexample={"dimension": dim, "lhs": lhs, "rhs": rhs, "defect": lhs - rhs},
            )
    return IdentityCheckResult(
        "hurwitz_bound",
        False,
        samples,
        dimension=dim,
        details="no 16-dimensional counterexample found in this seed; try another seed",
    )


def identity_fingerprint(identity_id: str) -> str:
    """Stable hash of the derived bilinear form (or the identity name)."""
    level = {"brahmagupta_two_square": 1, "euler_four_square": 2, "degen_eight_square": 3}.get(identity_id)
    payload = repr(bilinear_forms(level)) if level is not None else identity_id
    return hashlib.sha256(payload.encode()).hexdigest()[:16]
