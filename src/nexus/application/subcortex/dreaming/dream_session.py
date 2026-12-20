"""
DreamSessionUseCase - the nightly dreaming orchestrator.

Sequences the four phases in order:
    Phase 1  Compression    (episodic -> semantic)
    Phase 2  Pruning        (vector decay + synaptic pruning)
    Phase 3  Simulation     (sandboxed future problem solving)
    Phase 4  Consolidation  (reinforce core clusters)

Emits events so the cortex can be notified of new knowledge at dawn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from nexus.application.analysis.spectral import text_entropy_bits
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
    recall_probes: int = 0
    recall_hit_rate_before: float | None = None
    recall_hit_rate_after: float | None = None
    memory_entropy_before: float | None = None
    memory_entropy_after: float | None = None
    errors: list[str] = field(default_factory=list)
    tenant_id: str = "default"

    @property
    def entropy_delta(self) -> float | None:
        if self.memory_entropy_before is None or self.memory_entropy_after is None:
            return None
        return self.memory_entropy_after - self.memory_entropy_before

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

    def summary(self) -> str:
        parts: list[str] = []
        if self.compression is not None:
            parts.append(f"{self.compression.semantic_fragments_created} semantic facts")
        if self.pruning is not None:
            parts.append(
                f"{self.pruning.vectors_pruned} vectors / " f"{self.pruning.synapses_pruned} synapses pruned"
            )
        if self.simulation is not None:
            parts.append(f"{len(self.simulation.solutions_verified)} verified solutions")
        if self.consolidation is not None:
            parts.append(f"{len(self.consolidation.clusters_identified)} core clusters")
        if self.recall_delta is not None:
            parts.append(f"recall delta {self.recall_delta:+.1%}")
        if self.errors:
            parts.append(f"{len(self.errors)} warning(s)")
        return ", ".join(parts) or "No dream changes recorded"

    def to_dict(self) -> dict:
        """JSON-safe report of the full dream cycle for APIs and history."""
        return {
            "session_id": self.session_id,
            "tenant_id": self.tenant_id,
            "status": "completed" if self.completed_at else "running",
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": self.duration_seconds,
            "recall_probes": self.recall_probes,
            "recall_hit_rate_before": self.recall_hit_rate_before,
            "recall_hit_rate_after": self.recall_hit_rate_after,
            "recall_delta": self.recall_delta,
            "memory_entropy_before": self.memory_entropy_before,
            "memory_entropy_after": self.memory_entropy_after,
            "entropy_delta": self.entropy_delta,
            "errors": list(self.errors),
            "compression": self.compression.to_dict() if self.compression else None,
            "pruning": self.pruning.to_dict() if self.pruning else None,
            "simulation": self.simulation.to_dict() if self.simulation else None,
            "consolidation": self.consolidation.to_dict() if self.consolidation else None,
            "summary": self.summary(),
        }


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
    ) -> None:
        self._compression = CompressionUseCase(llm, memory_repo)
        self._pruning = PruningUseCase(memory_repo, concept_repo, synapse)
        self._simulation = SimulationUseCase(llm, sandbox, executor, memory_repo, working_memory)
        self._consolidation = ConsolidationUseCase(concept_repo, synapse, memory_repo)
        self._event_bus = event_bus
        self._memory_repo = memory_repo
        self._tracer = tracer or NoopTracer()
        self._metrics = metrics or NoopMetrics()

    async def run(self, emotional_intensity: float = 0.0, tenant_id: str = "default") -> DreamSessionResult:
        result = DreamSessionResult(
            session_id=f"dream-{int(utc_now().timestamp())}",
            tenant_id=tenant_id,
        )
        async with self._tracer.span("dream_session", {"tenant_id": tenant_id}):

            await self._event_bus.publish(
                Event(topic=EventTopic.DREAM_TRIGGERED, payload={"session_id": result.session_id})
            )

            # --- Phase 0: sample recall probes & baseline entropy from today's episodic memories ---
            episodes = await self._memory_repo.retrieve("", limit=1000, tenant_id=tenant_id)
            unconsolidated = [e for e in episodes if not e.consolidated]
            probes = [e.content for e in unconsolidated[: self.RECALL_PROBES]]
            result.recall_probes = len(probes)
            result.recall_hit_rate_before = await self._measure_recall(probes, tenant_id=tenant_id)
            if episodes:
                result.memory_entropy_before = round(
                    sum(text_entropy_bits(m.content) for m in episodes[:100]) / min(len(episodes), 100),
                    4,
                )

            # --- Phase 1: Episodic -> Semantic ---
            result.compression = await self._compression.run(unconsolidated, tenant_id=tenant_id)
            result.errors.extend(result.compression.errors)

            # --- Phase 2: Pruning ---
            result.pruning = await self._pruning.run(access_threshold_days=90, tenant_id=tenant_id)

            # --- Phase 3: Simulation ---
            unresolved = await self._memory_repo.find_stale(
                1, limit=20, tenant_id=tenant_id
            )  # yesterday's active problems
            result.simulation = await self._simulation.run(unresolved, tenant_id=tenant_id)
            result.errors.extend(result.simulation.errors)

            # --- Phase 4: Consolidation ---
            result.consolidation = await self._consolidation.run(
                emotional_intensity=emotional_intensity, tenant_id=tenant_id
            )

            # --- Phase 5: re-measure recall & entropy (did dreaming improve retrievability/density?) ---
            result.recall_hit_rate_after = await self._measure_recall(probes, tenant_id=tenant_id)
            try:
                after_episodes = await self._memory_repo.retrieve("", limit=100, tenant_id=tenant_id)
                if after_episodes:
                    result.memory_entropy_after = round(
                        sum(text_entropy_bits(m.content) for m in after_episodes) / len(after_episodes),
                        4,
                    )
            except Exception:
                pass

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
                    payload=result.to_dict(),
                )
            )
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
    def next_dream_time(now: datetime | None = None, hour: int = 3) -> datetime:
        """Next UTC dream hour boundary - drives the cron scheduling."""
        now = now or utc_now()
        nxt = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        return nxt
