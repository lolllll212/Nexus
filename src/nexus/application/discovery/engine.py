"""Generative discovery engine: candidate ideas, synthetic data, verification.

An idea is only ever a *candidate*. Every one carries a falsifiable prediction,
a verification plan, corpus references and a stable hash. The engine verifies
what can be verified exactly (algebraic identities, paradigm solvers, physics
conservation checks) and labels everything else ``unverified``. This keeps the
swarm ambitious without letting it assert a breakthrough it has not earned.

The engine is pure application logic: no LLM, no filesystem writes, no network.
"""

from __future__ import annotations

import hashlib
import math
import random
from dataclasses import dataclass, field
from typing import Any

from nexus.domain.discovery.complexity import (
    assess,
    classify_exponent_growth,
    make_candidate,
    research_programme,
)
from nexus.domain.discovery.corpus import CorpusIndex
from nexus.domain.discovery.identities import identity_catalog, verify_identity
from nexus.domain.discovery.paradigms import (
    demonstrate,
    invent_subject,
    paradigm_catalog,
)

DATASET_KINDS = ("identity_samples", "kinetics_trace", "rf_iq", "ternary_truth")


@dataclass
class DiscoveryIdea:
    """A generated research candidate with provenance and a falsifier."""

    id: str
    title: str
    domain: str
    corpus_refs: list[str]
    paradigm_id: str
    falsifiable_prediction: str
    verification_plan: list[str]
    novelty_hash: str
    status: str = "candidate"
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "domain": self.domain,
            "corpus_refs": list(self.corpus_refs),
            "paradigm_id": self.paradigm_id,
            "falsifiable_prediction": self.falsifiable_prediction,
            "verification_plan": list(self.verification_plan),
            "novelty_hash": self.novelty_hash,
            "status": self.status,
            "evidence": list(self.evidence),
        }


@dataclass
class SyntheticDataset:
    kind: str
    rows: list[dict[str, Any]]
    seed: int
    verified: bool
    checksum: str
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "rows": self.rows,
            "seed": self.seed,
            "verified": self.verified,
            "checksum": self.checksum,
            "notes": self.notes,
        }


@dataclass
class DiscoveryBatch:
    phase: str
    ideas: list[DiscoveryIdea]
    datasets: list[SyntheticDataset]
    identity_checks: dict[str, bool]
    complexity: dict[str, Any]
    subjects: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "ideas": [i.to_dict() for i in self.ideas],
            "datasets": [d.to_dict() for d in self.datasets],
            "identity_checks": self.identity_checks,
            "complexity": self.complexity,
            "subjects": self.subjects,
            "ideas_with_verified_checks": sum(1 for i in self.ideas if i.status == "verified_idea_checks"),
        }


