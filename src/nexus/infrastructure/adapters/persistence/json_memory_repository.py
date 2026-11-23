"""File-backed MemoryRepository - the brain that survives a restart.

The in-memory repository is the right shape for tests and ephemeral deploys,
but a process restart wipes it: the agent forgets what the user told it and
then goes looking for the answer in the workspace instead of in its memory.
That is not a theoretical concern - it is what "the memory is not working"
looks like from the outside.

This adapter keeps exactly the in-memory behaviour and adds a JSON file
behind it. The file is written atomically (temp file + ``os.replace``), so a
crash mid-write cannot leave a half-written brain behind, and a missing or
corrupt file degrades to "no memories yet" instead of failing the start.

The layout mirrors ``ChatHistoryStore``: ``path=None`` means a pure in-memory
store, and the same helper functions are used for both.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from nexus.domain.entities.memory import EmotionalWeight, Memory, MemoryType
from nexus.infrastructure.adapters.inmemory.memory_repository import InMemoryMemoryRepository

# The exchange format used before the encoding changed: "USER: ...\nNEXUS: ...".
_LEGACY_TRANSCRIPT_RE = re.compile(r"^USER:\s*(?P<user>.*?)\nNEXUS:\s*(?P<agent>.*)$", re.S)


def _normalize_legacy_transcript(memory: Memory) -> Memory:
    """Turn a stored exchange into a memory of what the user said.

    Every turn used to be stored as ``USER: <question>\\nNEXUS: <answer>``.
    Those transcripts are still on disk, and recalling one hands the model
    the agent's own previous answer - stale by then - dressed up as
    something the user had said. The question part is what the user
    actually said, so it stays; the reply moves into the metadata, where
    the dreaming pass can still find it but the recall context cannot.
    """
    match = _LEGACY_TRANSCRIPT_RE.match(memory.content)
    if match is None:
        return memory
    user_text = match.group("user").strip()
    if not user_text:
        return memory
    metadata = dict(memory.metadata or {})
    metadata.setdefault("agent_reply", match.group("agent").strip())
    metadata["kind"] = "user_statement"
    memory.metadata = metadata
    memory.content = user_text
    return memory


def _parse_dt(value: Any) -> datetime:
    """Read an ISO timestamp, falling back to "now" for anything unusable."""
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return datetime.now(timezone.utc)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed
    return datetime.now(timezone.utc)


def memory_to_dict(memory: Memory, tenant_id: str) -> dict[str, Any]:
    """Serialize a memory for the JSON store."""
    return {
        "id": memory.id,
        "tenant_id": tenant_id,
        "content": memory.content,
        "memory_type": memory.memory_type.value,
        "concepts": list(memory.concepts),
        "metadata": memory.metadata,
        "context_state": memory.context_state,
        "emotional_weight": (
            {
                "valence": memory.emotional_weight.valence,
                "arousal": memory.emotional_weight.arousal,
                "context": memory.emotional_weight.context,
            }
            if memory.emotional_weight
            else None
        ),
        "created_at": memory.created_at.isoformat(),
        "last_accessed_at": memory.last_accessed_at.isoformat(),
        "access_count": memory.access_count,
        "consolidated": memory.consolidated,
    }


def memory_from_dict(raw: dict[str, Any]) -> Memory | None:
    """Rebuild a memory from the JSON store, or None when it is unusable."""
    if not isinstance(raw, dict):
        return None
    content = raw.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    try:
        memory_type = MemoryType(str(raw.get("memory_type") or "episodic"))
    except ValueError:
        memory_type = MemoryType.EPISODIC
    weight = None
    raw_weight = raw.get("emotional_weight")
    if isinstance(raw_weight, dict):
        try:
            weight = EmotionalWeight(
                valence=float(raw_weight.get("valence", 0.0)),
                arousal=float(raw_weight.get("arousal", 0.0)),
                context=str(raw_weight.get("context", "")),
            )
        except (TypeError, ValueError):
            weight = None
    return Memory(
        content=content,
        memory_type=memory_type,
        id=str(raw.get("id") or uuid4()),
        concepts=[str(item) for item in raw.get("concepts") or []],
        metadata=dict(raw.get("metadata") or {}),
        context_state=dict(raw.get("context_state") or {}),
        emotional_weight=weight,
        created_at=_parse_dt(raw.get("created_at")),
        last_accessed_at=_parse_dt(raw.get("last_accessed_at")),
        access_count=int(raw.get("access_count") or 0),
        consolidated=bool(raw.get("consolidated")),
    )


class JsonMemoryRepository(InMemoryMemoryRepository):
    """The in-memory repository with a JSON file behind it.

    Access bookkeeping (``access_count`` / ``last_accessed_at``) is *not*
    persisted: a recall touches every selected memory, and writing the file
    once per recall would turn a read into a write storm. The counts are
    ephemeral by nature.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        super().__init__()
        self._path = Path(path) if path else None
        self._load()

    @property
    def path(self) -> Path | None:
        return self._path

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            # A corrupt brain is an empty brain, not a failed start.
            return
        for raw in payload.get("memories", []) or []:
            memory = memory_from_dict(raw)
            if memory is None:
                continue
            memory = _normalize_legacy_transcript(memory)
            self.memories[memory.id] = memory
            self._tenant[memory.id] = str(raw.get("tenant_id") or "default")

    def _persist(self) -> None:
        if self._path is None:
            return
        payload = {
            "version": 1,
            "memories": [
                memory_to_dict(memory, self._tenant.get(memory.id, "default"))
                for memory in self.memories.values()
            ],
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        os.replace(tmp, self._path)

    async def store(self, memory: Memory, tenant_id: str = "default") -> None:
        await super().store(memory, tenant_id)
        self._persist()

    async def delete(self, memory_id: str, tenant_id: str = "default") -> None:
        await super().delete(memory_id, tenant_id)
        self._persist()

    async def delete_many(self, memory_ids: list[str], tenant_id: str = "default") -> None:
        await super().delete_many(memory_ids, tenant_id)
        self._persist()
