"""
Atomic JSON persistence store for ARTEX-style exploration lineage,
evidence-gated RSI lessons, skill gaps, and Dreamer candidate facts.

Pass ``path=None`` for pure in-memory mode (used by unit tests).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nexus.domain.entities.exploration import (
    VALID_GAP_STATUSES,
    VALID_LESSON_STATUSES,
    DreamerCandidate,
    ExplorationEdge,
    ExplorationEdgeKind,
    ExplorationNode,
    ExplorationNodeKind,
    GapSeverity,
    GapStatus,
    LessonStatus,
    RsiLesson,
    SkillGap,
)

DEFAULT_ARTEX_STORE_PATH = Path("data/artex_state.json")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _empty_state() -> dict[str, list[dict[str, Any]]]:
    return {
        "nodes": [],
        "edges": [],
        "lessons": [],
        "skill_gaps": [],
        "dreamer_candidates": [],
    }


class ArtexStore:
    """Thread-safe atomic JSON store for ARTEX platform state."""

    def __init__(self, path: Path | str | None = DEFAULT_ARTEX_STORE_PATH) -> None:
        self._path = Path(path) if path is not None else None
        self._lock = threading.Lock()
        self._state = self._load()

    def _load(self) -> dict[str, list[dict[str, Any]]]:
        if self._path is None or not self._path.exists():
            return _empty_state()
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except Exception:
            return _empty_state()
        state = _empty_state()
        if isinstance(raw, dict):
            for key in state:
                val = raw.get(key)
                if isinstance(val, list):
                    state[key] = val
        return state

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._state, indent=2, ensure_ascii=False)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self._path.parent),
            prefix=".artex_",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, self._path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    # ── Dual-graph exploration ──────────────────────────────────────────

    def add_node(
        self,
        *,
        title: str,
        kind: ExplorationNodeKind = "fact",
        detail: str = "",
        source: str = "operator",
        task_id: str | None = None,
        confidence: float = 0.8,
        tags: list[str] | None = None,
    ) -> ExplorationNode:
        node = ExplorationNode(
            title=title,
            kind=kind,
            detail=detail,
            source=source,
            task_id=task_id,
            confidence=confidence,
            tags=list(tags or []),
        )
        with self._lock:
            self._state["nodes"].append(node.to_dict())
            self._save()
        return node

    def add_edge(
        self,
        *,
        from_id: str,
        to_id: str,
        kind: ExplorationEdgeKind = "derived_from",
        rationale: str = "",
    ) -> ExplorationEdge:
        edge = ExplorationEdge(
            from_id=from_id,
            to_id=to_id,
            kind=kind,
            rationale=rationale,
        )
        with self._lock:
            node_ids = {n.get("id") for n in self._state["nodes"]}
            if edge.from_id not in node_ids:
                raise KeyError(f"Unknown source node: {edge.from_id}")
            if edge.to_id not in node_ids:
                raise KeyError(f"Unknown target node: {edge.to_id}")
            self._state["edges"].append(edge.to_dict())
            self._save()
        return edge

    def get_exploration(self) -> dict[str, Any]:
        with self._lock:
            nodes = [dict(n) for n in self._state["nodes"]]
            edges = [dict(e) for e in self._state["edges"]]
        counts_by_kind: dict[str, int] = {}
        for node in nodes:
            k = str(node.get("kind", "fact"))
            counts_by_kind[k] = counts_by_kind.get(k, 0) + 1
        return {
            "nodes": nodes,
            "edges": edges,
            "node_count": len(nodes),
            "edge_count": len(edges),
            "counts_by_kind": counts_by_kind,
        }

    # ── Evidence-gated RSI lessons ──────────────────────────────────────

    def add_lesson(
        self,
        *,
        cue: str,
        action: str,
        evidence: str,
        source: str = "operator",
        tags: list[str] | None = None,
    ) -> RsiLesson:
        # Always admit as 'candidate' — lessons may never self-adopt.
        lesson = RsiLesson(
            cue=cue,
            action=action,
            evidence=evidence,
            status="candidate",
            source=source,
            tags=list(tags or []),
        )
        with self._lock:
            self._state["lessons"].insert(0, lesson.to_dict())
            self._save()
        return lesson

    def list_lessons(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = [dict(x) for x in self._state["lessons"]]
        if status:
            items = [x for x in items if x.get("status") == status]
        return items

    def set_lesson_status(
        self,
        lesson_id: str,
        status: LessonStatus,
        *,
        decided_by: str,
        note: str = "",
    ) -> dict[str, Any]:
        if status not in VALID_LESSON_STATUSES:
            raise ValueError(f"Invalid lesson status: {status!r}")
        if not decided_by.strip():
            raise ValueError("Owner identity is required to change lesson status")
        with self._lock:
            for item in self._state["lessons"]:
                if item.get("id") == lesson_id:
                    item["status"] = status
                    item["decided_at"] = _utc_now()
                    item["decided_by"] = decided_by.strip()
                    item["decision_note"] = note.strip()
                    self._save()
                    return dict(item)
        raise KeyError(f"Unknown lesson: {lesson_id}")

    # ── Skill gaps ──────────────────────────────────────────────────────

    def add_skill_gap(
        self,
        *,
        tool_name: str,
        symptom: str,
        evidence: str = "",
        severity: GapSeverity = "medium",
        suggested_fix: str = "",
        source: str = "manual",
        occurrences: int = 1,
    ) -> SkillGap:
        gap = SkillGap(
            tool_name=tool_name,
            symptom=symptom,
            evidence=evidence,
            severity=severity,
            status="open",
            occurrences=occurrences,
            source=source,
            suggested_fix=suggested_fix,
        )
        with self._lock:
            self._state["skill_gaps"].insert(0, gap.to_dict())
            self._save()
        return gap

    def list_skill_gaps(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            items = [dict(x) for x in self._state["skill_gaps"]]
        if status:
            items = [x for x in items if x.get("status") == status]
        return items

    def update_skill_gap_status(self, gap_id: str, status: GapStatus) -> dict[str, Any]:
        if status not in VALID_GAP_STATUSES:
            raise ValueError(f"Invalid skill gap status: {status!r}")
        with self._lock:
            for item in self._state["skill_gaps"]:
                if item.get("id") == gap_id:
                    item["status"] = status
                    item["updated_at"] = _utc_now()
                    self._save()
                    return dict(item)
        raise KeyError(f"Unknown skill gap: {gap_id}")

    # ── Dreamer candidate facts ─────────────────────────────────────────

    def add_dreamer_candidate(
        self,
        *,
        fact: str,
        verbatim_quotes: list[str],
        topic: str = "general",
        confidence: float = 0.75,
        source_session: str = "",
    ) -> DreamerCandidate:
        candidate = DreamerCandidate(
            fact=fact,
            verbatim_quotes=verbatim_quotes,
            topic=topic,
            confidence=confidence,
            source_session=source_session,
        )
        with self._lock:
            self._state["dreamer_candidates"].insert(0, candidate.to_dict())
            self._save()
        return candidate

    def list_dreamer_candidates(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(x) for x in self._state["dreamer_candidates"]]

    def overview(self) -> dict[str, Any]:
        with self._lock:
            lessons = self._state["lessons"]
            gaps = self._state["skill_gaps"]
            nodes = self._state["nodes"]
            edges = self._state["edges"]
            candidates = self._state["dreamer_candidates"]
            return {
                "node_count": len(nodes),
                "edge_count": len(edges),
                "lesson_counts": {
                    "total": len(lessons),
                    "candidate": sum(1 for x in lessons if x.get("status") == "candidate"),
                    "adopted": sum(1 for x in lessons if x.get("status") == "adopted"),
                    "rejected": sum(1 for x in lessons if x.get("status") == "rejected"),
                },
                "skill_gap_counts": {
                    "total": len(gaps),
                    "open": sum(1 for x in gaps if x.get("status") == "open"),
                    "planned": sum(1 for x in gaps if x.get("status") == "planned"),
                    "resolved": sum(1 for x in gaps if x.get("status") == "resolved"),
                },
                "dreamer_candidate_count": len(candidates),
            }
