"""Discharge arithmetic proof obligations with an SMT solver.

``trust_certificate`` reserves an ``smt`` validator and a ``div_by_zero``
obligation class, but nothing ever implemented them, so that half of the gate
was decoration: the trusted-validator set advertised a prover that did not
exist.  This module is the implementation.  It turns a Python source file into
solver queries and reports only what it can actually prove.

Why a solver instead of a lint rule
-----------------------------------
A pattern match can spot ``a / b``; it cannot tell you whether ``b`` is
guaranteed nonzero by the guards on the path that reaches it.  That question is
a satisfiability query, and the answer is worth having: "the divisor cannot be
zero under these three guards" is a proof, and "here is a concrete input where
it *is* zero" is a counterexample you can act on.

The honesty rule, and why ``sat`` is not ``REFUTED``
---------------------------------------------------
The prover says PROVED only when the solver returns ``unsat`` for
``guards and divisor == 0`` - it has proved no modelled path divides by zero.
Anything it cannot model (calls, attributes, comprehensions, unusual operators)
leaves the obligation UNKNOWN rather than assuming safety, because a prover
that guesses is worse than no prover.

A *satisfiable* zero divisor is deliberately reported as UNKNOWN with the
counterexample attached, not REFUTED.  ``def mean(xs): return sum(xs) / len(xs)``
has a reachable division by zero and is still correct code when the caller
guarantees a non-empty list; the module cannot see the caller.  Calling that
REFUTED would make the gate cry wolf on ordinary code and train everyone to
ignore it.  The counterexample is the useful output, so it is returned as
evidence and the human or the model decides.

Bounded by construction
-----------------------
Functions, queries and solver time are all capped, and every failure mode
(missing z3, timeout, unsupported syntax) degrades to UNKNOWN.  Nothing here
can hang the ReAct loop or turn an unmodelled path into a passing verdict.
"""

from __future__ import annotations

import ast
import math
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from nexus.domain.value_objects.trust_certificate import Obligation, Verdict

try:  # pragma: no cover - the split is covered by monkeypatching in tests
    import z3
except Exception:  # pragma: no cover - a broken install must not break import
    z3 = None  # type: ignore[assignment]

__all__ = [
    "ArithmeticFinding",
    "SMT_AVAILABLE",
    "SmtReport",
    "obligations_from",
    "prove_source",
]

SMT_AVAILABLE = z3 is not None

#: Per-query solver timeout.  Small functions finish in microseconds; the
#: timeout exists so a pathological expression cannot stall a tool call.
DEFAULT_TIMEOUT_MS = 1_500
#: Caps that bound the work a single file can cause.
DEFAULT_MAX_FUNCTIONS = 40
DEFAULT_MAX_QUERIES = 80

#: Operators whose right-hand side can raise ``ZeroDivisionError``.
_DIVISION_OPS = (ast.Div, ast.FloorDiv, ast.Mod)

#: Statement kinds whose bodies must not be walked generically: a nested scope
#: has its own arguments, so the outer environment does not apply to it.
_SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)

#: Statements that stop the current path.
_EXIT_NODES = (ast.Return, ast.Raise, ast.Break, ast.Continue)


@dataclass(frozen=True)
class ArithmeticFinding:
    """One discharged (or undischargeable) arithmetic obligation."""

    kind: str
    subject: str
    status: Verdict
    detail: str
    counterexample: tuple[tuple[str, str], ...] = ()

    @property
    def proved(self) -> bool:
        return self.status is Verdict.PROVED

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "subject": self.subject,
            "status": self.status.value,
            "detail": self.detail,
            "counterexample": dict(self.counterexample),
        }


