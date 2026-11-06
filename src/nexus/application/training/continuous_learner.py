"""Passive, non-stop learning loop shared by the daemon and the dream session.

"Non-stop learning from the internet" is implemented here as *continuous
passive indexing*, not an unattended crawler: every cycle re-reads a reviewed
local syllabus (``internet_seed.py``) and the 110-repository curriculum
manifest, checks the binary/ternary perception contract, and stores verifiable
``CodingExample`` index records. No HTTP request, model training, clone or
autonomous theorem synthesis occurs in the pre-board phase.

Once outbound access, an approved feed and a post-board phase are configured,
the same ``ContinuousLearner`` can be handed a real fetcher; the storage and
gating contracts stay identical. Full-scale training remains gated by
``PhaseGate.allow("full_training")`` and the golden-set eval gate.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from nexus.application.autonomy.phase_gate import PhaseGate
from nexus.application.tools.multimodal_perception import BeyondBinaryPerception
from nexus.application.training.auto_learner import AutoLearner
from nexus.application.training.coding_store import CodingStore
from nexus.application.training.curriculum import CurriculumIndex
from nexus.application.training.internet_seed import INTERNET_SYLLABUS, internet_seed_examples

REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass
class ContinuousLearningReport:
    phase: str = "pre_board"
    allowed: bool = True
    reason: str = ""
    topics_indexed: int = 0
    topics_skipped: int = 0
    seed_examples: int = 0
    curriculum_repositories: int = 0
    curriculum_problems: list[str] = field(default_factory=list)
    perception: dict[str, Any] = field(default_factory=dict)
    full_training_allowed: bool = False
    notes: list[str] = field(default_factory=list)
    checksum: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "allowed": self.allowed,
            "reason": self.reason,
            "topics_indexed": self.topics_indexed,
            "topics_skipped": self.topics_skipped,
            "seed_examples": self.seed_examples,
            "curriculum_repositories": self.curriculum_repositories,
            "curriculum_problems": self.curriculum_problems,
            "perception": self.perception,
            "full_training_allowed": self.full_training_allowed,
            "notes": self.notes,
            "checksum": self.checksum,
        }


class ContinuousLearner:
    """One passive learning cycle, callable from sync or async workflows."""

    def __init__(
        self,
        store: CodingStore | None = None,
        phase_gate: PhaseGate | None = None,
        curriculum_loader: Callable[[], dict[str, Any]] | None = None,
        auto_learner: AutoLearner | None = None,
    ) -> None:
        self._store = store or CodingStore(store_path=REPO_ROOT / "data" / "coding_examples.json")
        self._gate = phase_gate or PhaseGate()
        self._curriculum_loader = curriculum_loader
        self._learner = auto_learner or AutoLearner(self._store)

    @staticmethod
    def _default_curriculum() -> dict[str, Any]:
        return json.loads(
            (REPO_ROOT / "data" / "curriculum" / "repositories.json").read_text(encoding="utf-8")
        )

    def _seed_for_domain(self, domain: str):
        for seed in internet_seed_examples():
            if seed.category == domain or domain in seed.tags:
                return seed
        return None

    def run_cycle(self) -> dict[str, Any]:
        decision = self._gate.allow("passive_indexing")
        report = ContinuousLearningReport(phase=decision.phase.value)
        if not decision.allowed:
            report.allowed = False
            report.reason = decision.reason
            return report.to_dict()

        seeds = internet_seed_examples()
        report.seed_examples = len(seeds)
        for entry in INTERNET_SYLLABUS:
            seed = self._seed_for_domain(entry["domain"])
            created = self._learner.learn_reference(
                entry, seed=seed, track="internet_syllabus", repo_id=entry.get("reference", "")
            )
            if created is None:
                report.topics_skipped += 1
            else:
                report.topics_indexed += 1

        try:
            raw = (self._curriculum_loader or self._default_curriculum)()
            index = CurriculumIndex.from_manifest(raw)
            report.curriculum_repositories = len(index)
            report.curriculum_problems = index.validate()
        except Exception as exc:
            report.curriculum_problems = [f"curriculum manifest unavailable: {exc}"]

        try:
            trits = [-1, 0, 1, 0, 0, 1]
            analysis = BeyondBinaryPerception.analyze_trinary_signal(trits)
            block = BeyondBinaryPerception.generate_trinary_prompt_block(trits)
            report.perception = {
                "trits": trits,
                "entropy_bits_per_symbol": analysis.get("entropy_bits_per_symbol"),
                "max_entropy_bits": analysis.get("max_entropy_bits"),
                "trit_string": analysis.get("trit_string"),
                "prompt_block_chars": len(block),
                "beyond_binary": True,
            }
        except Exception as exc:
            report.perception = {"error": str(exc)}

        report.full_training_allowed = self._gate.allow("full_training").allowed
        report.notes = [
            "Passive indexing only: no HTTP request, clone, model training or theorem synthesis.",
            "Syllabus entries are citable topic descriptors; seeds are executable and verifiable.",
            "Full-scale training unlocks after the board-exam phase and a passing eval gate.",
        ]
        digest = repr(
            (
                report.topics_indexed,
                report.curriculum_repositories,
                report.curriculum_problems,
                report.perception,
            )
        )
        report.checksum = hashlib.sha256(digest.encode()).hexdigest()[:16]
        return report.to_dict()
