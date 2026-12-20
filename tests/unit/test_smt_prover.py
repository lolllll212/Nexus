"""The SMT stage is only worth having if it is sound in one direction.

A prover that says PROVED when it cannot model the code is worse than no
prover, because it launders a guess into a certificate.  So the tests here are
mostly about the *negative* space: unmodelled syntax, a missing solver, an
exhausted budget and an unparseable file must all come back UNKNOWN.

The positive cases pin the thing a lint rule cannot do - relate a guard to a
division - including the case that matters most, a guard that *looks*
sufficient and is off by one.
"""

from __future__ import annotations

import pytest

from nexus.application.analysis import smt as smt_module
from nexus.application.analysis.smt import (
    SMT_AVAILABLE,
    ArithmeticFinding,
    SmtReport,
    obligations_from,
    prove_source,
)
from nexus.domain.value_objects.trust_certificate import (
    Certificate,
    Obligation,
    Verdict,
    can_commit,
)


def _statuses(source: str, path: str = "m.py") -> list[tuple[str, Verdict]]:
    report = prove_source(path, source)
    return [(finding.detail, finding.status) for finding in report.findings]


def _only(source: str) -> ArithmeticFinding:
    report = prove_source("m.py", source)
    assert len(report.findings) == 1, report.as_dict()
    return report.findings[0]


# -- the solver is actually installed and reachable ------------------------


def test_the_solver_is_available_in_this_environment():
    """If this fails, z3-solver is not installed and the V2 stage is dark."""

    assert SMT_AVAILABLE is True


# -- proved: a guard that really does protect the division -----------------


def test_an_early_raise_guard_proves_the_later_division():
    """The dominant idiom: bail out before the division, then divide freely."""

    finding = _only(
        "def f(a, b):\n" "    if b == 0:\n" "        raise ValueError('zero')\n" "    return a / b\n"
    )
    assert finding.status is Verdict.PROVED
    assert finding.kind == "div_by_zero"
    assert "provably nonzero" in finding.detail


def test_a_guard_that_wraps_the_division_proves_it():
    finding = _only("def f(a, b):\n" "    if b != 0:\n" "        return a / b\n" "    return 0\n")
    assert finding.status is Verdict.PROVED


def test_a_length_guard_proves_a_length_divisor():
    """``len(xs)`` is modelled as a non-negative integer, so the guard bites."""

    finding = _only(
        "def f(a, xs):\n" "    if len(xs) == 0:\n" "        raise ValueError\n" "    return a / len(xs)\n"
    )
    assert finding.status is Verdict.PROVED


@pytest.mark.parametrize("operator", ["/", "//", "%"])
def test_every_division_like_operator_is_checked(operator):
    finding = _only(
        f"def f(a, n):\n" f"    if n == 0:\n" f"        raise ValueError\n" f"    return a {operator} n\n"
    )
    assert finding.status is Verdict.PROVED


def test_a_guard_after_the_division_does_not_prove_anything():
    """Order matters: the check must dominate the division, not follow it."""

    finding = _only(
        "def f(a, b):\n"
        "    value = a / b\n"
        "    if b == 0:\n"
        "        raise ValueError\n"
        "    return value\n"
    )
    assert finding.status is Verdict.UNKNOWN
    assert dict(finding.counterexample)["b"] == "0"


# -- not proved, but useful: a concrete counterexample --------------------


def test_an_unguarded_division_reports_the_zero_witness():
    finding = _only("def f(a, b):\n    return a / b\n")
    assert finding.status is Verdict.UNKNOWN
    assert dict(finding.counterexample)["b"] == "0"
    # the dividend is irrelevant to the property, so it is not printed
    assert "a" not in dict(finding.counterexample)


def test_an_off_by_one_guard_is_caught_with_the_exact_input():
    """``b <= 0`` does not protect ``a / (b - 1)``; the solver finds b = 1.

    This is the whole point of using a solver instead of a lint rule: the guard
    looks sufficient, and only the arithmetic shows that it is not.
    """

    finding = _only(
        "def f(a, b):\n"
        "    if b <= 0:\n"
        "        raise ValueError('positive')\n"
        "    return a / (b - 1)\n"
    )
    assert finding.status is Verdict.UNKNOWN
    assert dict(finding.counterexample)["b"] == "1"
    assert "not a refutation" in finding.detail


def test_a_literal_zero_divisor_is_reported_without_free_variables():
    finding = _only("def f(a):\n    return a / 0\n")
    assert finding.status is Verdict.UNKNOWN
    assert finding.counterexample == ()


