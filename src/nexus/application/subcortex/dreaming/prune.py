"""
DreamPhase 2: Pruning - synaptic decay and vector-space cleanup.

Two mechanisms:
  - Vector pruning: delete memories unaccessed for N days (keeps retrieval fast).
  - Synaptic decay: apply exponential decay to unused concepts/connections,
    prune those that fall below the strength floor.

This is what prevents RAG systems from clogging and slowing down.
"""

from __future__ import annotations

from dataclasses import dataclass

from nexus.application.analysis.spectral import text_entropy_bits
from nexus.domain.ports.memory_repository import ConceptRepository, MemoryRepository
from nexus.domain.value_objects.synapse import SynapseConfig


@dataclass
class PruningResult:
    vectors_pruned: int
    synapses_pruned: int
    duplicates_detected: int = 0
    avg_entropy_bits: float = 0.0
    dry_run: bool = False

    def to_dict(self) -> dict:
        data: dict = {
            "vectors_pruned": self.vectors_pruned,
            "synapses_pruned": self.synapses_pruned,
        }
        if self.duplicates_detected:
            data["duplicates_detected"] = self.duplicates_detected
        if self.avg_entropy_bits:
            data["avg_entropy_bits"] = round(self.avg_entropy_bits, 4)
        if self.dry_run:
            data["dry_run"] = self.dry_run
        return data


class PruningUseCase:
    """Nightly cleanup that keeps the active memory space lean."""

    def __init__(
        self,
        memory_repo: MemoryRepository,
        concept_repo: ConceptRepository,
        synapse: SynapseConfig,
    ) -> None:
        self._memory_repo = memory_repo
        self._concept_repo = concept_repo
        self._synapse = synapse

    async def run(
        self,
        access_threshold_days: int = 90,
        limit: int = 500,
        min_accesses: int = 1,
        tenant_id: str = "default",
        dry_run: bool = False,
    ) -> PruningResult:
        result = PruningResult(0, 0, dry_run=dry_run)

        # --- 1. Vector pruning: stale, unaccessed memories (batch delete) ---
        stale = await self._memory_repo.find_stale(
            access_threshold_days, limit, min_accesses, tenant_id=tenant_id
        )
        if stale:
            seen: set[str] = set()
            entropies: list[float] = []
            for mem in stale:
                norm = " ".join((mem.content or "").lower().split())
                if norm in seen:
                    result.duplicates_detected += 1
                else:
                    seen.add(norm)
                entropies.append(text_entropy_bits(mem.content))
            result.avg_entropy_bits = sum(entropies) / len(entropies) if entropies else 0.0
            if not dry_run:
                await self._memory_repo.delete_many([m.id for m in stale], tenant_id=tenant_id)
            result.vectors_pruned = len(stale)

        # --- 2. Synaptic decay: weaken everything unused ---
        for conn in await self._concept_repo.find_weakest(limit, tenant_id=tenant_id):
            if conn.decay(self._synapse.decay_rate, self._synapse.min_weight):
                if not dry_run:
                    await self._concept_repo.delete_connection(conn.id, tenant_id=tenant_id)
                result.synapses_pruned += 1
            elif not dry_run:
                # Persist the reduced weight so decay actually accumulates in storage
                await self._concept_repo.upsert_connection(conn, tenant_id=tenant_id)

        return result