@dataclass(frozen=True)
class SmtReport:
    """Everything the prover learned about one file."""

    path: str
    findings: tuple[ArithmeticFinding, ...] = ()
    functions: tuple[str, ...] = ()
    queries: int = 0
    elapsed_ms: float = 0.0
    available: bool = True
    note: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def proved(self) -> tuple[ArithmeticFinding, ...]:
        return tuple(item for item in self.findings if item.proved)

    @property
    def unproved(self) -> tuple[ArithmeticFinding, ...]:
        return tuple(item for item in self.findings if not item.proved)

    @property
    def clean(self) -> bool:
        """True when there was nothing to prove *or* everything was proved."""

        return not self.unproved

    @property
    def by_kind(self) -> dict[str, dict[str, int]]:
        counts: dict[str, dict[str, int]] = {}
        for finding in self.findings:
            bucket = counts.setdefault(finding.kind, {"proved": 0, "unknown": 0, "refuted": 0})
            if finding.status is Verdict.PROVED:
                bucket["proved"] += 1
            elif finding.status is Verdict.REFUTED:
                bucket["refuted"] += 1
            else:
                bucket["unknown"] += 1
        return counts

    @property
    def proved_rate(self) -> float:
        if not self.findings:
            return 1.0
        return len(self.proved) / len(self.findings)

    @property
    def obligation_entropy_bits(self) -> float:
        """Shannon entropy (bits) of the verdict distribution (0 = uniform verdict)."""
        if not self.findings:
            return 0.0
        dist = Counter(finding.status.value for finding in self.findings)
        total = float(len(self.findings))
        return float(max(0.0, -sum((c / total) * math.log2(c / total) for c in dist.values() if c > 0)))

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "available": self.available,
            "note": self.note,
            "queries": self.queries,
            "functions": list(self.functions),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "proved": len(self.proved),
            "unproved": len(self.unproved),
            "proved_rate": round(self.proved_rate, 4),
            "obligation_entropy_bits": round(self.obligation_entropy_bits, 6),
            "by_kind": self.by_kind,
            "findings": [item.as_dict() for item in self.findings],
            "metadata": dict(self.metadata),
        }


def obligations_from(report: SmtReport) -> tuple[Obligation, ...]:
    """Convert a report into domain obligations validated by ``smt``.

    The ``smt`` validator is in ``TRUSTED_VALIDATORS``, so these obligations can
    carry a certificate - but only a PROVED one is evidence of safety, and the
    certificate gate still refuses to commit on a REFUTED or (without a V6
    witness) an UNKNOWN obligation.
    """

    return tuple(
        Obligation(
            kind=finding.kind,
            status=finding.status,
            subject=finding.subject,
            detail=finding.detail,
            evidence=tuple(f"{name} = {value}" for name, value in finding.counterexample),
            validator="smt",
        )
        for finding in report.findings
    )


class _Unsupported(Exception):
    """Raised when an expression has no sound solver translation."""


def _as_int(value: Any) -> Any:
    """Return a z3 arithmetic value, preserving int-vs-real."""

    if isinstance(value, bool):
        return z3.BoolVal(value)
    if isinstance(value, int):
        return z3.IntVal(value)
    return z3.RealVal(repr(float(value)))


def _translate(node: ast.expr, env: dict[str, Any]) -> Any:
    """Translate a Python expression into a z3 arithmetic expression.

    Raises :class:`_Unsupported` rather than guessing.  Every caller treats
    that as "cannot prove", never as "safe".
    """

    if isinstance(node, ast.Name):
        if node.id not in env:
            raise _Unsupported(f"unbound name {node.id!r}")
        return env[node.id]

    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return _as_int(node.value)
        raise _Unsupported("non-numeric constant")

    if isinstance(node, ast.BinOp):
        left = _translate(node.left, env)
        right = _translate(node.right, env)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, (ast.Div, ast.FloorDiv)):
            return left / right
        if isinstance(node.op, ast.Mod):
            return left % right
        raise _Unsupported(f"operator {type(node.op).__name__}")

    if isinstance(node, ast.UnaryOp):
        operand = _translate(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -operand
        if isinstance(node.op, ast.UAdd):
            return operand
        if isinstance(node.op, ast.Not):
            return z3.Not(operand)
        raise _Unsupported(f"unary {type(node.op).__name__}")

    if isinstance(node, ast.Compare):
        if len(node.ops) != len(node.comparators) or not node.ops:
            raise _Unsupported("malformed comparison")
        parts: list[Any] = []
        left = _translate(node.left, env)
        for op, comparator in zip(node.ops, node.comparators):
            right = _translate(comparator, env)
            if isinstance(op, ast.Eq):
                parts.append(left == right)
            elif isinstance(op, ast.NotEq):
                parts.append(left != right)
            elif isinstance(op, ast.Lt):
                parts.append(left < right)
            elif isinstance(op, ast.LtE):
                parts.append(left <= right)
            elif isinstance(op, ast.Gt):
                parts.append(left > right)
            elif isinstance(op, ast.GtE):
                parts.append(left >= right)
            else:
                raise _Unsupported(f"comparison {type(op).__name__}")
            left = right
        return parts[0] if len(parts) == 1 else z3.And(*parts)

    if isinstance(node, ast.BoolOp):
        parts = [_translate(value, env) for value in node.values]
        if isinstance(node.op, ast.And):
            return z3.And(*parts)
        if isinstance(node.op, ast.Or):
            return z3.Or(*parts)
        raise _Unsupported(f"boolop {type(node.op).__name__}")

    if isinstance(node, ast.Call):
        # ``len(xs)`` is the one call worth modelling: it is a non-negative
        # integer, which is enough to relate a guard to a divisor.
        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "len"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Name)
        ):
            name = f"len({node.args[0].id})"
            if name not in env:
                env[name] = z3.Int(name)
                env[f"{name}:floor"] = env[name] >= 0
            return env[name]
        raise _Unsupported("call")

    raise _Unsupported(type(node).__name__)