def test_satisfiable_is_never_reported_as_refuted():
    """A reachable division by zero may be the caller's precondition.

    Refuting it would make the gate cry wolf on ordinary code such as
    ``sum(xs) / len(xs)``, so every non-proof stays UNKNOWN.
    """

    report = prove_source(
        "m.py",
        "def mean(xs):\n" "    return sum(xs) / len(xs)\n" "def ratio(a, b):\n" "    return a / b\n",
    )
    assert report.findings
    assert all(finding.status is Verdict.UNKNOWN for finding in report.findings)


# -- the honesty rule: unmodelled input is UNKNOWN, never PROVED ----------


def test_an_unmodelled_divisor_is_unknown_rather_than_assumed_safe():
    finding = _only("def f(a, b):\n    return a / b.real\n")
    assert finding.status is Verdict.UNKNOWN
    assert "not modelled" in finding.detail


def test_an_unparseable_file_is_reported_not_raised():
    report = prove_source("m.py", "def broken(:\n")
    assert report.available is True
    assert report.findings == ()
    assert "unparseable" in report.note


def test_a_missing_solver_degrades_instead_of_crashing(monkeypatch):
    monkeypatch.setattr(smt_module, "SMT_AVAILABLE", False)
    report = prove_source("m.py", "def f(a, b):\n    return a / b\n")
    assert report.available is False
    assert report.findings == ()
    assert "z3" in report.note


def test_an_unmodelled_guard_does_not_become_an_assumption():
    """A guard the translator cannot read must not be silently dropped *or*
    assumed: the division is still analysed, just with fewer assumptions."""

    finding = _only(
        "def f(a, b):\n" "    if b.real == 0:\n" "        raise ValueError\n" "    return a / b\n"
    )
    assert finding.status is Verdict.UNKNOWN


# -- bounds ---------------------------------------------------------------


def test_the_query_budget_is_enforced_and_reported():
    source = "def f(a, b):\n" + "".join(f"    x{i} = a / b\n" for i in range(10))
    report = prove_source("m.py", source, max_queries=3)
    assert report.queries == 3
    assert any("budget exhausted" in finding.detail for finding in report.findings)


def test_only_the_first_n_functions_are_analysed_and_that_is_stated():
    source = "".join(f"def f{i}(a, b):\n    return a / b\n" for i in range(6))
    report = prove_source("m.py", source, max_functions=2)
    assert len(report.functions) == 2
    assert "first 2 functions" in report.note


def test_a_file_without_divisions_is_clean_and_empty():
    report = prove_source("m.py", "def f(a, b):\n    return a + b\n")
    assert report.findings == ()
    assert report.queries == 0
    assert report.clean is True


# -- the report and its obligations ---------------------------------------


def test_the_report_serialises_for_the_tool_response():
    report = prove_source(
        "m.py", "def f(a, b):\n    if b == 0:\n        raise ValueError\n    return a / b\n"
    )
    data = report.as_dict()
    assert data["available"] is True
    assert data["queries"] == 1
    assert data["proved"] == 1
    assert data["unproved"] == 0
    assert data["findings"][0]["kind"] == "div_by_zero"
    assert report.metadata["stage"] == "V2"


def test_obligations_carry_the_smt_validator_and_the_counterexample():
    report = prove_source("m.py", "def f(a, b):\n    return a / b\n")
    obligations = obligations_from(report)
    assert len(obligations) == 1
    obligation = obligations[0]
    assert obligation.validator == "smt"
    assert obligation.kind == "div_by_zero"
    assert obligation.status is Verdict.UNKNOWN
    assert any("b = 0" in item for item in obligation.evidence)


def test_a_proved_smt_obligation_is_accepted_by_the_commit_gate():
    """The regression this stage exists to fix.

    ``can_commit`` upper-cases the validator, while ``TRUSTED_VALIDATORS`` lists
    ``smt`` in lower case - so before the normalisation fix a genuine solver
    proof could never be part of a committable certificate.
    """

    report = prove_source(
        "m.py", "def f(a, b):\n    if b == 0:\n        raise ValueError\n    return a / b\n"
    )
    obligations = obligations_from(report)
    certificate = Certificate(status=Verdict.PROVED, obligations=obligations)
    assert can_commit(certificate) is True


def test_an_unproved_smt_obligation_needs_test_evidence_to_commit():
    report = prove_source("m.py", "def f(a, b):\n    return a / b\n")
    certificate = Certificate(status=Verdict.PROVED, obligations=obligations_from(report))
    assert can_commit(certificate) is False


def test_a_report_is_immutable():
    report = prove_source("m.py", "def f(a, b):\n    return a / b\n")
    assert isinstance(report, SmtReport)
    with pytest.raises(Exception):
        report.queries = 99  # type: ignore[misc]


def test_obligation_construction_stays_within_the_documented_kind_set():
    report = prove_source("m.py", "def f(a, b):\n    return a / b\n")
    for obligation in obligations_from(report):
        assert obligation.is_known_class, obligation.kind
        assert isinstance(obligation, Obligation)
