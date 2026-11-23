"""File-backed ConceptRepository - the synaptic graph, on disk.

Same reasoning as ``json_memory_repository``: the graph half of the brain
was in-process too, so a restart left the concepts and their connections
behind even when the memories survived. The concept's memories are stored on
the memory side (the graph node only carries the label), so this file holds
the nodes and the edges.

Writes are atomic and rare: strengthening a connection (which happens on
every recall) is in-process bookkeeping and is not persisted.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from nexus.domain.entities.concept import Concept, SynapticConnection
from nexus.domain.value_objects.synapse import ConnectionType, SynapseConfig
from nexus.infrastructure.adapters.inmemory.concept_repository import InMemoryConceptRepository


def _parse_dt(value: Any) -> datetime:
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return datetime.now(timezone.utc)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed
    return datetime.now(timezone.utc)


def concept_to_dict(concept: Concept, tenant_id: str) -> dict[str, Any]:
    return {
        "id": concept.id,
        "tenant_id": tenant_id,
        "label": concept.label,
        "concept_type": concept.concept_type,
        "properties": concept.properties,
        "created_at": concept.created_at.isoformat(),
        "last_accessed_at": concept.last_accessed_at.isoformat(),
        "access_count": concept.access_count,
        "strength": concept.strength,
    }


def concept_from_dict(raw: dict[str, Any]) -> Concept | None:
    if not isinstance(raw, dict):
        return None
    label = raw.get("label")
    if not isinstance(label, str) or not label.strip():
        return None
    return Concept(
        label=label,
        concept_type=str(raw.get("concept_type") or "topic"),
        id=str(raw.get("id") or uuid4()),
        properties=dict(raw.get("properties") or {}),
        created_at=_parse_dt(raw.get("created_at")),
        last_accessed_at=_parse_dt(raw.get("last_accessed_at")),
        access_count=int(raw.get("access_count") or 0),
        strength=float(raw.get("strength", 1.0)),
    )


def connection_to_dict(connection: SynapticConnection, tenant_id: str) -> dict[str, Any]:
    return {
        "id": connection.id,
        "tenant_id": tenant_id,
        "source_id": connection.source_id,
        "target_id": connection.target_id,
        "connection_type": connection.connection_type.value,
        "weight": connection.weight,
        "created_at": connection.created_at.isoformat(),
        "last_reinforced_at": connection.last_reinforced_at.isoformat(),
        "reinforcement_count": connection.reinforcement_count,
    }


def connection_from_dict(raw: dict[str, Any]) -> SynapticConnection | None:
    if not isinstance(raw, dict):
        return None
    source_id = raw.get("source_id")
    target_id = raw.get("target_id")
    if not source_id or not target_id:
        return None
    try:
        connection_type = ConnectionType(str(raw.get("connection_type") or "semantic"))
    except ValueError:
        connection_type = ConnectionType.SEMANTIC
    return SynapticConnection(
        source_id=str(source_id),
        target_id=str(target_id),
        connection_type=connection_type,
        id=str(raw.get("id") or uuid4()),
        weight=float(raw.get("weight", 1.0)),
        created_at=_parse_dt(raw.get("created_at")),
        last_reinforced_at=_parse_dt(raw.get("last_reinforced_at")),
        reinforcement_count=int(raw.get("reinforcement_count") or 0),
    )


class JsonConceptRepository(InMemoryConceptRepository):
    """The in-memory concept repository with a JSON file behind it."""

    def __init__(self, path: str | Path | None = None, synapse: SynapseConfig | None = None) -> None:
        super().__init__(synapse=synapse)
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
            return
        for raw in payload.get("concepts", []) or []:
            concept = concept_from_dict(raw)
            if concept is None:
                continue
            self.concepts[concept.id] = concept
            self._tenant_concepts[concept.id] = str(raw.get("tenant_id") or "default")
        for raw in payload.get("connections", []) or []:
            connection = connection_from_dict(raw)
            if connection is None:
                continue
            self.connections.setdefault(connection.source_id, []).append(connection)
            self._tenant_connections[connection.id] = str(raw.get("tenant_id") or "default")

    def _persist(self) -> None:
        if self._path is None:
            return
        payload = {
            "version": 1,
            "concepts": [
                concept_to_dict(concept, self._tenant_concepts.get(concept.id, "default"))
                for concept in self.concepts.values()
            ],
            "connections": [
                connection_to_dict(connection, self._tenant_connections.get(connection.id, "default"))
                for connections in self.connections.values()
                for connection in connections
            ],
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(self._path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False, default=str),
            encoding="utf-8",
        )
        os.replace(tmp, self._path)

    async def upsert(self, concept: Concept, tenant_id: str = "default") -> None:
        await super().upsert(concept, tenant_id)
        self._persist()

    async def get_or_create(
        self,
        label: str,
        concept_type: str,
        properties: dict | None = None,
        tenant_id: str = "default",
    ) -> Concept:
        existing = await super().get_or_create(label, concept_type, properties, tenant_id)
        self._persist()
        return existing

    async def connect(
        self,
        source_id: str,
        target_id: str,
        connection_type: ConnectionType = ConnectionType.SEMANTIC,
        tenant_id: str = "default",
    ) -> SynapticConnection:
        connection = await super().connect(source_id, target_id, connection_type, tenant_id)
        self._persist()
        return connection

    async def delete_connection(self, connection_id: str, tenant_id: str = "default") -> None:
        await super().delete_connection(connection_id, tenant_id)
        self._persist()
