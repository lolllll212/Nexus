"""Closed-loop LoRA/RL checkpoint auto-promotion gated by the golden-set eval.

Connects finished consensus judgements (approved vs rejected proposals) to
:class:`LoRAPipeline` and enforces the shared :func:`nexus.eval.harness.gate`
floor (defaulting to a strictly positive threshold) so a checkpoint never
promotes when it regresses below baseline or misses the golden-set floor.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Sequence

from nexus.application.training.lora_pipeline import (
    LoRAPipeline,
    PipelineResult,
    ProposalLike,
    pairs_from_proposals,
)
from nexus.domain.value_objects.clock import utc_now
from nexus.eval.harness import gate as eval_gate


@dataclass(frozen=True)
class PromotionRecord:
    """Immutable audit record of one training + eval-gate promotion attempt."""

    checkpoint_dir: str
    pairs: int
    trained: bool
    promoted: bool
    baseline_pass_rate: float
    candidate_pass_rate: float | None
    min_pass_rate: float
    gate_reason: str
    blocked_reason: str
    recorded_at: datetime = field(default_factory=utc_now)


class AutoPromotionPipeline:
    """Orchestrates preference-pair harvest -> train -> eval gate -> promote."""

    def __init__(
        self,
        proposals_source: Callable[[], Sequence[ProposalLike]],
        train: Callable[[list, str], bool],
        evaluate: Callable[[str], float],
        swap_model: Callable[[str], bool],
        *,
        baseline_pass_rate: float,
        min_pass_rate: float = 0.5,
        on_record: Callable[[PromotionRecord], None] | None = None,
    ) -> None:
        if min_pass_rate <= 0.0:
            raise ValueError("min_pass_rate must be > 0.0 for automated checkpoint promotion")
        self._proposals_source = proposals_source
        self._train = train
        self._evaluate = evaluate
        self._swap_model = swap_model
        self._baseline = float(baseline_pass_rate)
        self._min_pass_rate = float(min_pass_rate)
        self._on_record = on_record

    def run(self, output_dir: str = "lora_out") -> PromotionRecord:
        gate_passed = False
        gate_reason = ""
        candidate_rate: float | None = None

        def _checked_eval(path: str) -> float:
            nonlocal gate_passed, gate_reason, candidate_rate
            score = float(self._evaluate(path))
            candidate_rate = score
            gate_passed, gate_reason = eval_gate(score, self._min_pass_rate)
            return score

        pipeline = LoRAPipeline(
            pairs_source=lambda: pairs_from_proposals(list(self._proposals_source())),
            train=self._train,
            evaluate=_checked_eval,
            baseline_pass_rate=self._baseline,
            swap_model=self._swap_model,
            min_pass_rate=self._min_pass_rate,
        )
        result: PipelineResult = pipeline.run(output_dir=output_dir)

        blocked_reason = result.blocked_reason
        if not blocked_reason and result.trained and not gate_passed:
            blocked_reason = "eval_regressed"

        if result.trained and not gate_reason and candidate_rate is not None:
            gate_reason = f"pass rate {candidate_rate:.1%} vs baseline {self._baseline:.1%}"
        elif result.blocked_reason == "no_pairs":
            gate_reason = "no finished approved/rejected proposal pairs"
        elif result.blocked_reason == "train_failed":
            gate_reason = "training callable returned False"
        elif (
            blocked_reason == "eval_regressed"
            and candidate_rate is not None
            and candidate_rate < self._baseline
        ):
            gate_reason = (
                f"candidate pass rate {candidate_rate:.1%} regressed below baseline {self._baseline:.1%}"
            )

        record = PromotionRecord(
            checkpoint_dir=output_dir,
            pairs=result.pairs,
            trained=result.trained,
            promoted=bool(result.swapped and not blocked_reason),
            baseline_pass_rate=self._baseline,
            candidate_pass_rate=candidate_rate,
            min_pass_rate=self._min_pass_rate,
            gate_reason=gate_reason,
            blocked_reason=blocked_reason,
        )
        if self._on_record is not None:
            self._on_record(record)
        return record
