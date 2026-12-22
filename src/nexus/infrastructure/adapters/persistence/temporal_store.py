"""Durable JSONL-backed and optional Neo4j-hooked adapters for TemporalGraphPort."""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from nexus.domain.subcortex_v3.temporal_graph import (
    TemporalEdge,
    TemporalFact,
    TemporalGraphPort,
    TemporalHypergraph,
)

logger = logging.getLogger("nexus.temporal_store")


class JsonlTemporalStore(TemporalGraphPort):
    """Zero-dependency durable TemporalGraphPort persisting assertions to append-only JSONL.

    Replays every assertion on load so valid-time intervals and
    ``SUPERSEDES`` / ``CONTRADICTS`` / ``CORROBORATES`` edges reconstruct identically
    across process restarts. Pass ``path=None`` for pure in-memory operation.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.RLock()
        self._graph = TemporalHypergraph()
        self._loaded = False
        self._load_locked()

    @property
    def path(self) -> Path | None:
        return self._path

    def _load_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._path is None or not self._path.is_file():
            return
        try:
            for raw_line in self._path.read_text(encoding="utf-8").splitlines():
                line = raw_line.strip()
                if not line:
                    continue
                record = json.loads(line)
                if not isinstance(record, dict) or record.get("op") != "assert_fact":
                    continue
                self._graph.assert_fact(
                    str(record["subject"]),
                    str(record["predicate"]),
                    record.get("value"),
                    valid_from=float(record["valid_from"]),
                    tx_time=float(record["tx_time"]),
                    epistemic_weight=float(record.get("epistemic_weight", 0.85)),
                    source=str(record.get("source", "cortex")),
                    supersede_active=bool(record.get("supersede_active", True)),
                )
        except Exception as exc:
            logger.warning("Failed to replay temporal JSONL log (%s): %s", self._path, exc)

    def _append_record_locked(self, record: dict[str, Any]) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, separators=(",", ":"), ensure_ascii=False) + "\n")
        except OSError as exc:
            logger.warning("Failed to append temporal JSONL record (%s): %s", self._path, exc)

    def assert_fact(
        self,
        subject: str,
        predicate: str,
        value: Any,
        *,
        valid_from: float | None = None,
        tx_time: float | None = None,
        epistemic_weight: float = 0.85,
        source: str = "cortex",
        supersede_active: bool = True,
    ) -> TemporalFact:
        with self._lock:
            self._load_locked()
            fact = self._graph.assert_fact(
                subject,
                predicate,
                value,
                valid_from=valid_from,
                tx_time=tx_time,
                epistemic_weight=epistemic_weight,
                source=source,
                supersede_active=supersede_active,
            )
            self._append_record_locked(
                {
                    "op": "assert_fact",
                    "subject": fact.subject,
                    "predicate": fact.predicate,
                    "value": fact.value,
                    "valid_from": fact.valid_from,
                    "tx_time": fact.tx_time,
                    "epistemic_weight": fact.epistemic_weight,
                    "source": fact.source,
                    "supersede_active": supersede_active,
                }
            )
            return fact

    def active_facts(self, subject: str | None = None, *, at_time: float | None = None) -> list[TemporalFact]:
        with self._lock:
            self._load_locked()
            return self._graph.active_facts(subject, at_time=at_time)

    def history_of(self, subject: str, predicate: str) -> list[TemporalFact]:
        with self._lock:
            self._load_locked()
            return self._graph.history_of(subject, predicate)

    def edges_for(self, fact_id: str) -> list[TemporalEdge]:
        with self._lock:
            self._load_locked()
            return self._graph.edges_for(fact_id)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._load_locked()
            snap = self._graph.snapshot()
            snap["persistent"] = self._path is not None
            snap["backend"] = "jsonl" if self._path is not None else "memory"
            return snap


class Neo4jTemporalAdapter(TemporalGraphPort):
    """Optional Neo4j Cypher persistence adapter paired with an in-memory mirror.

    Pass a live Neo4j driver exposing ``execute_query(cypher, **params)`` in
    production; when ``driver`` is ``None`` it safely operates as an in-memory
    ``TemporalHypergraph`` so local dev/tests require zero external services.
    """

    _MERGE_FACT_CYPHER = (
        "MERGE (f:TemporalFact {fact_id: $fact_id}) "
        "SET f.subject = $subject, f.predicate = $predicate, f.value_json = $value_json, "
        "f.valid_from = $valid_from, f.valid_until = $valid_until, f.tx_time = $tx_time, "
        "f.epistemic_weight = $epistemic_weight, f.source = $source"
    )

    def __init__(self, driver: Any | None = None) -> None:
        self._driver = driver
        self._mirror = TemporalHypergraph()

    def _sync_to_neo4j(self, fact: TemporalFact, edges: list[TemporalEdge]) -> None:
        if self._driver is None:
            return
        exec_fn = getattr(self._driver, "execute_query", None)
        if not callable(exec_fn):
            return
        try:
            exec_fn(
                self._MERGE_FACT_CYPHER,
                fact_id=fact.fact_id,
                subject=fact.subject,
                predicate=fact.predicate,
                value_json=json.dumps(fact.value, ensure_ascii=False, default=str),
                valid_from=fact.valid_from,
                valid_until=fact.valid_until,
                tx_time=fact.tx_time,
                epistemic_weight=fact.epistemic_weight,
                source=fact.source,
            )
            for edge in edges:
                rel = edge.kind.value
                if rel not in {"CONTRADICTS", "SUPERSEDES", "CORROBORATES"}:
                    continue
                cypher = (
                    f"MATCH (a:TemporalFact {{fact_id: $src}}), (b:TemporalFact {{fact_id: $dst}}) "
                    f"MERGE (a)-[r:{rel}]->(b) SET r.tx_time = $tx_time, r.rationale = $rationale"
                )
                exec_fn(
                    cypher,
                    src=edge.source_fact_id,
                    dst=edge.target_fact_id,
                    tx_time=edge.tx_time,
                    rationale=edge.rationale,
                )
        except Exception as exc:
            logger.warning("Neo4j temporal sync failed (mirror kept): %s", exc)

    def assert_fact(
        self,
        subject: str,
        predicate: str,
        value: Any,
        *,
        valid_from: float | None = None,
        tx_time: float | None = None,
        epistemic_weight: float = 0.85,
        source: str = "cortex",
        supersede_active: bool = True,
    ) -> TemporalFact:
        fact = self._mirror.assert_fact(
            subject,
            predicate,
            value,
            valid_from=valid_from,
            tx_time=tx_time,
            epistemic_weight=epistemic_weight,
            source=source,
            supersede_active=supersede_active,
        )
        self._sync_to_neo4j(fact, self._mirror.edges_for(fact.fact_id))
        return fact

    def active_facts(self, subject: str | None = None, *, at_time: float | None = None) -> list[TemporalFact]:
        return self._mirror.active_facts(subject, at_time=at_time)

    def history_of(self, subject: str, predicate: str) -> list[TemporalFact]:
        return self._mirror.history_of(subject, predicate)

    def edges_for(self, fact_id: str) -> list[TemporalEdge]:
        return self._mirror.edges_for(fact_id)

    def snapshot(self) -> dict[str, Any]:
        snap = self._mirror.snapshot()
        snap["persistent"] = self._driver is not None
        snap["backend"] = "neo4j" if self._driver is not None else "memory"
        return snap


def build_default_temporal_store() -> TemporalGraphPort:
    backend = os.getenv("NEXUS_INFRA_BACKEND", "memory").strip().lower()
    if backend == "memory":
        return JsonlTemporalStore(path=None)
    return JsonlTemporalStore(path=Path("data") / "temporal_facts.jsonl")