def _function_args(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    args = node.args
    names = [item.arg for item in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
    if args.vararg is not None:
        names.append(args.vararg.arg)
    if args.kwarg is not None:
        names.append(args.kwarg.arg)
    # ``self``/``cls`` are receivers, not numbers; a solver variable for them
    # would only add noise to every counterexample.
    return [name for name in names if name not in {"self", "cls"}]


def _division_nodes(node: ast.AST) -> list[ast.BinOp]:
    """Every division/modulo in ``node``, without descending into scopes."""

    found: list[ast.BinOp] = []
    stack: list[ast.AST] = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.BinOp) and isinstance(current.op, _DIVISION_OPS):
            found.append(current)
        for child in ast.iter_child_nodes(current):
            if isinstance(child, _SCOPE_NODES):
                continue
            stack.append(child)
    return found


def _always_exits(stmts: list[ast.stmt]) -> bool:
    """True when control cannot fall out of ``stmts``.

    This is what makes the dominant guard idiom work.  After

        if b == 0:
            raise ValueError

    the code that follows is only reachable when ``b != 0``, and that negation
    is exactly what lets the solver prove the later division safe.
    """

    for stmt in stmts:
        if isinstance(stmt, _EXIT_NODES):
            return True
        if isinstance(stmt, ast.If) and stmt.body and stmt.orelse:
            if _always_exits(stmt.body) and _always_exits(stmt.orelse):
                return True
    return False


def _divisor_vars(node: ast.expr) -> set[str]:
    """The solver variables a divisor expression actually depends on.

    Used to keep counterexamples readable: a division by ``len(xs)`` should not
    print an integer value for ``xs`` itself, which would suggest the list is a
    number.
    """

    found: set[str] = set()
    len_args: set[str] = set()
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Name)
            and sub.func.id == "len"
            and sub.args
            and isinstance(sub.args[0], ast.Name)
        ):
            len_args.add(sub.args[0].id)
            found.add(f"len({sub.args[0].id})")
        elif isinstance(sub, ast.Name):
            found.add(sub.id)
    return {name for name in found if name not in len_args and name != "len"}


_SQRT_NAMES = frozenset({"sqrt"})
_LOG_NAMES = frozenset({"log", "log2", "log10"})


def _domain_call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name) and call.func.id in (_SQRT_NAMES | _LOG_NAMES):
        return call.func.id
    if (
        isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "math"
        and call.func.attr in (_SQRT_NAMES | _LOG_NAMES)
    ):
        return call.func.attr
    return None


def _collect_obligations(node: ast.AST) -> list[tuple[str, ast.AST, ast.expr]]:
    """Collect ``(kind, site_node, target_expr)`` without descending into nested scopes."""
    found: list[tuple[str, ast.AST, ast.expr]] = []
    stack: list[ast.AST] = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, ast.BinOp) and isinstance(current.op, _DIVISION_OPS):
            found.append(("div_by_zero", current, current.right))
        elif isinstance(current, ast.Call):
            fn_name = _domain_call_name(current)
            if fn_name is not None and current.args:
                kind = "sqrt_domain" if fn_name in _SQRT_NAMES else "log_domain"
                found.append((kind, current, current.args[0]))
        elif isinstance(current, ast.Subscript) and isinstance(current.value, ast.Name):
            if not isinstance(current.slice, ast.Slice):
                found.append(("index_bounds", current, current.slice))
        for child in ast.iter_child_nodes(current):
            if isinstance(child, _SCOPE_NODES):
                continue
            stack.append(child)
    return found


