"""
Pure domain entities for ARTEX-style dual-graph exploration, evidence-gated
RSI lessons, skill gaps, and Dreamer candidate facts.

Zero third-party or infrastructure dependencies (strict hexagonal rule).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

ExplorationNodeKind = Literal["goal", "intent", "fact", "finding", "hint"]
ExplorationEdgeKind = Literal["spawns", "derived_from", "yields", "proves"]
LessonStatus = Literal["candidate", "adopted", "rejected"]
GapStatus = Literal["open", "planned", "resolved"]
GapSeverity = Literal["low", "medium", "high"]

VALID_NODE_KINDS: frozenset[str] = frozenset({"goal", "intent", "fact", "finding", "hint"})
VALID_EDGE_KINDS: frozenset[str] = frozenset({"spawns", "derived_from", "yields", "proves"})
VALID_LESSON_STATUSES: frozenset[str] = frozenset({"candidate", "adopted", "rejected"})
VALID_GAP_STATUSES: frozenset[str] = frozenset({"open", "planned", "resolved"})
VALID_GAP_SEVERITIES: frozenset[str] = frozenset({"low", "medium", "high"})


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


@dataclass
class ExplorationNode:
    """Node in the ARTEX dual-graph lineage (goal/intent/fact/finding/hint)."""

    title: str
    kind: ExplorationNodeKind = "fact"
    detail: str = ""
    source: str = "operator"
    task_id: str | None = None
    confidence: float = 0.8
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: _new_id("node"))
    created_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("ExplorationNode title must not be empty")
        if self.kind not in VALID_NODE_KINDS:
            raise ValueError(f"Invalid node kind: {self.kind!r}")
        self.confidence = max(0.0, min(1.0, float(self.confidence)))
        self.tags = [str(t).strip() for t in self.tags if str(t).strip()]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "detail": self.detail,
            "source": self.source,
            "task_id": self.task_id,
            "confidence": round(self.confidence, 3),
            "tags": list(self.tags),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExplorationNode:
        return cls(
            id=str(data["id"]),
            kind=data.get("kind", "fact"),
            title=str(data["title"]),
            detail=str(data.get("detail", "")),
            source=str(data.get("source", "operator")),
            task_id=data.get("task_id"),
            confidence=float(data.get("confidence", 0.8)),
            tags=list(data.get("tags") or []),
            created_at=str(data.get("created_at") or _now_iso()),
        )


@dataclass
class ExplorationEdge:
    """Directed lineage edge connecting two ExplorationNodes."""

    from_id: str
    to_id: str
    kind: ExplorationEdgeKind = "derived_from"
    rationale: str = ""
    id: str = field(default_factory=lambda: _new_id("edge"))
    created_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        self.from_id = self.from_id.strip()
        self.to_id = self.to_id.strip()
        if not self.from_id or not self.to_id:
            raise ValueError("ExplorationEdge requires both from_id and to_id")
        if self.from_id == self.to_id:
            raise ValueError("ExplorationEdge cannot link a node to itself")
        if self.kind not in VALID_EDGE_KINDS:
            raise ValueError(f"Invalid edge kind: {self.kind!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "from_id": self.from_id,
            "to_id": self.to_id,
            "kind": self.kind,
            "rationale": self.rationale,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ExplorationEdge:
        return cls(
            id=str(data["id"]),
            from_id=str(data["from_id"]),
            to_id=str(data["to_id"]),
            kind=data.get("kind", "derived_from"),
            rationale=str(data.get("rationale", "")),
            created_at=str(data.get("created_at") or _now_iso()),
        )


@dataclass
class RsiLesson:
    """
    Evidence-gated recursive self-improvement (RSI) lesson.

    Follows the ARTEX 3-loop contract: every lesson requires non-empty
    ``cue``, ``action``, and ``evidence``, enters strictly as ``candidate``,
    and can never self-adopt — only an explicit owner review transitions it
    to ``adopted`` or ``rejected``.
    """

    cue: str
    action: str
    evidence: str
    status: LessonStatus = "candidate"
    source: str = "operator"
    tags: list[str] = field(default_factory=list)
    id: str = field(default_factory=lambda: _new_id("lesson"))
    created_at: str = field(default_factory=_now_iso)
    decided_at: str | None = None
    decided_by: str | None = None
    decision_note: str = ""

    def __post_init__(self) -> None:
        self.cue = self.cue.strip()
        self.action = self.action.strip()
        self.evidence = self.evidence.strip()
        if not self.cue:
            raise ValueError("RsiLesson requires a non-empty cue")
        if not self.action:
            raise ValueError("RsiLesson requires a non-empty action")
        if not self.evidence:
            raise ValueError("RsiLesson requires non-empty evidence")
        if self.status not in VALID_LESSON_STATUSES:
            raise ValueError(f"Invalid lesson status: {self.status!r}")
        self.tags = [str(t).strip() for t in self.tags if str(t).strip()]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "cue": self.cue,
            "action": self.action,
            "evidence": self.evidence,
            "status": self.status,
            "source": self.source,
            "tags": list(self.tags),
            "created_at": self.created_at,
            "decided_at": self.decided_at,
            "decided_by": self.decided_by,
            "decision_note": self.decision_note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RsiLesson:
        return cls(
            id=str(data["id"]),
            cue=str(data["cue"]),
            action=str(data["action"]),
            evidence=str(data["evidence"]),
            status=data.get("status", "candidate"),
            source=str(data.get("source", "operator")),
            tags=list(data.get("tags") or []),
            created_at=str(data.get("created_at") or _now_iso()),
            decided_at=data.get("decided_at"),
            decided_by=data.get("decided_by"),
            decision_note=str(data.get("decision_note", "")),
        )


@dataclass
class SkillGap:
    """Tracked tool/capability gap surfaced from live failures or operator audits."""

    tool_name: str
    symptom: str
    evidence: str = ""
    severity: GapSeverity = "medium"
    status: GapStatus = "open"
    occurrences: int = 1
    source: str = "manual"
    suggested_fix: str = ""
    id: str = field(default_factory=lambda: _new_id("gap"))
    created_at: str = field(default_factory=_now_iso)
    updated_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        self.tool_name = self.tool_name.strip()
        self.symptom = self.symptom.strip()
        if not self.tool_name:
            raise ValueError("SkillGap requires a non-empty tool_name")
        if not self.symptom:
            raise ValueError("SkillGap requires a non-empty symptom")
        if self.severity not in VALID_GAP_SEVERITIES:
            raise ValueError(f"Invalid skill gap severity: {self.severity!r}")
        if self.status not in VALID_GAP_STATUSES:
            raise ValueError(f"Invalid skill gap status: {self.status!r}")
        self.occurrences = max(1, int(self.occurrences))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool_name": self.tool_name,
            "symptom": self.symptom,
            "evidence": self.evidence,
            "severity": self.severity,
            "status": self.status,
            "occurrences": self.occurrences,
            "source": self.source,
            "suggested_fix": self.suggested_fix,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SkillGap:
        return cls(
            id=str(data["id"]),
            tool_name=str(data["tool_name"]),
            symptom=str(data["symptom"]),
            evidence=str(data.get("evidence", "")),
            severity=data.get("severity", "medium"),
            status=data.get("status", "open"),
            occurrences=int(data.get("occurrences", 1)),
            source=str(data.get("source", "manual")),
            suggested_fix=str(data.get("suggested_fix", "")),
            created_at=str(data.get("created_at") or _now_iso()),
            updated_at=str(data.get("updated_at") or _now_iso()),
        )


@dataclass
class DreamerCandidate:
    """Candidate consolidated fact backed by verbatim evidence quotes."""

    fact: str
    verbatim_quotes: list[str]
    topic: str = "general"
    confidence: float = 0.75
    source_session: str = ""
    id: str = field(default_factory=lambda: _new_id("dream"))
    created_at: str = field(default_factory=_now_iso)

    def __post_init__(self) -> None:
        self.fact = self.fact.strip()
        if not self.fact:
            raise ValueError("DreamerCandidate requires a non-empty fact")
        cleaned_quotes = [str(q).strip() for q in self.verbatim_quotes if str(q).strip()]
        if not cleaned_quotes:
            raise ValueError("DreamerCandidate requires at least one verbatim evidence quote")
        self.verbatim_quotes = cleaned_quotes
        self.confidence = max(0.0, min(1.0, float(self.confidence)))
        self.topic = self.topic.strip() or "general"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "fact": self.fact,
            "topic": self.topic,
            "confidence": round(self.confidence, 3),
            "verbatim_quotes": list(self.verbatim_quotes),
            "source_session": self.source_session,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DreamerCandidate:
        return cls(
            id=str(data["id"]),
            fact=str(data["fact"]),
            topic=str(data.get("topic", "general")),
            confidence=float(data.get("confidence", 0.75)),
            verbatim_quotes=list(data.get("verbatim_quotes") or []),
            source_session=str(data.get("source_session", "")),
            created_at=str(data.get("created_at") or _now_iso()),
        )
