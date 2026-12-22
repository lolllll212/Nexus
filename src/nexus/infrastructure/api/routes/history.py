"""
Chat History API — server-side conversation sessions for the history window.

Backs the Claude-style "past conversations" drawer in the web chat:
list / create / open / rename / delete named sessions, each holding the
full user+assistant transcript. Storage lives in
`ChatHistoryStore` (file-backed JSON, see adapters/persistence); this layer
is a thin adapter that scopes every operation to the verified identity.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.api.dependencies import get_container, require_identity
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/api/history",
    tags=["chat-history"],
    dependencies=[Depends(require_identity)],
)


class HistoryMessageIn(BaseModel):
    id: str | None = None
    role: str = "user"  # user | assistant | system
    content: str = ""
    timestamp: str | None = None
    model: str | None = None
    tools_used: list[str] | None = None
    is_error: bool | None = None
    ephemeral: bool | None = None


class CreateSessionRequest(BaseModel):
    title: str | None = None
    model: str | None = None
    session_id: str | None = None
    messages: list[HistoryMessageIn] | None = None


class AppendMessagesRequest(BaseModel):
    messages: list[HistoryMessageIn] = Field(default_factory=list)
    model: str | None = None
    title: str | None = None


class RenameSessionRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class RewindRequest(BaseModel):
    """Drop the tail of a conversation so an edited prompt can be resent.

    Exactly one anchor is required: ``message_id`` removes that message and
    everything after it, ``keep`` preserves the first ``keep`` messages.
    """

    message_id: str | None = Field(default=None, min_length=1)
    keep: int | None = Field(default=None, ge=0)


def _get_store(container: Container):
    store = getattr(container, "history_store", None)
    if store is None:
        # Fallback for containers built before history wiring (e.g. test
        # fakes): a process-local in-memory store attached to the container.
        from nexus.infrastructure.adapters.persistence.chat_history_store import ChatHistoryStore

        store = ChatHistoryStore(path=None)
        container.history_store = store
    return store


def _messages(payload: list[HistoryMessageIn] | None) -> list[dict[str, Any]]:
    return [m.model_dump(exclude_none=True) for m in (payload or [])]


@router.get("/sessions")
async def list_sessions(
    q: str | None = None,
    limit: int = 50,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """List the caller's conversation sessions, newest activity first."""
    store = _get_store(container)
    sessions = store.list_sessions(identity.user_id, identity.tenant_id, query=q, limit=limit)
    return {"sessions": sessions, "count": len(sessions)}


@router.post("/sessions", status_code=201)
async def create_session(
    req: CreateSessionRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    store = _get_store(container)
    session = store.create_session(
        user_id=identity.user_id,
        tenant_id=identity.tenant_id,
        title=req.title,
        model=req.model,
        session_id=req.session_id,
        messages=_messages(req.messages),
    )
    return {"session": session}


@router.delete("/sessions")
async def clear_sessions(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Delete every session belonging to the caller."""
    store = _get_store(container)
    deleted = store.clear(identity.user_id, identity.tenant_id)
    return {"deleted": deleted}


@router.get("/export")
async def export_all_sessions(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Export all of the caller's conversations as a portable JSON bundle."""
    store = _get_store(container)
    summaries = store.list_sessions(identity.user_id, identity.tenant_id, limit=200)
    sessions: list[dict[str, Any]] = []
    total_messages = 0
    for summary in summaries:
        full = store.get_session(str(summary["id"]), identity.user_id, identity.tenant_id)
        if full is None:
            continue
        messages = list(full.get("messages") or [])
        total_messages += len(messages)
        sessions.append(
            {
                "id": full["id"],
                "title": full.get("title") or "Untitled conversation",
                "model": full.get("model"),
                "created_at": full.get("created_at"),
                "updated_at": full.get("updated_at"),
                "messages": messages,
            }
        )
    return {
        "format": "nexus-history-bundle",
        "version": 1,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "session_count": len(sessions),
        "message_count": total_messages,
        "sessions": sessions,
    }


@router.get("/sessions/{session_id}/export")
async def export_session(
    session_id: str,
    format: Literal["json", "md"] = Query(default="md"),
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> Response:
    """Download a single conversation transcript as Markdown or JSON."""
    store = _get_store(container)
    session = store.get_session(session_id, identity.user_id, identity.tenant_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    raw_title = str(session.get("title") or "conversation")
    slug = re.sub(r"[^a-z0-9]+", "-", raw_title.lower()).strip("-")[:48] or "conversation"
    if format == "json":
        payload = json.dumps(session, indent=2, ensure_ascii=False)
        return Response(
            content=payload,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{slug}.json"'},
        )
    lines = [
        f"# {raw_title}",
        "",
        f"- Session: `{session['id']}`",
        f"- Updated: {session.get('updated_at') or ''}",
        "",
    ]
    for msg in session.get("messages") or []:
        role = str(msg.get("role") or "user").capitalize()
        ts = str(msg.get("timestamp") or "")
        header = f"## {role}" + (f" ({ts})" if ts else "")
        lines.extend([header, "", str(msg.get("content") or ""), ""])
    return Response(
        content="\n".join(lines),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{slug}.md"'},
    )


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    store = _get_store(container)
    session = store.get_session(session_id, identity.user_id, identity.tenant_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"session": session}


@router.post("/sessions/{session_id}/messages")
async def append_messages(
    session_id: str,
    req: AppendMessagesRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Append turns to a session (auto-created on its first turn).

    Message ids make this idempotent, so the UI can safely re-sync a whole
    transcript without duplicating turns.
    """
    store = _get_store(container)
    append_async = getattr(store, "append_messages_async", None)
    if callable(append_async):
        # Rewriting the whole transcript document must not block the loop.
        session = await append_async(
            session_id,
            identity.user_id,
            identity.tenant_id,
            messages=_messages(req.messages),
            model=req.model,
            title=req.title,
        )
    else:
        session = store.append_messages(
            session_id,
            identity.user_id,
            identity.tenant_id,
            messages=_messages(req.messages),
            model=req.model,
            title=req.title,
        )
    if session is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"session": session}


@router.post("/sessions/{session_id}/rewind")
async def rewind_session(
    session_id: str,
    req: RewindRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """Drop a message and everything after it — the server side of "edit prompt".

    Claude-style editing resends the edited turn, so the original turn and every
    answer that followed it must disappear from the stored transcript too. Without
    this, reopening the conversation resurrects the turns the operator retracted.
    """
    if (req.message_id is None) == (req.keep is None):
        raise HTTPException(status_code=422, detail="Provide exactly one of message_id or keep.")
    store = _get_store(container)
    session = store.truncate_from(
        session_id,
        identity.user_id,
        identity.tenant_id,
        message_id=req.message_id,
        keep=req.keep,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="Conversation or message not found.")
    return {"session": session}


@router.patch("/sessions/{session_id}")
async def rename_session(
    session_id: str,
    req: RenameSessionRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    store = _get_store(container)
    session = store.rename_session(session_id, req.title, identity.user_id, identity.tenant_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"session": session}


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    store = _get_store(container)
    if not store.delete_session(session_id, identity.user_id, identity.tenant_id):
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"deleted": True, "id": session_id}