class GenerativeDiscoveryUseCase:
    """Generate novel ideas, synthetic data and formally-scoped inventions."""

    def __init__(self, index: CorpusIndex, phase_gate=None) -> None:
        self._index = index
        self._phase_gate = phase_gate

    @property
    def phase(self) -> str:
        return self._phase_gate.phase.value if self._phase_gate is not None else "pre_board"

    @staticmethod
    def _digest(*parts: object) -> str:
        return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]

    def generate_ideas(self, count: int = 5, seed: int = 1818) -> list[DiscoveryIdea]:
        """Combine cross-epoch bridges with mutated formal systems into ideas."""
        rng = random.Random(seed)
        bridges = self._index.cross_epoch_pairs(min_confidence=0.5)
        rejected = self._index.rejected_bridges()
        pool = bridges + rejected  # rejected frameworks are deliberately over-sampled
        specs = paradigm_catalog(seed)
        ideas: list[DiscoveryIdea] = []
        for i in range(count):
            src, dst, link = pool[rng.randrange(len(pool))]
            spec = specs[i % len(specs)]
            solution = demonstrate(spec)
            terms = sorted(set(src.terms) | set(dst.terms))[:6]
            title = f"{spec.family} re-formulation of {src.label} -> {dst.label}"
            idea = DiscoveryIdea(
                id=f"idea-{self._digest(title, seed, i)}",
                title=title,
                domain=src.domain if src.domain == dst.domain else f"{src.domain}+{dst.domain}",
                corpus_refs=[src.id, dst.id],
                paradigm_id=spec.id,
                falsifiable_prediction=(
                    f"Under {spec.name}, the shared vocabulary {terms} admits an exactly "
                    "checkable identity or conserved quantity; a counterexample over "
                    "100 seeded integer/float samples falsifies the claim."
                ),
                verification_plan=[
                    "verify any referenced composition identity with exact integer arithmetic",
                    "solve the canonical problem in the paradigm and compare with a classical reference",
                    "run the multi-physics simulation with a conservation check",
                    "attach a machine-checked proof artifact before any theorem claim",
                ],
                novelty_hash=self._digest(src.id, dst.id, spec.novelty_hash, seed),
                evidence=[
                    f"bridge: {link.relation} (confidence {link.confidence})",
                    f"paradigm demonstration verified={solution.verified}: {solution.notes}",
                ],
            )
            ideas.append(idea)
        return ideas

    def generate_synthetic_data(
        self, kinds: list[str] | None = None, rows: int = 12, seed: int = 1818
    ) -> list[SyntheticDataset]:
        """Generate labelled synthetic datasets with a verifiable invariant."""
        kinds = kinds or list(DATASET_KINDS)
        rng = random.Random(seed)
        datasets: list[SyntheticDataset] = []
        data: list[dict[str, Any]] = []
        for kind in kinds:
            if kind == "identity_samples":
                data = [
                    {
                        "a": (a := rng.randint(-9, 9)),
                        "b": (b := rng.randint(-9, 9)),
                        "identity": "sophie_germain",
                        "lhs": a**4 + 4 * b**4,
                        "rhs": (a * a - 2 * a * b + 2 * b * b) * (a * a + 2 * a * b + 2 * b * b),
                    }
                    for _ in range(rows)
                ]
                ok = all(row["lhs"] == row["rhs"] for row in data)
                note = "exact quartic factorisation samples for identity pre-training"
            elif kind == "kinetics_trace":
                data = []
                k = 0.2
                for step in range(rows):
                    t = step * 0.5
                    amount = 1.0 * math.exp(-k * t)
                    data.append({"t": round(t, 3), "A": round(amount, 6), "B": round(1.0 - amount, 6)})
                ok = all(abs(float(row["A"]) + float(row["B"]) - 1.0) < 1e-5 for row in data)
                note = "A -> B first-order kinetics with exact mass conservation"
            elif kind == "rf_iq":
                data = []
                for step in range(rows):
                    phase = 2 * math.pi * step / max(rows, 1)
                    i = math.cos(phase)
                    q = math.sin(phase)
                    data.append({"i": round(i, 6), "q": round(q, 6), "power": round(i * i + q * q, 6)})
                ok = all(abs(float(row["power"]) - 1.0) < 1e-5 for row in data)
                note = "constant-envelope IQ samples for radio-frequency pre-training"
            elif kind == "ternary_truth":
                domain = (-1, 0, 1)
                data = [
                    {"a": a, "b": b, "and": min(a, b), "or": max(a, b), "not_a": -a}
                    for a in domain
                    for b in domain
                ][:rows]
                ok = all(all(row[k] in domain for k in ("and", "or", "not_a")) for row in data)
                note = "Kleene three-valued truth table beyond binary logic"
            else:
                raise KeyError(f"unknown synthetic dataset kind: {kind}")
            checksum = self._digest(kind, seed, repr(data))
            datasets.append(SyntheticDataset(kind, data, seed, ok, checksum, note))
        return datasets

    def assess_complexity(self, ideas: list[DiscoveryIdea]) -> dict[str, Any]:
        """Honest complexity assessment; no candidate may claim a resolution."""
        candidates = [
            make_candidate(
                "p_vs_np",
                idea.paradigm_id,
                f"Investigate {idea.title} as an approach to P vs NP",
                technique=idea.falsifiable_prediction,
                evidence=idea.evidence,
            )
            for idea in ideas[:3]
        ]
        eth_probe = classify_exponent_growth([(n, 2 ** (0.9 + 1.0 / n)) for n in range(10, 30)])
        return {
            "programme": research_programme(),
            "candidates": [assess(c).to_dict() for c in candidates],
            "eth_probe": eth_probe,
            "claims_resolved": [],
        }

    def run(self, count: int = 5, seed: int = 1818, dataset_rows: int = 12) -> DiscoveryBatch:
        """Full passive batch: ideas + synthetic data + exact verification.

        Passive candidate generation is allowed pre-board (it is offline,
        read-only and cheap). Rollouts, training and theorem *claims* remain
        gated by ``PhaseGate`` in the swarm and goal layers.
        """
        ideas = self.generate_ideas(count=count, seed=seed)
        datasets = self.generate_synthetic_data(rows=dataset_rows, seed=seed)
        checks = {spec.id: verify_identity(spec.id, samples=16).passed for spec in identity_catalog()}
        for idea in ideas:
            # A candidate idea with every referenced check passing is still a
            # CANDIDATE, never a theorem. Verified ideas are labelled distinctly.
            referenced = [c for c in idea.corpus_refs if c in checks]
            if referenced and all(checks[c] for c in referenced):
                idea.status = "verified_idea_checks"
        subjects = [invent_subject(seed + i) for i in range(2)]
        return DiscoveryBatch(
            phase=self.phase,
            ideas=ideas,
            datasets=datasets,
            identity_checks=checks,
            complexity=self.assess_complexity(ideas),
            subjects=subjects,
        )