def _conditions_for(
    stmts: list[ast.stmt],
    env: dict[str, Any],
    out: list[tuple[str, ast.AST, ast.expr, list[Any], dict[str, Any]]],
    conditions: list[Any] | None = None,
) -> None:
    """Collect proof obligations with path guards and sound local bindings."""

    active: list[Any] = list(conditions or [])
    local_env: dict[str, Any] = dict(env)
    for stmt in stmts:
        if isinstance(stmt, ast.If):
            try:
                guard = _translate(stmt.test, local_env)
            except Exception:
                guard = None
            if guard is not None:
                _conditions_for(stmt.body, dict(local_env), out, active + [guard])
                _conditions_for(stmt.orelse, dict(local_env), out, active + [z3.Not(guard)])
                if not stmt.orelse and _always_exits(stmt.body):
                    active = active + [z3.Not(guard)]
            else:
                _conditions_for(stmt.body, dict(local_env), out, active)
                _conditions_for(stmt.orelse, dict(local_env), out, active)
            continue
        if isinstance(stmt, ast.Assert):
            try:
                guard = _translate(stmt.test, local_env)
            except Exception:
                guard = None
            if guard is not None:
                active = active + [guard]
            continue
        if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try)):
            for name in ("body", "orelse", "finalbody"):
                inner = getattr(stmt, name, None)
                if inner:
                    _conditions_for(list(inner), dict(local_env), out, active)
            for handler in getattr(stmt, "handlers", []) or []:
                _conditions_for(list(handler.body), dict(local_env), out, active)
            continue
        # Record obligations in the RHS before updating local bindings (e.g. x = a / x).
        for kind, site, expr in _collect_obligations(stmt):
            out.append((kind, site, expr, active, dict(local_env)))
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            target = stmt.targets[0].id
            try:
                bound = _translate(stmt.value, local_env)
                local_env[target] = bound
            except Exception:
                # Reassignment to an unmodelled expression invalidates any old binding.
                local_env.pop(target, None)
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            target = stmt.target.id
            try:
                local_env[target] = _translate(stmt.value, local_env)
            except Exception:
                local_env.pop(target, None)
        elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name):
            local_env.pop(stmt.target.id, None)


def _counterexample(
    model: Any, env: dict[str, Any], only: set[str] | None = None
) -> tuple[tuple[str, str], ...]:
    """Render the solver's model as readable ``name = value`` pairs."""

    pairs: list[tuple[str, str]] = []
    for name, value in env.items():
        if name.endswith(":floor"):
            continue
        if only is not None and name not in only:
            continue
        try:
            evaluated = model.eval(value, model_completion=True)
        except Exception:
            continue
        pairs.append((name, str(evaluated)))
    return tuple(sorted(pairs))


