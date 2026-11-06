"""
DreamPhase 1: Compression - Episodic to Semantic consolidation.

Reads the day's raw episodic transcripts and uses the LLM to distill them
into compact semantic facts (abstract knowledge, user preferences, rules).
The raw episodes are flagged `consolidated` for cold storage.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.memory_repository import MemoryRepository
from nexus.domain.value_objects.schema import JSONSchema


@dataclass
class CompressionResult:
    episodes_processed: int
    semantic_fragments_created: int
    raw_transcripts_stored: int


_COMPRESSION_SCHEMA = JSONSchema(
    type="object",
    properties={
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "content": {"type": "string"},
                    "concept_labels": {"type": "array", "items": {"type": "string"}},
                    "importance": {"type": "number"},
                },
                "required": ["content"],
            },
        }
    },
    required=["facts"],
)


class CompressionUseCase:
    """Compress episodic memories into semantic knowledge."""

    def __init__(self, llm: LLMProvider, memory_repo: MemoryRepository) -> None:
        self._llm = llm
        self._memory_repo = memory_repo

    async def run(
        self, episodes: list[Memory], batch_size: int = 50, tenant_id: str = "default"
    ) -> CompressionResult:
        result = CompressionResult(0, 0, 0)
        result.episodes_processed = len(episodes)
        distilled: list[Memory] = []

        # Batch the episodes to keep each LLM call within token budget
        for i in range(0, len(episodes), batch_size):
            batch = episodes[i : i + batch_size]
            transcript = "\n---\n".join(m.content for m in batch)
            try:
                structured = await self._llm.extract_structured(
                    transcript,
                    schema=_COMPRESSION_SCHEMA,
                    instructions=(
                        "Consolidate these conversation transcripts into durable, "
                        "abstract facts about the user, their projects, preferences, "
                        "and recurring problems. Omit trivia. Keep each fact concise."
                    ),
                )
            except Exception:
                # This batch's episodes must NOT be marked consolidated: their
                # content was never distilled, and flagging them done would lose
                # it on cold storage. Leave them for a later dream cycle.
                continue

            for fact in structured.get("facts", []):
                # Model output is untrusted: a fact that is not a dict with a
                # content field (e.g. a bare string from a reasoning model) is
                # skipped rather than crashing the whole dream cycle.
                if not isinstance(fact, dict) or not fact.get("content"):
                    continue
                semantic = Memory(
                    content=str(fact["content"]),
                    memory_type=MemoryType.SEMANTIC,
                    concepts=[],
                    metadata={"importance": fact.get("importance", 0.5), "origin": "dream_compression"},
                )
                await self._memory_repo.store(semantic, tenant_id=tenant_id)
                result.semantic_fragments_created += 1

            distilled.extend(batch)

        # Flag only the episodes that actually distilled (cold storage decision is
        # an adapter concern). Episodes from failed batches stay un-flagged so the
        # next dream cycle retries them.
        for episode in distilled:
            episode.consolidated = True
        result.raw_transcripts_stored = len(distilled)
        return result


# ── Background adapter consolidation (dream phase 1b) ──────────────────────


@dataclass
class AdapterConsolidationResult:
    """Result of merging fast-learning adapter deltas during a dream cycle."""

    subjects: int = 0
    deltas_in: int = 0
    weights_kept: int = 0
    by_subject: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "subjects": self.subjects,
            "deltas_in": self.deltas_in,
            "weights_kept": self.weights_kept,
            "by_subject": dict(self.by_subject),
        }


def consolidate_adapters(deltas: list, max_rank: int = 8, decay: float = 0.9) -> AdapterConsolidationResult:
    """Merge per-subject ``AdapterDelta`` objects from the neural mini-architecture.

    Called from a background dreaming cycle; the pure merge algebra lives in
    ``domain.value_objects.synapse`` so the exact same result is produced by
    LoRA warm-starts and by tests. No weights are written to a model here.
    """
    from collections import defaultdict

    from nexus.domain.value_objects.synapse import merge_adapter_deltas

    grouped: dict[str, list] = defaultdict(list)
    for delta in deltas:
        grouped[getattr(delta, "subject", "unknown")].append(delta)
    result = AdapterConsolidationResult(deltas_in=len(deltas), subjects=len(grouped))
    for subject, history in sorted(grouped.items()):
        merged = merge_adapter_deltas(history, max_rank=max_rank, decay=decay)
        result.by_subject[subject] = merged.to_dict()
        result.weights_kept += len(merged.weights)
    return result
