"""
DreamSessionUseCase - the nightly dreaming orchestrator.

Sequences the four phases in order:
    Phase 1  Compression    (episodic -> semantic)
    Phase 2  Pruning        (vector decay + synaptic pruning)
    Phase 3  Simulation     (sandboxed future problem solving)
    Phase 0  Passive continuous learning (optional, pre-board safe)
    Phase 4  Consolidation  (reinforce core clusters)
    Phase 4b Adapter merge/prune (optional neural mini-architecture deltas)
    Phase 5  Recall re-measurement

Emits events so the cortex can be notified of new knowledge at dawn.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from nexus.application.subcortex.dreaming.compress import CompressionResult, CompressionUseCase
from nexus.application.subcortex.dreaming.consolidate import ConsolidationResult, ConsolidationUseCase
from nexus.application.subcortex.dreaming.prune import PruningResult, PruningUseCase
from nexus.application.subcortex.dreaming.simulate import SimulationResult, SimulationUseCase
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.ports.execution import ToolExecutor
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository, ShortTermMemory
from nexus.domain.ports.observability import Metrics, NoopMetrics, NoopTracer, Tracer
from nexus.domain.ports.sandbox import Sandbox
from nexus.domain.value_objects.clock import utc_now
from nexus.domain.value_objects.synapse import SynapseConfig


@dataclass
class DreamSessionResult:
    session_id: str
    started_at: datetime = field(default_factory=utc_now)
    completed_at: datetime | None = None
    compression: CompressionResult | None = None
    pruning: PruningResult | None = None
    simulation: SimulationResult | None = None
    consolidation: ConsolidationResult | None = None
    # Optional phase 4b: merged/pruned fast-learning adapter deltas supplied by
    # the subcortical neural mini-architecture (None when no core is wired).
    adapter_consolidation: dict | None = None
    # Optional phase 0: one passive continuous-learning cycle (syllabus +
    # curriculum indexing). Never training, never a network fetch.
    passive_learning: dict | None = None
    recall_probes: int = 0
    recall_hit_rate_before: float | None = None
    recall_hit_rate_after: float | None = None

    @property
    def recall_delta(self) -> float | None:
        """Improvement (or regression) in recall hit-rate across the dream."""
        if self.recall_hit_rate_before is None or self.recall_hit_rate_after is None:
            return None
        return self.recall_hit_rate_after - self.recall_hit_rate_before

    @property
    def duration_seconds(self) -> float:
        if not self.completed_at:
            return 0.0
        return (self.completed_at - self.started_at).total_seconds()


class DreamSessionUseCase:
    """The full dreaming cycle, run nightly at 3 AM."""

    RECALL_PROBES = 8  # Max episodic memories sampled as recall probes

    def __init__(
        self,
        llm: LLMProvider,
        memory_repo: MemoryRepository,
        concept_repo: ConceptRepository,
        working_memory: ShortTermMemory,
        sandbox: Sandbox,
        executor: ToolExecutor,
        synapse: SynapseConfig,
        event_bus: EventBus,
        tracer: Tracer | None = None,
        metrics: Metrics | None = None,
        adapter_consolidator: Callable[[], Any] | None = None,
        continuous_learner: Callable[[], Any] | None = None,
    ) -> None:
        self._compression = CompressionUseCase(llm, memory_repo)
        self._pruning = PruningUseCase(memory_repo, concept_repo, synapse)
        self._simulation = SimulationUseCase(llm, sandbox, executor, memory_repo, working_memory)
        self._consolidation = ConsolidationUseCase(concept_repo, synapse, memory_repo)
        self._event_bus = event_bus
        self._memory_repo = memory_repo
        self._tracer = tracer or NoopTracer()
        self._metrics = metrics or NoopMetrics()
        # Callable returning a consolidation report (or a plain dict). Optional
        # so every existing caller keeps the original four-phase cycle.
        self._adapter_consolidator = adapter_consolidator
        # Callable returning a ContinuousLearningReport dict (or awaitable).
        self._continuous_learner = continuous_learner

    async def run(self, emotional_intensity: float = 0.0, tenant_id: str = "default") -> DreamSessionResult:
        async with self._tracer.span("dream_session", {"tenant_id": tenant_id}):
            result = DreamSessionResult(session_id=f"dream-{int(utc_now().timestamp())}")

            await self._event_bus.publish(
                Event(topic=EventTopic.DREAM_TRIGGERED, payload={"session_id": result.session_id})
            )

            # --- Phase 0: passive continuous learning (optional) ---
            # Index syllabus topics and validate the 110-repo curriculum before
            # any memory work. This is explicitly NOT training or a crawl.
            if self._continuous_learner is not None:
                try:
                    report = self._continuous_learner()
                    if inspect.isawaitable(report):
                        report = await report
                    if hasattr(report, "to_dict"):
                        report = report.to_dict()
                    if isinstance(report, dict):
                        result.passive_learning = report
                    else:
                        result.passive_learning = {"report": str(report)}
                except Exception as exc:
                    result.passive_learning = {"error": str(exc)}

            # --- Recall baseline: sample probes from today's episodic memories ---
            episodes = await self._memory_repo.retrieve("", limit=1000, tenant_id=tenant_id)
            unconsolidated = [e for e in episodes if not e.consolidated]
            probes = [e.content for e in unconsolidated[: self.RECALL_PROBES]]
            result.recall_probes = len(probes)
            result.recall_hit_rate_before = await self._measure_recall(probes, tenant_id=tenant_id)

            # --- Phase 1: Episodic -> Semantic ---
            result.compression = await self._compression.run(unconsolidated, tenant_id=tenant_id)

            # --- Phase 2: Pruning ---
            result.pruning = await self._pruning.run(access_threshold_days=90, tenant_id=tenant_id)

            # --- Phase 3: Simulation ---
            unresolved = await self._memory_repo.find_stale(
                1, limit=20, tenant_id=tenant_id
            )  # yesterday's active problems
            result.simulation = await self._simulation.run(unresolved, tenant_id=tenant_id)

            # --- Phase 4: Consolidation ---
            result.consolidation = await self._consolidation.run(
                emotional_intensity=emotional_intensity, tenant_id=tenant_id
            )

            # --- Phase 4b: background adapter consolidation (optional) ---
            if self._adapter_consolidator is not None:
                try:
                    report = self._adapter_consolidator()
                    if inspect.isawaitable(report):
                        report = await report
                    if hasattr(report, "to_dict"):
                        report = report.to_dict()
                    result.adapter_consolidation = (
                        report if isinstance(report, dict) else {"report": str(report)}
                    )
                except Exception as exc:  # dreaming must never fail on an adapter
                    result.adapter_consolidation = {"error": str(exc)}

            # --- Phase 5: re-measure recall (did dreaming make memory more retrievable?) ---
            result.recall_hit_rate_after = await self._measure_recall(probes, tenant_id=tenant_id)

            result.completed_at = utc_now()

            self._metrics.counter("dream_sessions_total", labels={"tenant_id": tenant_id})
            if result.recall_hit_rate_before is not None:
                self._metrics.histogram(
                    "dream_recall_hit_rate",
                    result.recall_hit_rate_before,
                    labels={"tenant_id": tenant_id, "phase": "before"},
                )
                self._metrics.histogram(
                    "dream_recall_hit_rate",
                    result.recall_hit_rate_after or 0.0,
                    labels={"tenant_id": tenant_id, "phase": "after"},
                )
            if result.recall_delta is not None:
                self._metrics.histogram(
                    "dream_recall_delta", result.recall_delta, labels={"tenant_id": tenant_id}
                )

            await self._event_bus.publish(
                Event(
                    topic=EventTopic.DREAM_COMPLETED,
                    payload={
                        "session_id": result.session_id,
                        "tenant_id": tenant_id,
                        "duration_seconds": result.duration_seconds,
                        "recall_probes": result.recall_probes,
                        "recall_hit_rate_before": result.recall_hit_rate_before,
                        "recall_hit_rate_after": result.recall_hit_rate_after,
                        "recall_delta": result.recall_delta,
                        "compression": result.compression.__dict__,
                        "pruning": result.pruning.__dict__,
                        "simulation": {
                            "problems": result.simulation.problems_identified,
                            "verified_solutions": len(result.simulation.solutions_verified),
                        },
                        "consolidation": result.consolidation.__dict__,
                        "adapter_consolidation": result.adapter_consolidation,
                        "passive_learning": result.passive_learning,
                    },
                )
            )
            return result
        return result

    async def _measure_recall(self, probes: list[str], tenant_id: str = "default") -> float | None:
        """Fraction of probe queries that retrieve at least one memory.

        A probe is a raw episodic memory's own content. If `retrieve` finds
        anything for it (in a given backend) we count a hit. This gives us a
        cheap-to-compute recall signal that tracks whether consolidation made
        memories MORE retrievable rather than just flagging them for cold
        storage (which would silently kill recall).
        """
        if not probes:
            return None
        hits = 0
        for probe in probes:
            try:
                results = await self._memory_repo.retrieve(probe, limit=1, tenant_id=tenant_id)
            except Exception:
                results = []
            if results:
                hits += 1
        return hits / len(probes)

    @staticmethod
    def next_dream_time(now: datetime | None = None) -> datetime:
        """Next 3 AM UTC boundary - drives the cron scheduling."""
        now = now or utc_now()
        nxt = now.replace(hour=3, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt
