"""Complexity research programme: P vs NP and the Exponential Time Hypothesis.

Scope, stated plainly: this module does **not** solve P vs NP and does **not**
downgrade ETH. No finite collection of algebraic identities, historical
analogies or generated paradigms constitutes a complexity separation. What this
module provides is an *epistemic firewall* around the research programme:

* formal statements of the open conjectures and what evidence would settle them;
* candidate approaches that are always ``unverified`` until a machine-checked
  proof artifact from an approved checker is attached and hash-verified;
* a finite-sample ETH probe that can only ever report ``"suggestive_only"`` or
  ``"insufficient"`` - a finite prefix cannot prove a 2^{o(n)} upper bound.

That firewall is the point: an autonomous discovery swarm must be able to
generate ambitious ideas without being able to *assert* a false breakthrough.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any

TRUSTED_PROOF_CHECKERS = frozenset({"lean4", "coq", "isabelle", "agda", "fstar", "acl2"})
MIN_ETH_SAMPLE_SIZES = 12


@dataclass(frozen=True)
class Conjecture:
    """An open mathematical statement plus the evidence needed to settle it."""

    id: str
    statement: str
    status: str = "open"
    settlement_requirements: tuple[str, ...] = ()
    corpus_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "statement": self.statement,
            "status": self.status,
            "settlement_requirements": list(self.settlement_requirements),
            "corpus_id": self.corpus_id,
        }


P_VS_NP = Conjecture(
    id="p_vs_np",
    statement="P = NP? - whether every polynomial-time verifiable language is decidable in polynomial time.",
    settlement_requirements=(
        "a polynomial-time algorithm for an NP-complete problem with a proof of correctness and runtime, or",
        "a superpolynomial lower bound for an NP-complete problem in a well-defined model of computation, and",
        "a machine-checkable formalisation accepted by an approved proof checker",
    ),
    corpus_id="p_vs_np",
)

ETH = Conjecture(
    id="eth",
    statement="3-SAT on n variables requires 2^{Omega(n)} time; no 2^{o(n)} algorithm exists.",
    settlement_requirements=(
        "a concrete subexponential 3-SAT algorithm with a rigorous running-time proof, or",
        "a proof that the fine-grained reductions implying ETH consequences are impossible, and",
        "independent replication of the result",
    ),
    corpus_id="eth",
)

SETH = Conjecture(
    id="seth",
    statement="lim_{k -> infinity} c_k = 1, where c_k is the infimal exponent for k-SAT.",
    settlement_requirements=(
        "a refutation via faster k-SAT algorithms uniform in k, or",
        "a lower bound proof for arbitrary k",
    ),
    corpus_id="seth",
)

CONJECTURES: dict[str, Conjecture] = {c.id: c for c in (P_VS_NP, ETH, SETH)}


@dataclass
class CandidateApproach:
    """A generated research approach. ``verified`` is never set by the generator."""

    id: str
    conjecture_id: str
    paradigm_id: str
    summary: str
    technique: str = ""
    evidence: list[str] = field(default_factory=list)
    proof_artifact: dict[str, Any] | None = None
    status: str = "unverified"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "conjecture_id": self.conjecture_id,
            "paradigm_id": self.paradigm_id,
            "summary": self.summary,
            "technique": self.technique,
            "evidence": list(self.evidence),
            "proof_artifact": self.proof_artifact,
            "status": self.status,
        }


@dataclass
class Assessment:
    """The verdict of the epistemic firewall."""

    candidate_id: str
    verified: bool
    reasons: list[str]
    next_step: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "verified": self.verified,
            "reasons": list(self.reasons),
            "next_step": self.next_step,
        }


def _artifact_hash(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def assess(candidate: CandidateApproach) -> Assessment:
    """Assess a candidate; only a matching, hash-verified, checked proof passes.

    Even then, ``verified=True`` means "the attached artifact passed a trusted
    checker for this exact statement", not that the engine produced a proof.
    The generator never attaches such an artifact on its own.
    """
    conjecture = CONJECTURES.get(candidate.conjecture_id)
    reasons: list[str] = []
    if conjecture is None:
        return Assessment(candidate.id, False, ["unknown conjecture id"], "target a known conjecture")
    if conjecture.status == "open":
        reasons.append(f"{conjecture.id} is an open conjecture; generated text is not a proof")
    artifact = candidate.proof_artifact or {}
    if not artifact:
        reasons.append("no proof artifact attached")
    else:
        checker = artifact.get("checker")
        if checker not in TRUSTED_PROOF_CHECKERS:
            reasons.append(f"proof checker {checker!r} is not in the approved set")
        if artifact.get("result") != "checked":
            reasons.append("artifact result is not 'checked'")
        if artifact.get("statement") != conjecture.statement:
            reasons.append("artifact proves a different statement than the conjecture")
        text = str(artifact.get("proof_text", ""))
        if not text or artifact.get("hash") != _artifact_hash(text):
            reasons.append("artifact hash does not match its proof text")
        if artifact.get("replications", 0) < 2:
            reasons.append("fewer than two independent replications of the check")

    verified = not reasons and artifact.get("result") == "checked"
    if verified:
        next_step = "submit the checked artifact for human mathematical review"
    else:
        next_step = "; ".join(conjecture.settlement_requirements[:1]) + "; keep the candidate as a conjecture"
    return Assessment(candidate.id, verified, reasons, next_step)


def make_candidate(
    conjecture_id: str,
    paradigm_id: str,
    summary: str,
    technique: str = "",
    evidence: list[str] | None = None,
) -> CandidateApproach:
    """Deterministically id a candidate approach; status is always unverified."""
    if conjecture_id not in CONJECTURES:
        raise KeyError(f"unknown conjecture: {conjecture_id}")
    digest = hashlib.sha256(f"{conjecture_id}|{paradigm_id}|{summary}".encode()).hexdigest()[:16]
    return CandidateApproach(
        id=f"candidate-{digest}",
        conjecture_id=conjecture_id,
        paradigm_id=paradigm_id,
        summary=summary,
        technique=technique,
        evidence=list(evidence or []),
        status="unverified",
    )


def classify_exponent_growth(samples: list[tuple[int, float]]) -> dict[str, Any]:
    """Probe claimed SAT running times T(n) = 2^{c_n n}.

    ETH is false if c_n -> 0 (a 2^{o(n)} algorithm). A finite list of timings
    can *never* establish a limit, so the strongest honest verdict is
    ``"suggestive_only"``. Returns the observed c_n values so a researcher can
    see whether the trend even points the right way.
    """
    clean = sorted((int(n), float(t)) for n, t in samples if n > 0 and t > 1.0)
    if len(clean) < MIN_ETH_SAMPLE_SIZES:
        return {
            "status": "insufficient",
            "reason": f"need at least {MIN_ETH_SAMPLE_SIZES} distinct instance sizes; got {len(clean)}",
            "exponents": [],
        }
    exponents = [round(math.log2(t) / n, 6) for n, t in clean]
    monotone = all(b <= a + 1e-9 for a, b in zip(exponents, exponents[1:]))
    trending_to_zero = monotone and exponents[-1] < exponents[0]
    return {
        "status": "suggestive_only",
        "reason": (
            "a finite prefix of timings cannot prove c_n -> 0; ETH remains open "
            "until a rigorous running-time proof is supplied"
        ),
        "exponents": exponents,
        "monotone_nonincreasing": monotone,
        "trending_to_zero": trending_to_zero,
        "eth_downgraded": False,
        "required_next_step": ETH.settlement_requirements[0],
    }


def research_programme() -> dict[str, Any]:
    """The structured, honestly-scoped programme the swarm works against."""
    return {
        "title": "Complexity & ETH research programme",
        "status": "open",
        "claims_resolved": [],
        "conjectures": [c.to_dict() for c in CONJECTURES.values()],
        "example_techniques": (
            "Cayley-Dickson composition identities (Degen 1818, Euler 1748, Brahmagupta 628)",
            "tropical/min-plus re-formulations of combinatorial optimisation",
            "three-valued and non-commutative algebras as alternative proof encodings",
            "cross-epoch analogy mining between rejected frameworks and modern formalisms",
        ),
        "guardrails": (
            "no candidate is marked verified without a hash-checked proof artifact",
            "no finite timing sample can downgrade ETH",
            "identities are sanity checks for candidate techniques, not complexity evidence",
        ),
        "evaluation": "assess() + classify_exponent_growth() + identity verification",
    }