def _prove_function(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    *,
    path: str,
    timeout_ms: int,
    budget: list[int],
) -> list[ArithmeticFinding]:
    args = _function_args(node)
    env: dict[str, Any] = {name: z3.Int(name) for name in args}
    items: list[tuple[str, ast.AST, ast.expr, list[Any], dict[str, Any]]] = []
    _conditions_for(node.body, env, items)

    subject = f"{path}::{node.name}"
    findings: list[ArithmeticFinding] = []
    for kind, site, target_expr, conditions, site_env in items:
        if kind == "index_bounds":
            # Only check subscript bounds when the container itself is guarded/measured via len(seq).
            assert isinstance(site, ast.Subscript) and isinstance(site.value, ast.Name)
            len_key = f"len({site.value.id})"
            if len_key not in site_env:
                continue

        if budget[0] <= 0:
            findings.append(
                ArithmeticFinding(
                    kind=kind,
                    subject=subject,
                    status=Verdict.UNKNOWN,
                    detail="query budget exhausted before this obligation was checked",
                )
            )
            continue
        budget[0] -= 1
        line = getattr(site, "lineno", 0)
        try:
            value = _translate(target_expr, site_env)
        except _Unsupported as exc:
            findings.append(
                ArithmeticFinding(
                    kind=kind,
                    subject=subject,
                    status=Verdict.UNKNOWN,
                    detail=f"line {line}: expression not modelled ({exc})",
                )
            )
            continue

        solver = z3.Solver()
        solver.set("timeout", timeout_ms)
        for condition in conditions:
            solver.add(condition)
        for key, val in site_env.items():
            if key.endswith(":floor"):
                solver.add(val)

        if kind == "div_by_zero":
            solver.add(value == 0)
            proved_msg = f"line {line}: divisor is provably nonzero under {len(conditions)} guard(s)"
            sat_msg = "divisor can be zero"
        elif kind == "sqrt_domain":
            solver.add(value < 0)
            proved_msg = (
                f"line {line}: sqrt argument is provably non-negative under {len(conditions)} guard(s)"
            )
            sat_msg = "sqrt argument can be negative"
        elif kind == "log_domain":
            solver.add(value <= 0)
            proved_msg = f"line {line}: log argument is provably positive under {len(conditions)} guard(s)"
            sat_msg = "log argument can be non-positive"
        else:
            assert isinstance(site, ast.Subscript) and isinstance(site.value, ast.Name)
            seq_len = site_env[f"len({site.value.id})"]
            solver.add(z3.Or(value < 0, value >= seq_len))
            proved_msg = f"line {line}: index is provably in [0, len({site.value.id})) under {len(conditions)} guard(s)"
            sat_msg = f"index can be outside [0, len({site.value.id}))"

        outcome = solver.check()
        if outcome == z3.unsat:
            findings.append(
                ArithmeticFinding(
                    kind=kind,
                    subject=subject,
                    status=Verdict.PROVED,
                    detail=proved_msg,
                )
            )
        elif outcome == z3.sat:
            vars_in = _divisor_vars(target_expr)
            if (
                kind == "index_bounds"
                and isinstance(site, ast.Subscript)
                and isinstance(site.value, ast.Name)
            ):
                vars_in.add(f"len({site.value.id})")
            witness = _counterexample(solver.model(), site_env, vars_in)
            rendered = ", ".join(f"{name}={val}" for name, val in witness) or "no free variables"
            findings.append(
                ArithmeticFinding(
                    kind=kind,
                    subject=subject,
                    status=Verdict.UNKNOWN,
                    detail=(
                        f"line {line}: {sat_msg} ({rendered}); "
                        "a caller may rule this out, so this is not a refutation"
                    ),
                    counterexample=witness,
                )
            )
        else:
            findings.append(
                ArithmeticFinding(
                    kind=kind,
                    subject=subject,
                    status=Verdict.UNKNOWN,
                    detail=f"line {line}: solver returned unknown within {timeout_ms} ms",
                )
            )
    return findings


def prove_source(
    path: str,
    source: str,
    *,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
    max_functions: int = DEFAULT_MAX_FUNCTIONS,
    max_queries: int = DEFAULT_MAX_QUERIES,
) -> SmtReport:
    """Prove what can be proved about ``source``'s divisions.

    Never raises for bad input: an unparseable file, a missing solver and an
    unsupported expression all come back as a report whose obligations are
    UNKNOWN.
    """

    started = time.perf_counter()

    def _done(**kwargs: Any) -> SmtReport:
        return SmtReport(elapsed_ms=(time.perf_counter() - started) * 1000.0, **kwargs)

    if not SMT_AVAILABLE:
        return _done(
            path=path,
            available=False,
            note="z3 is not installed; install z3-solver to enable the smt validator",
        )

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return _done(path=path, note=f"unparseable source: {exc}")

    functions = [node for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
    truncated = len(functions) > max_functions
    functions = functions[:max_functions]

    budget = [max_queries]
    findings: list[ArithmeticFinding] = []
    names: list[str] = []
    for node in functions:
        names.append(node.name)
        findings.extend(_prove_function(node, path=path, timeout_ms=timeout_ms, budget=budget))

    note = ""
    if truncated:
        note = f"only the first {max_functions} functions were analysed"
    return _done(
        path=path,
        findings=tuple(findings),
        functions=tuple(names),
        queries=max_queries - budget[0],
        note=note,
        metadata={
            "stage": "V2",
            "validator": "smt",
            "solver_version": z3.get_version_string() if SMT_AVAILABLE else None,
        },
    )
