"""Subcortical neural mini-architecture for fast, subject-agnostic learning.

The four existing subcortical use cases are refactored here into one internal
loop (they remain individually usable and are not changed in behaviour):

    amygdala      -> valence tag (survival / utility) of an incoming sample
    thalamus      -> attention gate, re-weights cortical columns by urgency
    basal ganglia -> competitive action selection + Q-learning reward update
    fourier router-> spectral routing of the sample's activation pattern

On top of those, a small per-subject fast-weight table learns any subject with
a high learning rate and bounded capacity. Nightly dreaming calls
``consolidate()`` to emit ``AdapterDelta`` objects that ``dreaming/compress.py``
merges and ``dreaming/prune.py`` trims; ``lora_pipeline.py`` can then fold the
surviving deltas into an adapter without retraining from scratch.

This is a fast *online* learner over symbolic action labels, not a neural
network trainer - it needs no GPU, no torch and no network.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from typing import Any, Protocol

from nexus.domain.value_objects.hex_grid import HexCoord
from nexus.domain.value_objects.synapse import AdapterDelta, merge_adapter_deltas


class ValenceTagger(Protocol):
    async def tag(self, pattern: str) -> Any: ...


class AttentionGate(Protocol):
    async def gate(self, message: str, priority: float = 0.0, emotional_arousal: float = 0.0) -> Any: ...


class ActionSelector(Protocol):
    async def select(self, state_key: str, actions: dict[str, str], urgency: float = 0.0) -> Any: ...
    async def apply_reward(self, state_key: str, action_id: str, reward: float) -> None: ...


class SpectralRouter(Protocol):
    def route_labels(self, placements: dict[str, HexCoord], weights: dict[str, float]) -> Any: ...


@dataclass(frozen=True)
class LearningSample:
    """One labelled training event for any subject."""

    text: str
    correct_action: str
    actions: tuple[str, ...] = ()
    reward: float = 1.0

    @property
    def candidates(self) -> tuple[str, ...]:
        return self.actions or (self.correct_action, "alternative")


@dataclass
class LearningReport:
    subject: str
    samples: int = 0
    correct: int = 0
    fast_weight_updates: int = 0
    modules_used: tuple[str, ...] = ("amygdala", "thalamus", "basal_ganglia", "fourier_router")
    dominant_axes: list[str] = field(default_factory=list)
    valence_scores: list[float] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.correct / self.samples if self.samples else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "subject": self.subject,
            "samples": self.samples,
            "correct": self.correct,
            "accuracy": round(self.accuracy, 4),
            "fast_weight_updates": self.fast_weight_updates,
            "modules_used": list(self.modules_used),
            "dominant_axes": list(self.dominant_axes),
        }


class NeuralMiniArchitecture:
    """One fast-learning loop shared by every subject/domain in the curriculum."""

    MAX_FAST_WEIGHTS = 16
    FAST_LEARNING_RATE = 0.45

    def __init__(
        self,
        amygdala: ValenceTagger,
        thalamus: AttentionGate,
        basal_ganglia: ActionSelector,
        fourier_router: SpectralRouter,
        *,
        learning_rate: float = FAST_LEARNING_RATE,
    ) -> None:
        self._amygdala = amygdala
        self._thalamus = thalamus
        self._basal_ganglia = basal_ganglia
        self._fourier_router = fourier_router
        self._learning_rate = learning_rate
        self._fast_weights: dict[str, dict[str, float]] = {}
        self._cycle = 0
        self._history: list[AdapterDelta] = []

    @property
    def subjects(self) -> list[str]:
        return sorted(self._fast_weights)

    def proficiency(self, subject: str) -> float:
        """Normalised confidence [0,1] derived from the subject's fast weights."""
        weights = self._fast_weights.get(subject, {})
        if not weights:
            return 0.0
        best = max(weights.values())
        return round(1.0 / (1.0 + math.exp(-best)), 4)

    def recall(self, subject: str, actions: tuple[str, ...]) -> str | None:
        """Highest-weight action for a subject, restricted to the candidates."""
        weights = self._fast_weights.get(subject, {})
        ranked = sorted(((a, weights.get(a, 0.0)) for a in actions), key=lambda item: (-item[1], item[0]))
        return ranked[0][0] if ranked else None

    def _update_fast_weights(self, subject: str, action: str, reward: float) -> None:
        table = self._fast_weights.setdefault(subject, {})
        for candidate in list(table):
            table[candidate] *= 1.0 - self._learning_rate
        table[action] = table.get(action, 0.0) + self._learning_rate * reward
        if len(table) > self.MAX_FAST_WEIGHTS:
            keep = dict(
                sorted(table.items(), key=lambda item: (-abs(item[1]), item[0]))[: self.MAX_FAST_WEIGHTS]
            )
            self._fast_weights[subject] = keep

    @staticmethod
    def _placements(sample: LearningSample, index: int) -> tuple[dict[str, HexCoord], dict[str, float]]:
        digest = hashlib.sha256(sample.text.encode()).hexdigest()
        placements = {
            f"{sample.correct_action}:{i}": HexCoord(q=(index + i) % 5, r=int(digest[i], 16) % 5)
            for i in range(3)
        }
        weights = {label: 1.0 + (int(digest[i], 16) / 15.0) for i, label in enumerate(placements)}
        return placements, weights

    async def learn(self, subject: str, samples: list[LearningSample]) -> LearningReport:
        """One bounded learning pass through the four subcortical modules."""
        report = LearningReport(subject=subject)
        for index, sample in enumerate(samples):
            # 1. valence tag -> priority signal
            tagged = await self._amygdala.tag(sample.text)
            priority = float(getattr(getattr(tagged, "tag", None), "priority", 0.0))
            report.valence_scores.append(priority)

            # 2. thalamic attention gate
            await self._thalamus.gate(sample.text, priority=priority)

            # 3. spectral routing of the activation pattern
            placements, weights = self._placements(sample, index)
            routing = self._fourier_router.route_labels(placements, weights)
            report.dominant_axes.append(str(getattr(routing, "dominant_axis", "none")))

            # 4. competitive action selection + reward
            action_map = {a: f"{subject}:{a}" for a in sample.candidates}
            state_key = f"{subject}:{hash(sample.text) % 97}"
            try:
                selection = await self._basal_ganglia.select(
                    state_key=state_key,
                    actions=action_map,
                    urgency=priority,
                )
                chosen = str(getattr(getattr(selection, "selected", None), "column", ""))
            except (ValueError, AttributeError, TypeError):
                # A registry with no active columns is a valid cold start: fall
                # back to the fast-weight table instead of aborting the subject.
                chosen = self.recall(subject, sample.candidates) or sorted(sample.candidates)[0]
            is_correct = chosen == sample.correct_action
            reward = sample.reward if is_correct else -abs(sample.reward) * 0.5
            try:
                await self._basal_ganglia.apply_reward(state_key, action_map.get(chosen, chosen), reward)
            except Exception:
                pass

            # 5. fast-weight consolidation (subject-agnostic)
            self._update_fast_weights(subject, chosen, reward)
            report.samples += 1
            report.correct += int(is_correct)
            report.fast_weight_updates += 1
        return report

    def consolidate(self) -> list[AdapterDelta]:
        """Emit one adapter delta per subject for the dreaming cycle."""
        self._cycle += 1
        deltas = [
            AdapterDelta(subject=subject, weights=dict(weights), cycle=self._cycle)
            for subject, weights in sorted(self._fast_weights.items())
        ]
        self._history.extend(deltas)
        return deltas

    def merged_state(self, max_rank: int = 8) -> dict[str, AdapterDelta]:
        """Merge each subject's accumulated deltas (used by lora_pipeline)."""
        by_subject: dict[str, list[AdapterDelta]] = {}
        for delta in self._history:
            by_subject.setdefault(delta.subject, []).append(delta)
        return {
            subject: merge_adapter_deltas(history, max_rank=max_rank)
            for subject, history in by_subject.items()
        }

    def module_signatures(self) -> list[dict[str, Any]]:
        """Common hook exposed by all four subcortical modules."""
        signatures = []
        for module in (self._amygdala, self._thalamus, self._basal_ganglia, self._fourier_router):
            hook = getattr(module, "module_signature", None)
            if callable(hook):
                signatures.append(hook())
            else:
                signatures.append({"name": type(module).__name__, "role": "injected module"})
        return signatures


def build_neural_core(event_bus, column_registry, policy_store) -> NeuralMiniArchitecture:
    """Wire the real subcortical modules into the fast-learning mini-architecture.

    Kept as a factory (not a DI-container binding) so existing container tests
    and the architecture map stay unchanged; callers that want the mini-brain
    opt in explicitly.
    """
    from nexus.application.subcortex.amygdala import AmygdalaUseCase
    from nexus.application.subcortex.basal_ganglia import BasalGangliaUseCase
    from nexus.application.subcortex.spatial.fourier_router import FourierRouterUseCase
    from nexus.application.subcortex.thalamus import ThalamicGatingUseCase

    return NeuralMiniArchitecture(
        amygdala=AmygdalaUseCase(event_bus),
        thalamus=ThalamicGatingUseCase(column_registry, event_bus),
        basal_ganglia=BasalGangliaUseCase(column_registry, policy_store, event_bus),
        fourier_router=FourierRouterUseCase(),
    )
