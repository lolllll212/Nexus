"""Derive workspace dashboard view collections from live runtime state.

The ARTEX-style workspace dashboard has operator views for tasks, findings,
traffic, tool executions, LLM recordings, logs, approvals, and notifications.
Those views previously rendered seeded demo rows. This module reads the real
artifacts the running NEXUS workspace already produces and shapes them into the
exact record contracts the dashboard views consume:

- ``planning_state.json`` (plan-first board) and ``nexus_state.json`` (task
  queue) -> tasks
- ``agent_memory.json`` reports, ``consensus_state.json`` open reviews, and
  negative AI feedback -> findings
- chat history ``tools_used`` -> tool executions
- chat history assistant turns -> LLM recordings
- ``agent_memory.json`` chunks + activity feed -> logs
- chat history message timestamps -> traffic series
- autonomy policy approvals/audit, proposed goals -> approvals
- derived from findings/approvals/tasks -> notifications

Every reader is defensive: missing, corrupt, or unreadable files yield empty
collections instead of raising, so the dashboard keeps its local seed fallback.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

_AGENT_ID_MAP = {
    "astra": "research",
    "tron": "coding",
    "xenom": "ops",
    "ceo": "main",
    "opencode": "coding",
    "antigravity": "coding",
    "copilot": "ops",
}

_TOOL_CATEGORY_PREFIXES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("web_search", "web_fetch", "fetch_url", "browser", "http_get"), "Web"),
    (
        (
            "read_file",
            "write_file",
            "edit_file",
            "list_files",
            "search_files",
            "glob",
            "grep",
            "file_",
        ),
        "Files",
    ),
    (
        (
            "run_tests",
            "run_tool_script",
            "run_command",
            "run_python",
            "shell",
            "execute",
            "python",
            "code_",
        ),
        "Code",
    ),
    (("memory", "recall", "concept", "embed"), "Memory"),
    (("send_", "email", "slack", "notify", "message_", "webhook"), "Comms"),
)

_TRAFFIC_RANGES: dict[str, tuple[int, timedelta]] = {
    "1h": (12, timedelta(minutes=5)),
    "6h": (12, timedelta(minutes=30)),
    "24h": (12, timedelta(hours=2)),
    "7d": (12, timedelta(hours=14)),
}

_ERROR_WORDS = (
    "error",
    "failed",
    "failure",
    "rejected",
    "traceback",
    "exception",
    "blocked",
    "denied",
)
_WARN_WORDS = ("warn", "deprecated", "retry", "timeout", "slow")


def _load_json(path: Path) -> Any:
    try:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _agent_id(name: Any) -> str:
    key = str(name or "").strip().lower()
    if key in {"main", "research", "coding", "ops"}:
        return key
    return _AGENT_ID_MAP.get(key, "main")


def _tool_category(tool: str) -> str:
    lowered = tool.strip().lower()
    for prefixes, category in _TOOL_CATEGORY_PREFIXES:
        if any(lowered == p or lowered.startswith(p) for p in prefixes):
            return category
    return "System"


def _clip(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)].rstrip() + "…"


def _parse_ts(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso(value: Any, fallback: datetime | None = None) -> str:
    parsed = _parse_ts(value)
    if parsed is not None:
        return parsed.isoformat()
    if fallback is not None:
        return fallback.isoformat()
    return str(value or "")


def _ts_sort_key(record: dict[str, Any], *fields: str) -> str:
    for field in fields:
        value = record.get(field)
        parsed = _parse_ts(value)
        if parsed is not None:
            return parsed.isoformat()
    return ""


def _safe_id(value: Any) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_.:-]+", "-", str(value or "item"))
    return cleaned.strip("-")[:96] or "item"


class WorkspaceViewStore:
    """Read workspace runtime artifacts and shape them for dashboard views."""

    def __init__(
        self,
        root: str | Path,
        *,
        history_store: Any | None = None,
        feedback_store: Any | None = None,
        activity_feed: Any | None = None,
        now: datetime | None = None,
    ) -> None:
        self.root = Path(root)
        self.history_store = history_store
        self.feedback_store = feedback_store
        self.activity_feed = activity_feed
        self.now = now or datetime.now(timezone.utc)

    # ── raw artifacts ──────────────────────────────────────────────── #

    def _plans(self) -> list[dict[str, Any]]:
        data = _load_json(self.root / "planning_state.json")
        plans = data.get("plans") if isinstance(data, dict) else None
        return [p for p in plans or [] if isinstance(p, dict)]

    def _nexus_state(self) -> dict[str, Any]:
        data = _load_json(self.root / "nexus_state.json")
        return data if isinstance(data, dict) else {}

    def _consensus(self) -> dict[str, Any]:
        data = _load_json(self.root / "consensus_state.json")
        return data if isinstance(data, dict) else {}

    def _memory_chunks(self) -> list[dict[str, Any]]:
        data = _load_json(self.root / "agent_memory.json")
        chunks = data.get("chunks") if isinstance(data, dict) else None
        return [c for c in chunks or [] if isinstance(c, dict)]

    def _activity(self, kind: str, limit: int = 100) -> list[dict[str, Any]]:
        feed = self.activity_feed
        recent = getattr(feed, "recent", None)
        if not callable(recent):
            return []
        try:
            items = recent(kind, limit=limit)
        except Exception:
            return []
        return [item for item in items or [] if isinstance(item, dict)]

    def _history_sessions(
        self, user_id: str, tenant_id: str, max_sessions: int = 120
    ) -> list[dict[str, Any]]:
        store = self.history_store
        list_sessions = getattr(store, "list_sessions", None)
        get_session = getattr(store, "get_session", None)
        if not callable(list_sessions) or not callable(get_session):
            return []
        try:
            summaries = list_sessions(user_id, tenant_id, limit=max_sessions)
        except Exception:
            return []
        sessions: list[dict[str, Any]] = []
        for summary in summaries or []:
            session_id = summary.get("id") if isinstance(summary, dict) else getattr(summary, "id", None)
            if not session_id:
                continue
            try:
                full = get_session(session_id, user_id, tenant_id)
            except Exception:
                full = None
            if isinstance(full, dict):
                sessions.append(full)
        return sessions

    def _turns(self, user_id: str, tenant_id: str) -> Iterator[tuple[dict[str, Any], dict[str, Any], str]]:
        """Yield ``(session, assistant_message, preceding_user_text)`` pairs."""
        for session in self._history_sessions(user_id, tenant_id):
            messages = session.get("messages") or []
            if not isinstance(messages, list):
                continue
            previous_user = ""
            for message in messages:
                if not isinstance(message, dict):
                    continue
                role = str(message.get("role") or "").lower()
                content = str(message.get("content") or "")
                if role == "user":
                    previous_user = content
                elif role == "assistant":
                    yield session, message, previous_user

    # ── tasks ──────────────────────────────────────────────────────── #

    def tasks(self, limit: int = 80) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        status_map = {
            "draft": "queued",
            "in_progress": "in_progress",
            "done": "done",
            "abandoned": "blocked",
        }
        priority_map = {
            "in_progress": "high",
            "draft": "medium",
            "done": "low",
            "abandoned": "low",
        }
        for plan in self._plans():
            plan_id = str(plan.get("id") or "")
            if not plan_id:
                continue
            status_raw = str(plan.get("status") or "draft")
            steps = [s for s in plan.get("steps") or [] if isinstance(s, dict)]
            done_count = sum(1 for s in steps if s.get("done"))
            current = next((s for s in steps if not s.get("done")), None)
            if current is not None:
                description = _clip(current.get("description"), 600)
                if steps:
                    description = f"Step {done_count + 1}/{len(steps)}: {description}"
            elif steps:
                description = f"Plan complete ({done_count}/{len(steps)} steps)."
            else:
                description = str(plan.get("title") or "")
            agent_name = str(plan.get("agent") or "")
            tags = ["plan"]
            if agent_name:
                tags.append(agent_name)
            if current is not None:
                for file_name in (current.get("files") or [])[:3]:
                    tags.append(_clip(file_name, 48))
            records.append(
                {
                    "id": plan_id,
                    "title": _clip(plan.get("title"), 180) or plan_id,
                    "description": description or "No plan description recorded.",
                    "agentId": _agent_id(agent_name),
                    "priority": priority_map.get(status_raw, "medium"),
                    "status": status_map.get(status_raw, "queued"),
                    "updatedAt": _iso(
                        plan.get("finished_at") or plan.get("created_at"),
                        self.now,
                    ),
                    "tags": tags[:6],
                }
            )

        for raw in self._nexus_state().get("tasks") or []:
            if not isinstance(raw, dict):
                continue
            task_id = str(raw.get("id") or raw.get("task_id") or "")
            if not task_id:
                continue
            status_raw = str(raw.get("status") or "queued").lower()
            records.append(
                {
                    "id": task_id,
                    "title": _clip(raw.get("title") or raw.get("description"), 180) or task_id,
                    "description": _clip(raw.get("description") or raw.get("title"), 800),
                    "agentId": _agent_id(raw.get("agent") or raw.get("owner")),
                    "priority": (
                        raw.get("priority") if raw.get("priority") in {"high", "medium", "low"} else "medium"
                    ),
                    "status": status_map.get(status_raw, "queued"),
                    "updatedAt": _iso(
                        raw.get("updated_at") or raw.get("created_at"),
                        self.now,
                    ),
                    "tags": [str(t) for t in (raw.get("tags") or [])][:6],
                }
            )

        records.sort(key=lambda r: _ts_sort_key(r, "updatedAt"), reverse=True)
        return records[: max(1, limit)]

    # ── findings ───────────────────────────────────────────────────── #

    def findings(self, *, tenant_id: str, user_id: str, limit: int = 80) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for chunk in self._memory_chunks():
            if str(chunk.get("kind") or "") != "report":
                continue
            chunk_id = str(chunk.get("id") or "")
            text = str(chunk.get("text") or "").strip()
            if not text:
                continue
            tags = [str(t) for t in (chunk.get("tags") or []) if t]
            refs = [str(r) for r in (chunk.get("refs") or []) if r]
            lowered = text.lower()
            severity = "medium"
            if any(word in lowered for word in ("security", "vulnerab", "secret", "leak")):
                severity = "high"
            elif any(word in lowered for word in ("fail", "error", "broken", "regression")):
                severity = "high"
            elif any(word in lowered for word in ("warning", "slow", "todo")):
                severity = "low"
            status = "resolved" if any(t.lower() in {"resolved", "fixed"} for t in tags) else "open"
            first_line = text.splitlines()[0].strip()
            evidence = [f"memory chunk {chunk_id} ({chunk.get('kind')})"] if chunk_id else []
            evidence.extend(tags[:4])
            evidence.extend(refs[:3])
            records.append(
                {
                    "id": f"find-mem-{_safe_id(chunk_id)}",
                    "title": _clip(first_line, 140) or "Agent report",
                    "description": _clip(text, 1200),
                    "severity": severity,
                    "status": status,
                    "agentId": _agent_id(chunk.get("agent")),
                    "target": refs[0] if refs else f"memory:{chunk_id or 'report'}",
                    "createdAt": _iso(chunk.get("created_at"), self.now),
                    "evidence": evidence[:8],
                }
            )

        for proposal in self._consensus().get("proposals") or []:
            if not isinstance(proposal, dict):
                continue
            status_raw = str(proposal.get("status") or "").lower()
            if status_raw in {"approved", "done", "applied", "rejected", "abandoned"}:
                continue
            proposal_id = str(proposal.get("id") or "")
            if not proposal_id:
                continue
            reviews = proposal.get("reviews") or {}
            evidence: list[str] = []
            if isinstance(reviews, dict):
                for reviewer, review in reviews.items():
                    if isinstance(review, dict):
                        note = _clip(review.get("note"), 240)
                        evidence.append(f"{reviewer}: {review.get('verdict', 'review')} — {note}")
            for file_name in (proposal.get("files") or [])[:4]:
                evidence.append(f"file: {file_name}")
            verdict = _clip(proposal.get("verdict"), 240)
            description = verdict or f"Consensus proposal awaiting resolution ({status_raw})."
            records.append(
                {
                    "id": f"find-cons-{_safe_id(proposal_id)}",
                    "title": _clip(f"Consensus {status_raw}: {proposal.get('title')}", 160),
                    "description": description,
                    "severity": "high" if status_raw in {"rejected", "changes_requested"} else "medium",
                    "status": "open",
                    "agentId": _agent_id(proposal.get("author")),
                    "target": (proposal.get("files") or [f"proposal:{proposal_id}"])[0],
                    "createdAt": _iso(proposal.get("created_at"), self.now),
                    "evidence": evidence[:8] or [f"proposal {proposal_id}"],
                }
            )

        feedback_store = self.feedback_store
        list_feedback = getattr(feedback_store, "list_feedback", None)
        if callable(list_feedback):
            try:
                feedback_items = list_feedback(tenant_id=tenant_id, limit=100)
            except Exception:
                feedback_items = []
            for item in feedback_items or []:
                rating = getattr(item, "rating", 0)
                stars = getattr(item, "stars", None)
                negative = (isinstance(rating, (int, float)) and rating < 0) or (
                    isinstance(stars, (int, float)) and stars <= 2
                )
                if not negative:
                    continue
                comment = str(getattr(item, "comment", "") or "")
                categories = [
                    str(c.value if hasattr(c, "value") else c)
                    for c in (getattr(item, "categories", ()) or ())
                ]
                session_id = str(getattr(item, "session_id", "") or "")
                response_id = str(getattr(item, "response_id", "") or "")
                records.append(
                    {
                        "id": f"find-fb-{_safe_id(getattr(item, 'id', response_id or session_id))}",
                        "title": _clip(f"Negative feedback: {comment or response_id}", 140),
                        "description": comment
                        or f"Operator marked response {response_id or session_id} unhelpful.",
                        "severity": "high" if stars is not None and stars <= 1 else "medium",
                        "status": "open",
                        "agentId": "main",
                        "target": f"response:{response_id or session_id}",
                        "createdAt": _iso(getattr(item, "updated_at", None), self.now),
                        "evidence": [f"rating {rating}"] + [f"category: {c}" for c in categories][:4],
                    }
                )

        records.sort(key=lambda r: _ts_sort_key(r, "createdAt"), reverse=True)
        return records[: max(1, limit)]

    # ── tool executions ────────────────────────────────────────────── #

    def tool_executions(self, *, tenant_id: str, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for session, message, _user_text in self._turns(user_id, tenant_id):
            tools = message.get("tools_used")
            if not isinstance(tools, list) or not tools:
                continue
            session_id = str(session.get("id") or "")
            message_id = str(message.get("id") or "")
            started_at = _iso(message.get("timestamp") or session.get("updated_at"), self.now)
            output = _clip(message.get("content"), 320) or "Tool recorded in chat history."
            args = json.dumps(
                {"session_id": session_id, "message_id": message_id},
                ensure_ascii=False,
            )
            for index, tool in enumerate(tools):
                name = str(tool)
                records.append(
                    {
                        "id": f"ex-hist-{_safe_id(message_id)}-{index}",
                        "tool": name,
                        "category": _tool_category(name),
                        "agentId": "main",
                        "status": "success",
                        "startedAt": started_at,
                        "args": args,
                        "output": output,
                    }
                )

        for entry in self._activity("tool_execution", limit=limit):
            tool = str(entry.get("tool") or entry.get("name") or "tool")
            status = str(entry.get("status") or "success")
            if status not in {"success", "error", "awaiting", "denied"}:
                status = "success"
            args_value = entry.get("args", {})
            if not isinstance(args_value, str):
                try:
                    args_value = json.dumps(args_value, ensure_ascii=False)
                except Exception:
                    args_value = "{}"
            record: dict[str, Any] = {
                "id": f"ex-act-{_safe_id(entry.get('id') or tool)}",
                "tool": tool,
                "category": _tool_category(tool),
                "agentId": _agent_id(entry.get("agent")),
                "status": status,
                "startedAt": _iso(entry.get("started_at") or entry.get("timestamp"), self.now),
                "args": args_value,
                "output": _clip(entry.get("output") or entry.get("result"), 400),
            }
            if isinstance(entry.get("duration_ms"), (int, float)):
                record["durationMs"] = int(entry["duration_ms"])
            records.append(record)

        records.sort(key=lambda r: _ts_sort_key(r, "startedAt"), reverse=True)
        return records[: max(1, limit)]

    # ── LLM recordings ─────────────────────────────────────────────── #

    def llm_recordings(self, *, tenant_id: str, user_id: str, limit: int = 80) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for session, message, user_text in self._turns(user_id, tenant_id):
            message_id = str(message.get("id") or "")
            content = str(message.get("content") or "")
            started_at = _iso(message.get("timestamp") or session.get("updated_at"), self.now)
            prompt_tokens = max(1, len(user_text) // 4) if user_text else 0
            completion_tokens = max(0, len(content) // 4)
            records.append(
                {
                    "id": f"rec-hist-{_safe_id(message_id)}",
                    "model": str(message.get("model") or session.get("model") or "NEXUS Auto"),
                    "agentId": "main",
                    "startedAt": started_at,
                    "promptTokens": prompt_tokens,
                    "completionTokens": completion_tokens,
                    "latencyMs": 0,
                    "status": "completed" if content.strip() else "failed",
                    "temperature": 0.2,
                    "maxTokens": 2048,
                    "finishReason": "stop" if content.strip() else "empty",
                    "systemPrompt": str(session.get("title") or ""),
                    "userPrompt": _clip(user_text, 2000),
                    "response": _clip(content, 4000),
                }
            )
        records.sort(key=lambda r: _ts_sort_key(r, "startedAt"), reverse=True)
        return records[: max(1, limit)]

    # ── logs ───────────────────────────────────────────────────────── #

    def logs(self, *, tenant_id: str, user_id: str, limit: int = 200) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for chunk in self._memory_chunks():
            text = str(chunk.get("text") or "").strip()
            if not text:
                continue
            chunk_id = str(chunk.get("id") or "")
            kind = str(chunk.get("kind") or "report")
            tags = [str(t) for t in (chunk.get("tags") or []) if t]
            lowered = text.lower()
            if any(word in lowered for word in _ERROR_WORDS):
                level = "error"
            elif any(word in lowered for word in _WARN_WORDS):
                level = "warn"
            else:
                level = "info"
            source = {
                "bridge": "system",
                "report": "agent-runtime",
                "blueprint": "memory",
            }.get(kind, "system")
            if "tool" in lowered or "tool" in tags:
                source = "tool-executor"
            meta = json.dumps(
                {
                    "agent": chunk.get("agent"),
                    "kind": kind,
                    "tags": tags,
                    "refs": chunk.get("refs") or [],
                },
                ensure_ascii=False,
            )
            records.append(
                {
                    "id": f"log-mem-{_safe_id(chunk_id)}",
                    "timestamp": _iso(chunk.get("created_at"), self.now),
                    "level": level,
                    "source": source,
                    "message": _clip(text, 240),
                    "meta": meta,
                }
            )

        for kind in ("swarm_run", "dream", "tool_execution"):
            source = "tool-executor" if kind == "tool_execution" else "agent-runtime"
            for entry in self._activity(kind, limit=50):
                message = _clip(
                    entry.get("summary")
                    or entry.get("message")
                    or entry.get("tool")
                    or entry.get("goal")
                    or kind,
                    240,
                )
                meta = json.dumps(
                    {k: v for k, v in entry.items() if k not in {"kind"}},
                    ensure_ascii=False,
                    default=str,
                )
                records.append(
                    {
                        "id": f"log-act-{_safe_id(kind)}-{_safe_id(entry.get('id') or message)}",
                        "timestamp": _iso(entry.get("timestamp") or entry.get("started_at"), self.now),
                        "level": "error" if entry.get("status") == "error" else "info",
                        "source": source,
                        "message": message,
                        "meta": meta[:600],
                    }
                )

        records.sort(key=lambda r: _ts_sort_key(r, "timestamp"), reverse=True)
        return records[: max(1, limit)]

    # ── traffic ────────────────────────────────────────────────────── #

    def traffic(self, *, tenant_id: str, user_id: str) -> dict[str, Any]:
        events: list[tuple[datetime, bool]] = []
        for session in self._history_sessions(user_id, tenant_id):
            for message in session.get("messages") or []:
                if not isinstance(message, dict):
                    continue
                role = str(message.get("role") or "").lower()
                if role not in {"user", "assistant"}:
                    continue
                parsed = _parse_ts(message.get("timestamp"))
                if parsed is None:
                    continue
                is_error = role == "assistant" and not str(message.get("content") or "").strip()
                events.append((parsed, is_error))

        blocked_events: list[datetime] = []
        for kind in ("blocked", "policy_block", "tool_blocked"):
            for entry in self._activity(kind, limit=200):
                parsed = _parse_ts(entry.get("timestamp") or entry.get("started_at"))
                if parsed is not None:
                    blocked_events.append(parsed)

        now = self.now
        series: dict[str, list[dict[str, Any]]] = {}
        summaries: dict[str, dict[str, Any]] = {}
        for range_key, (points, step) in _TRAFFIC_RANGES.items():
            window_start = now - step * points
            buckets = [[0, 0] for _ in range(points)]
            error_count = 0
            total = 0
            for ts, is_error in events:
                if ts < window_start or ts > now + timedelta(seconds=1):
                    continue
                index = int((ts - window_start) // step)
                index = max(0, min(points - 1, index))
                buckets[index][0] += 1
                total += 1
                if is_error:
                    error_count += 1
            blocked_total = 0
            for ts in blocked_events:
                if ts < window_start or ts > now + timedelta(seconds=1):
                    continue
                index = int((ts - window_start) // step)
                index = max(0, min(points - 1, index))
                buckets[index][1] += 1
                blocked_total += 1
            points_out: list[dict[str, Any]] = []
            for index, (requests, blocked) in enumerate(buckets):
                bucket_start = window_start + step * index
                if range_key == "7d":
                    label = bucket_start.strftime("%m-%d")
                else:
                    label = bucket_start.strftime("%H:%M")
                points_out.append({"label": label, "requests": requests, "blocked": blocked})
            series[range_key] = points_out
            summaries[range_key] = {
                "requests": total,
                "blocked": blocked_total,
                "errorRate": round((error_count / total) * 100, 1) if total else 0.0,
                "avgLatencyMs": 0,
            }
        return {"series": series, "summaries": summaries}

    # ── approvals + notifications ──────────────────────────────────── #

    def approvals(
        self,
        *,
        entries: list[Any] | None = None,
        audit_events: list[Any] | None = None,
        goals: list[Any] | None = None,
        limit: int = 80,
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        high_risk = ("shell", "exec", "deploy", "delete", "write", "drop", "mcp:")

        def risk_for(action: str) -> str:
            lowered = action.lower()
            return "high" if any(word in lowered for word in high_risk) else "medium"

        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            action = str(entry.get("action") or "")
            if not action:
                continue
            granted = bool(entry.get("granted"))
            approver = str(entry.get("approver") or "policy")
            stamp = self.now.isoformat()
            records.append(
                {
                    "id": f"apr-policy-{_safe_id(action)}",
                    "action": action,
                    "agentId": "main",
                    "risk": risk_for(action),
                    "status": "approved" if granted else "pending",
                    "requestedAt": stamp,
                    "decidedAt": stamp if granted else None,
                    "decidedBy": approver if granted else None,
                    "reason": "Autonomy policy approval entry.",
                    "args": "{}",
                    "conversationTitle": "Autonomy policy",
                }
            )

        for event in audit_events or []:
            kind = str(getattr(event, "kind", "") or "").lower()
            if "approv" not in kind and "denied" not in kind and "reject" not in kind:
                continue
            detail = str(getattr(event, "detail", "") or "")
            action = detail.split("=", 1)[1] if detail.startswith("action=") else detail
            action = action or "autonomy.action"
            actor = str(getattr(event, "actor", "") or "policy")
            stamp = _iso(getattr(event, "ts", None), self.now)
            status = "denied" if kind in {"denied", "rejected"} else "approved"
            records.append(
                {
                    "id": f"apr-audit-{_safe_id(kind)}-{_safe_id(action)}",
                    "action": action,
                    "agentId": _agent_id(actor),
                    "risk": risk_for(action),
                    "status": status,
                    "requestedAt": stamp,
                    "decidedAt": stamp,
                    "decidedBy": actor,
                    "reason": detail or "Recorded autonomy audit event.",
                    "args": "{}",
                    "conversationTitle": "Autonomy audit",
                }
            )

        for goal in goals or []:
            status_raw = getattr(goal, "status", None)
            status_value = getattr(status_raw, "value", status_raw)
            if str(status_value or "").lower() not in {"proposed", "pending_approval"}:
                continue
            statement = str(getattr(goal, "statement", "") or "Autonomous goal")
            goal_id = str(getattr(goal, "id", "") or _safe_id(statement))
            stamp = _iso(getattr(goal, "created_at", None), self.now)
            records.append(
                {
                    "id": f"apr-goal-{_safe_id(goal_id)}",
                    "action": f"goal: {_clip(statement, 120)}",
                    "agentId": _agent_id(getattr(goal, "owner_id", "")),
                    "risk": "medium",
                    "status": "pending",
                    "requestedAt": stamp,
                    "reason": _clip(getattr(goal, "result", "") or statement, 400),
                    "args": json.dumps({"goal_id": goal_id}, ensure_ascii=False),
                    "conversationTitle": "Autonomous goals",
                }
            )

        deduped: dict[str, dict[str, Any]] = {}
        for record in records:
            deduped.setdefault(record["id"], record)
        ordered = sorted(
            deduped.values(),
            key=lambda r: _ts_sort_key(r, "requestedAt"),
            reverse=True,
        )
        return ordered[: max(1, limit)]

    def notifications(
        self,
        *,
        findings: list[dict[str, Any]],
        approvals: list[dict[str, Any]],
        tasks: list[dict[str, Any]],
        limit: int = 60,
    ) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for approval in approvals:
            status = approval.get("status")
            if status == "pending":
                tone = "warning"
                read = False
                title = f"Approval pending: {approval.get('action')}"
            elif status == "denied":
                tone = "alert"
                read = True
                title = f"Approval denied: {approval.get('action')}"
            else:
                tone = "success"
                read = True
                title = f"Approval granted: {approval.get('action')}"
            records.append(
                {
                    "id": f"ntf-{approval.get('id')}",
                    "title": _clip(title, 160),
                    "body": _clip(approval.get("reason"), 300),
                    "tone": tone,
                    "source": "autonomy",
                    "read": read,
                    "createdAt": approval.get("decidedAt") or approval.get("requestedAt") or "",
                }
            )

        for finding in findings:
            if finding.get("status") != "open":
                continue
            severity = finding.get("severity")
            records.append(
                {
                    "id": f"ntf-{finding.get('id')}",
                    "title": _clip(finding.get("title"), 160),
                    "body": _clip(finding.get("description"), 300),
                    "tone": "alert" if severity in {"critical", "high"} else "warning",
                    "source": "findings",
                    "read": False,
                    "createdAt": finding.get("createdAt") or "",
                }
            )

        for task in tasks:
            status = task.get("status")
            if status not in {"blocked", "done"}:
                continue
            records.append(
                {
                    "id": f"ntf-task-{task.get('id')}",
                    "title": _clip(
                        f"Task {'blocked' if status == 'blocked' else 'completed'}: {task.get('title')}",
                        160,
                    ),
                    "body": _clip(task.get("description"), 300),
                    "tone": "warning" if status == "blocked" else "success",
                    "source": "plans",
                    "read": status == "done",
                    "createdAt": task.get("updatedAt") or "",
                }
            )

        records.sort(key=lambda r: _ts_sort_key(r, "createdAt"), reverse=True)
        return records[: max(1, limit)]
