"""Chat history store — persistent conversation sessions for the history window.

A lightweight, local-first store backing the Claude-style " past conversations"
UX in the web chat: named sessions the operator can reopen, rename, search
and delete, synced server-side so history follows the user across devices.

Design notes:
- One JSON document on disk (``data/chat_history.json`` by default, path from
  ``NEXUS_HISTORY_PATH`` via container config). Writes are atomic
  (tmp file + ``os.replace``) so a crash mid-write never corrupts history.
- ``path=None`` gives a pure in-memory store (tests, ephemeral deploys).
- Every session is owned by ``(tenant_id, user_id)``; all lookups are scoped
  by owner so one identity can never read another's conversations.
- Bounded growth: per-owner session cap and per-session message cap with
  oldest-first pruning keep the file small forever.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nexus.domain.ports.conversation_store import ConversationStore

logger = logging.getLogger("nexus.chat_history")

MAX_SESSIONS_PER_OWNER = 200
MAX_MESSAGES_PER_SESSION = 500
TITLE_MAX_CHARS = 80

_VALID_ROLES = {"user", "assistant", "system", "nexus"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _derive_title(messages: list[dict[str, Any]]) -> str:
    """Claude-style auto title: first user message, trimmed to a label."""
    for msg in messages:
        if msg.get("role") == "user" and str(msg.get("content") or "").strip():
            text = " ".join(str(msg["content"]).split())
            return text[:TITLE_MAX_CHARS].rstrip() + ("…" if len(text) > TITLE_MAX_CHARS else "")
    return "New conversation"


def _is_ephemeral_error_message(raw: dict[str, Any]) -> bool:
    """True when a caller marked a message as an error/ephemeral reply that must not be persisted."""
    if raw.get("is_error") or raw.get("ephemeral"):
        return True
    meta = raw.get("metadata")
    if isinstance(meta, dict) and (meta.get("is_error") or meta.get("ephemeral")):
        return True
    return False


def _normalize_message(raw: dict[str, Any]) -> dict[str, Any]:
    role = str(raw.get("role") or "user").lower()
    if role not in _VALID_ROLES:
        role = "user"
    # The cortex emits "nexus" for assistant turns; the UI speaks "assistant".
    if role == "nexus":
        role = "assistant"
    msg: dict[str, Any] = {
        "id": str(raw.get("id") or uuid.uuid4()),
        "role": role,
        "content": str(raw.get("content") or ""),
        "timestamp": str(raw.get("timestamp") or _now_iso()),
    }
    if raw.get("model"):
        msg["model"] = str(raw["model"])
    if raw.get("tools_used"):
        msg["tools_used"] = [str(t) for t in raw["tools_used"]]
    return msg


def _collapse_duplicate_turns(session_id: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop the earlier copy of a turn that two writers stored twice.

    The chat stream persists each exchange through the session manager (ids
    ``"{session_id}:u:N:..."`` / ``":a:N:..."``) and the web client appends the
    same exchange through ``/api/history`` (ids minted in the browser). Both
    land in this store, so every prompt and answer was stored twice: the
    history drawer showed each turn twice, the message cap only held half its
    turns, and rewinding by position cut the wrong place.

    Only an adjacent pair whose ids carry the generated prefix is dropped, and
    only when the following pair has identical roles and content. A genuinely
    repeated exchange is typed by the operator, so both copies carry client ids
    and are left alone.
    """
    user_prefix = f"{session_id}:u:"
    assistant_prefix = f"{session_id}:a:"
    kept: list[dict[str, Any]] = []
    index = 0
    while index < len(messages):
        can_collapse = (
            index + 3 < len(messages)
            and str(messages[index].get("id") or "").startswith(user_prefix)
            and str(messages[index + 1].get("id") or "").startswith(assistant_prefix)
            and messages[index].get("role") == "user"
            and messages[index + 1].get("role") == "assistant"
            and messages[index + 2].get("role") == "user"
            and messages[index + 3].get("role") == "assistant"
            and messages[index].get("content") == messages[index + 2].get("content")
            and messages[index + 1].get("content") == messages[index + 3].get("content")
        )
        if can_collapse:
            index += 2  # keep the browser copy, drop the generated one
            continue
        kept.append(messages[index])
        index += 1
    return kept


