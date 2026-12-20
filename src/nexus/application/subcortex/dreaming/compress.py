"""
DreamPhase 1: Compression - Episodic to Semantic consolidation.

Reads the day's raw episodic transcripts and uses the LLM to distill them
into compact semantic facts (abstract knowledge, user preferences, rules).
The raw episodes are flagged `consolidated` for cold storage.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from nexus.application.analysis.spectral import text_entropy_bits
from nexus.domain.entities.memory import Memory, MemoryType
from nexus.domain.ports.llm_provider import LLMProvider
from nexus.domain.ports.memory_repository import MemoryRepository
from nexus.domain.value_objects.schema import JSONSchema


@dataclass
class CompressionResult:
    episodes_processed: int
    semantic_fragments_created: int
    raw_transcripts_stored: int
    batches_succeeded: int = 0
    batches_failed: int = 0
    duplicates_skipped: int = 0
    avg_entropy_bits: float = 0.0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data: dict = {
            "episodes_processed": self.episodes_processed,
            "semantic_fragments_created": self.semantic_fragments_created,
            "raw_transcripts_stored": self.raw_transcripts_stored,
        }
        if self.batches_succeeded:
            data["batches_succeeded"] = self.batches_succeeded
        if self.batches_failed:
            data["batches_failed"] = self.batches_failed
        if self.duplicates_skipped:
            data["duplicates_skipped"] = self.duplicates_skipped
        if self.avg_entropy_bits:
            data["avg_entropy_bits"] = round(self.avg_entropy_bits, 4)
        if self.errors:
            data["errors"] = list(self.errors)
        return data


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

_INSTRUCTIONS = (
    "Consolidate these conversation transcripts into durable, "
    "abstract facts about the user, their projects, preferences, "
    "and recurring problems. Omit trivia. Keep each fact concise."
)

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def _normalize_labels(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        label = str(item or "").strip()
        key = label.lower()
        if label and key not in seen:
            seen.add(key)
            out.append(label[:64])
    return out[:12]


class CompressionUseCase:
    """Compress episodic memories into semantic knowledge."""

    def __init__(self, llm: LLMProvider, memory_repo: MemoryRepository) -> None:
        self._llm = llm
        self._memory_repo = memory_repo

    async def _extract_batch(self, batch: list[Memory]) -> tuple[list[dict], str | None]:
        """Try structured extraction first, then plain JSON completion fallback."""
        transcript = "\n---\n".join(m.content[:1200] for m in batch)
        last_err: str | None = None
        try:
            structured = await self._llm.extract_structured(
                transcript,
                schema=_COMPRESSION_SCHEMA,
                instructions=_INSTRUCTIONS,
            )
            facts = structured.get("facts", []) if isinstance(structured, dict) else []
            if isinstance(facts, list):
                return facts, None
        except Exception as exc:
            last_err = f"extract_structured failed: {type(exc).__name__}: {exc}"

        complete = getattr(self._llm, "complete", None)
        if callable(complete):
            try:
                raw = await complete(
                    [
                        {
                            "role": "system",
                            "content": (
                                f"{_INSTRUCTIONS} Return ONLY JSON matching "
                                '{"facts":[{"content":"...","concept_labels":["..."],"importance":0.5}]}.'
                            ),
                        },
                        {"role": "user", "content": transcript},
                    ]
                )
                match = _JSON_BLOCK_RE.search(str(raw or ""))
                if match:
                    parsed = json.loads(match.group(0))
                    facts = parsed.get("facts", []) if isinstance(parsed, dict) else []
                    if isinstance(facts, list):
                        return facts, None
            except Exception as exc:
                suffix = f"json fallback failed: {type(exc).__name__}: {exc}"
                last_err = f"{last_err}; {suffix}" if last_err else suffix

        return [], last_err or "empty facts payload"

    async def _process_chunk(
        self,
        chunk: list[Memory],
        *,
        tenant_id: str,
        result: CompressionResult,
        distilled: list[Memory],
        min_split_size: int = 5,
    ) -> None:
        facts, err = await self._extract_batch(chunk)
        if err is not None:
            if len(chunk) > min_split_size:
                mid = len(chunk) // 2
                await self._process_chunk(
                    chunk[:mid],
                    tenant_id=tenant_id,
                    result=result,
                    distilled=distilled,
                    min_split_size=min_split_size,
                )
                await self._process_chunk(
                    chunk[mid:],
                    tenant_id=tenant_id,
                    result=result,
                    distilled=distilled,
                    min_split_size=min_split_size,
                )
                return
            result.batches_failed += 1
            if len(result.errors) < 10:
                result.errors.append(err[:240])
            return

        for fact in facts:
            if not isinstance(fact, dict) or not fact.get("content"):
                continue
            labels = _normalize_labels(fact.get("concept_labels"))
            semantic = Memory(
                content=str(fact["content"]),
                memory_type=MemoryType.SEMANTIC,
                concepts=labels,
                metadata={
                    "importance": fact.get("importance", 0.5),
                    "origin": "dream_compression",
                    "concept_labels": labels,
                },
            )
            await self._memory_repo.store(semantic, tenant_id=tenant_id)
            result.semantic_fragments_created += 1

        result.batches_succeeded += 1
        # A valid response with {"facts": []} means "nothing worth keeping"
        # (pure trivia), so mark the batch consolidated; only failed LLM calls
        # stay un-flagged for retry.
        distilled.extend(chunk)

    async def run(
        self,
        episodes: list[Memory],
        batch_size: int = 25,
        tenant_id: str = "default",
    ) -> CompressionResult:
        result = CompressionResult(0, 0, 0)
        result.episodes_processed = len(episodes)
        if not episodes:
            return result

        # Deduplicate exact transcripts and compute average information entropy.
        unique: list[Memory] = []
        seen_text: set[str] = set()
        entropies: list[float] = []
        for ep in episodes:
            norm = " ".join((ep.content or "").lower().split())
            if norm and norm in seen_text:
                result.duplicates_skipped += 1
                continue
            if norm:
                seen_text.add(norm)
            entropies.append(text_entropy_bits(ep.content))
            unique.append(ep)
        result.avg_entropy_bits = sum(entropies) / len(entropies) if entropies else 0.0

        distilled: list[Memory] = []
        step = max(1, batch_size)
        for i in range(0, len(unique), step):
            await self._process_chunk(
                unique[i : i + step],
                tenant_id=tenant_id,
                result=result,
                distilled=distilled,
            )

        for episode in distilled:
            episode.consolidated = True
        result.raw_transcripts_stored = len(distilled)
        return result
