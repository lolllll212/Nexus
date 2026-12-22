"""Temporal bi-directional knowledge hypergraph with valid-time versioning & contradiction edges."""

from __future__ import annotations

import math
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from uuid import uuid4


class TemporalEdgeKind(str, Enum):
    CONTRADICTS = "CONTRADICTS"
    SUPERSEDES = "SUPERSEDES"
    CORROBORATES = "CORROBORATES"


@dataclass(frozen=True)
class TemporalFact:
    subject: str
    predicate: str
    value: Any
    valid_from: float
    tx_time: float
    fact_id: str = field(default_factory=lambda: f"tf_{uuid4().hex[:12]}")
    valid_until: float | None = None
    epistemic_weight: float = 0.85
    half_life_s: float = 86_400.0 * 30.0
    source: str = "cortex"

    def is_valid_at(self, ts: float) -> bool:
        if ts < self.valid_from:
            return False
        return self.valid_until is None or ts < self.valid_until

    def weight_at(self, ts: float) -> float:
        age = max(0.0, ts - self.valid_from)
        decay = math.exp(-math.log(2.0) * age / max(1.0, self.half_life_s))
        return max(0.0, min(1.0, self.epistemic_weight * decay))

    def as_dict(self, at_time: float | None = None) -> dict[str, Any]:
        ts = time.time() if at_time is None else at_time
        return {
            "fact_id": self.fact_id,
            "subject": self.subject,
            "predicate": self.predicate,
            "value": self.value,
            "valid_from": self.valid_from,
            "valid_until": self.valid_until,
            "tx_time": self.tx_time,
            "epistemic_weight": round(self.epistemic_weight, 4),
            "decayed_weight": round(self.weight_at(ts), 4),
            "source": self.source,
        }


@dataclass(frozen=True)
class TemporalEdge:
    source_fact_id: str
    target_fact_id: str
    kind: TemporalEdgeKind
    tx_time: float
    rationale: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_fact_id": self.source_fact_id,
            "target_fact_id": self.target_fact_id,
            "kind": self.kind.value,
            "tx_time": self.tx_time,
            "rationale": self.rationale,
        }


class TemporalGraphPort(ABC):
    """Hexagonal port for temporal bi-directional knowledge graphs (zero infra deps)."""

    @abstractmethod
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
    ) -> TemporalFact: ...

    @abstractmethod
    def active_facts(
        self, subject: str | None = None, *, at_time: float | None = None
    ) -> list[TemporalFact]: ...

    @abstractmethod
    def history_of(self, subject: str, predicate: str) -> list[TemporalFact]: ...

    @abstractmethod
    def edges_for(self, fact_id: str) -> list[TemporalEdge]: ...

    @abstractmethod
    def snapshot(self) -> dict[str, Any]: ...


class TemporalHypergraph(TemporalGraphPort):
    """Versions stale beliefs with SUPERSEDES/CONTRADICTS/CORROBORATES edges instead of overwriting."""

    def __init__(self) -> None:
        self._facts: dict[str, TemporalFact] = {}
        self._edges: list[TemporalEdge] = []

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
        now = time.time()
        vf = now if valid_from is None else valid_from
        tx = now if tx_time is None else tx_time
        new_fact = TemporalFact(
            subject=subject,
            predicate=predicate,
            value=value,
            valid_from=vf,
            tx_time=tx,
            epistemic_weight=max(0.0, min(1.0, epistemic_weight)),
            source=source,
        )
        prior_matches = [
            f
            for f in self._facts.values()
            if f.subject == subject and f.predicate == predicate and f.is_valid_at(vf)
        ]
        self._facts[new_fact.fact_id] = new_fact

        for old in prior_matches:
            if old.value == value:
                self._edges.append(
                    TemporalEdge(
                        source_fact_id=new_fact.fact_id,
                        target_fact_id=old.fact_id,
                        kind=TemporalEdgeKind.CORROBORATES,
                        tx_time=tx,
                        rationale="Independent corroboration of matching value",
                    )
                )
            elif supersede_active:
                self._facts[old.fact_id] = TemporalFact(
                    fact_id=old.fact_id,
                    subject=old.subject,
                    predicate=old.predicate,
                    value=old.value,
                    valid_from=old.valid_from,
                    valid_until=vf,
                    tx_time=old.tx_time,
                    epistemic_weight=old.epistemic_weight,
                    half_life_s=old.half_life_s,
                    source=old.source,
                )
                self._edges.append(
                    TemporalEdge(
                        source_fact_id=new_fact.fact_id,
                        target_fact_id=old.fact_id,
                        kind=TemporalEdgeKind.SUPERSEDES,
                        tx_time=tx,
                        rationale=f"Replaced {old.value!r} with {value!r}",
                    )
                )
            else:
                self._edges.append(
                    TemporalEdge(
                        source_fact_id=new_fact.fact_id,
                        target_fact_id=old.fact_id,
                        kind=TemporalEdgeKind.CONTRADICTS,
                        tx_time=tx,
                        rationale=f"Conflicts with {old.value!r}",
                    )
                )
        return new_fact

    def active_facts(self, subject: str | None = None, *, at_time: float | None = None) -> list[TemporalFact]:
        ts = time.time() if at_time is None else at_time
        return [
            f for f in self._facts.values() if (subject is None or f.subject == subject) and f.is_valid_at(ts)
        ]

    def history_of(self, subject: str, predicate: str) -> list[TemporalFact]:
        rows = [f for f in self._facts.values() if f.subject == subject and f.predicate == predicate]
        rows.sort(key=lambda f: (f.valid_from, f.tx_time))
        return rows

    def edges_for(self, fact_id: str) -> list[TemporalEdge]:
        return [e for e in self._edges if e.source_fact_id == fact_id or e.target_fact_id == fact_id]

    def snapshot(self) -> dict[str, Any]:
        now = time.time()
        return {
            "fact_count": len(self._facts),
            "edge_count": len(self._edges),
            "facts": [f.as_dict(now) for f in self._facts.values()],
            "edges": [e.as_dict() for e in self._edges],
        }