class ChatHistoryStore(ConversationStore):
    """Thread-safe session store with optional JSON-file persistence."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._loaded = False

    # ── persistence internals ──────────────────────────────────────────── #

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            sessions = data.get("sessions") if isinstance(data, dict) else None
            if isinstance(sessions, dict):
                self._sessions = {str(k): v for k, v in sessions.items() if isinstance(v, dict)}
        except Exception as exc:  # a corrupt history file must never break chat
            logger.warning("chat history file unreadable (%s); backing up before starting empty", exc)
            try:
                backup = self._path.with_suffix(f"{self._path.suffix}.corrupt-{int(time.time())}")
                os.replace(self._path, backup)
                logger.warning("backed up unreadable chat history to %s", backup)
            except OSError:
                pass
            self._sessions = {}

    def _flush_locked(self) -> None:
        if self._path is None:
            return
        tmp_name: str | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self._path.parent),
                prefix=f".{self._path.stem}_",
                suffix=".tmp",
            )
            # Compact separators: the transcript is one document rewritten on
            # every append, so the bytes spent on indentation are paid again
            # each turn (a 1.3 MB file was ~30% pure whitespace).
            payload = json.dumps(
                {"sessions": self._sessions},
                separators=(",", ":"),
                ensure_ascii=False,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(tmp_name, self._path)
            tmp_name = None
        except Exception as exc:
            logger.warning("failed to persist chat history: %s", exc)
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    # ── helpers ────────────────────────────────────────────────────────── #

    @staticmethod
    def _owned(session: dict[str, Any], user_id: str, tenant_id: str) -> bool:
        return session.get("user_id") == user_id and session.get("tenant_id") == tenant_id

    @staticmethod
    def _summary(session: dict[str, Any]) -> dict[str, Any]:
        messages = _collapse_duplicate_turns(str(session.get("id") or ""), session.get("messages") or [])
        preview = ""
        for msg in reversed(messages):
            if str(msg.get("content") or "").strip():
                preview = " ".join(str(msg["content"]).split())[:140]
                break
        return {
            "id": session["id"],
            "title": session.get("title") or "New conversation",
            "model": session.get("model"),
            "created_at": session["created_at"],
            "updated_at": session["updated_at"],
            "message_count": len(messages),
            "preview": preview,
        }

    def _prune_owner_locked(self, user_id: str, tenant_id: str) -> None:
        owned = [s for s in self._sessions.values() if self._owned(s, user_id, tenant_id)]
        if len(owned) <= MAX_SESSIONS_PER_OWNER:
            return
        owned.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
        for stale in owned[MAX_SESSIONS_PER_OWNER:]:
            self._sessions.pop(stale["id"], None)

    def _get_owned_locked(self, session_id: str, user_id: str, tenant_id: str) -> dict[str, Any] | None:
        session = self._sessions.get(session_id)
        if session is None or not self._owned(session, user_id, tenant_id):
            return None
        return session

    # ── public API ─────────────────────────────────────────────────────── #

    def create_session(
        self,
        user_id: str,
        tenant_id: str = "default",
        title: str | None = None,
        model: str | None = None,
        session_id: str | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._ensure_loaded()
            if session_id and (existing := self._get_owned_locked(session_id, user_id, tenant_id)):
                return dict(existing)
            requested_id = session_id
            if requested_id and requested_id in self._sessions:
                # The ID belongs to another owner. Never overwrite their
                # conversation; issue this caller a fresh session ID instead.
                requested_id = str(uuid.uuid4())
            normalized = [
                _normalize_message(m) for m in (messages or []) if not _is_ephemeral_error_message(m)
            ]
            now = _now_iso()
            session = {
                "id": requested_id or str(uuid.uuid4()),
                "user_id": user_id,
                "tenant_id": tenant_id,
                "title": (title or _derive_title(normalized))[:TITLE_MAX_CHARS],
                "model": model,
                "created_at": now,
                "updated_at": now,
                "messages": normalized[-MAX_MESSAGES_PER_SESSION:],
            }
            self._sessions[session["id"]] = session
            self._prune_owner_locked(user_id, tenant_id)
            self._flush_locked()
            return dict(session)

    def list_sessions(
        self,
        user_id: str,
        tenant_id: str = "default",
        query: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_loaded()
            owned = [s for s in self._sessions.values() if self._owned(s, user_id, tenant_id)]
            if query:
                needle = query.lower()
                owned = [
                    s
                    for s in owned
                    if needle in str(s.get("title") or "").lower()
                    or any(needle in str(m.get("content") or "").lower() for m in s.get("messages") or [])
                ]
            owned.sort(key=lambda s: s.get("updated_at", ""), reverse=True)
            return [self._summary(s) for s in owned[: max(1, min(limit, 200))]]

    def get_session(self, session_id: str, user_id: str, tenant_id: str = "default") -> dict[str, Any] | None:
        with self._lock:
            self._ensure_loaded()
            session = self._get_owned_locked(session_id, user_id, tenant_id)
            if session is None:
                return None
            view = dict(session)
            view["messages"] = _collapse_duplicate_turns(session_id, session["messages"])
            return view

    def append_messages(
        self,
        session_id: str,
        user_id: str,
        tenant_id: str = "default",
        messages: list[dict[str, Any]] | None = None,
        model: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any] | None:
        """Append turns; auto-creates the session if this is its first turn."""
        with self._lock:
            self._ensure_loaded()
            session = self._get_owned_locked(session_id, user_id, tenant_id)
            normalized = [
                _normalize_message(m) for m in (messages or []) if not _is_ephemeral_error_message(m)
            ]
            if session is None:
                if session_id in self._sessions:
                    return None  # exists but owned by someone else
                now = _now_iso()
                session = {
                    "id": session_id,
                    "user_id": user_id,
                    "tenant_id": tenant_id,
                    "title": (title or _derive_title(normalized))[:TITLE_MAX_CHARS],
                    "model": model,
                    "created_at": now,
                    "updated_at": now,
                    "messages": [],
                }
                self._sessions[session_id] = session
                self._prune_owner_locked(user_id, tenant_id)

            seen = {m["id"] for m in session["messages"]}
            for msg in normalized:
                if msg["id"] not in seen:  # idempotent re-sync from the UI
                    session["messages"].append(msg)
                    seen.add(msg["id"])
            session["messages"] = _collapse_duplicate_turns(session_id, session["messages"])
            session["messages"] = session["messages"][-MAX_MESSAGES_PER_SESSION:]
            if model:
                session["model"] = model
            if title:
                session["title"] = title[:TITLE_MAX_CHARS]
            elif session.get("title") in (None, "", "New conversation"):
                session["title"] = _derive_title(session["messages"])[:TITLE_MAX_CHARS]
            session["updated_at"] = _now_iso()
            self._flush_locked()
            return dict(session)

    def truncate_from(
        self,
        session_id: str,
        user_id: str,
        tenant_id: str = "default",
        message_id: str | None = None,
        keep: int | None = None,
    ) -> dict[str, Any] | None:
        """Drop one message and every turn after it (the rewind behind "edit prompt").

        Anchored either by ``message_id`` (inclusive: the edited turn itself goes
        too, because the UI resends it) or by ``keep``, the number of leading
        messages to preserve. Returns the updated session, or ``None`` when the
        caller does not own the session or the anchor is unknown.
        """
        with self._lock:
            self._ensure_loaded()
            session = self._get_owned_locked(session_id, user_id, tenant_id)
            if session is None:
                return None
            messages = _collapse_duplicate_turns(session_id, session["messages"])
            if keep is not None:
                cut = max(0, min(int(keep), len(messages)))
            elif message_id is not None:
                found = next(
                    (i for i, msg in enumerate(messages) if msg.get("id") == message_id),
                    None,
                )
                if found is None:
                    return None
                cut = found
            else:
                return None
            session["messages"] = messages[:cut]
            session["updated_at"] = _now_iso()
            self._flush_locked()
            return dict(session)

    def rename_session(
        self, session_id: str, title: str, user_id: str, tenant_id: str = "default"
    ) -> dict[str, Any] | None:
        with self._lock:
            self._ensure_loaded()
            session = self._get_owned_locked(session_id, user_id, tenant_id)
            if session is None:
                return None
            session["title"] = title.strip()[:TITLE_MAX_CHARS] or session["title"]
            session["updated_at"] = _now_iso()
            self._flush_locked()
            return dict(session)

    def delete_session(self, session_id: str, user_id: str, tenant_id: str = "default") -> bool:
        with self._lock:
            self._ensure_loaded()
            if self._get_owned_locked(session_id, user_id, tenant_id) is None:
                return False
            self._sessions.pop(session_id, None)
            self._flush_locked()
            return True

    def clear(self, user_id: str, tenant_id: str = "default") -> int:
        """Delete every session of one owner. Returns how many were removed."""
        with self._lock:
            self._ensure_loaded()
            doomed = [sid for sid, s in self._sessions.items() if self._owned(s, user_id, tenant_id)]
            for sid in doomed:
                self._sessions.pop(sid, None)
            if doomed:
                self._flush_locked()
            return len(doomed)

    # ------------------------------------------------------------------
    # ConversationStore port - the cortex's durable transcript home
    # ------------------------------------------------------------------

    def append_turns(
        self,
        session_id: str,
        user_id: str,
        tenant_id: str,
        turns: list[dict[str, Any]],
        *,
        model: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any] | None:
        """Port implementation; ``turns`` are the same rows ``append_messages`` takes."""
        return self.append_messages(
            session_id,
            user_id,
            tenant_id,
            messages=turns,
            model=model,
            title=title,
        )

    async def append_messages_async(
        self,
        session_id: str,
        user_id: str,
        tenant_id: str,
        *,
        messages: list[dict[str, Any]],
        model: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any] | None:
        """``append_messages`` without blocking the event loop.

        Every append rewrites the whole history document, so doing it inline in
        an ``async def`` stalls every other request for the duration of the
        write. The store's own lock still serializes concurrent turns.
        """
        return await asyncio.to_thread(
            self.append_messages,
            session_id,
            user_id,
            tenant_id,
            messages=messages,
            model=model,
            title=title,
        )

    async def append_turns_async(
        self,
        session_id: str,
        user_id: str,
        tenant_id: str,
        turns: list[dict[str, Any]],
        *,
        model: str | None = None,
        title: str | None = None,
    ) -> dict[str, Any] | None:
        """Async variant of ``append_turns`` (see ``append_messages_async``)."""
        return await self.append_messages_async(
            session_id,
            user_id,
            tenant_id,
            messages=turns,
            model=model,
            title=title,
        )

    def load_turns(
        self,
        session_id: str,
        user_id: str,
        tenant_id: str,
        *,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Port implementation; oldest-first, optionally the last ``limit`` rows."""
        session = self.get_session(session_id, user_id, tenant_id)
        if session is None:
            return []
        rows = list(session.get("messages") or [])
        return rows[-limit:] if limit and limit > 0 else rows

    def session_exists(self, session_id: str, user_id: str, tenant_id: str) -> bool:
        return self.get_session(session_id, user_id, tenant_id) is not None
