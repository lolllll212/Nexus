"""OpenAI-compatible API surface.

NEXUS *consumes* OpenAI-compatible providers, but until now it did not
*expose* one. This router closes that gap: any client that speaks the
OpenAI Chat Completions protocol - the official SDK, LangChain, LlamaIndex,
Continue, Aider, a chat UI, a shell script - can point at NEXUS and get the
conscious loop, not just a language model.

The difference from a plain LLM endpoint is the point of the whole exercise:
a request here runs NEXUS's ReAct loop, so the answer may have been produced
by a web search against the private SearXNG instance, by a memory recall, or
by a tool in the sandbox. The OpenAI shape is the transport; NEXUS is still
the brain behind it.

    POST /v1/chat/completions   -> a full conscious-loop turn
    GET  /v1/models             -> the models a client may ask for

Authentication is the usual NEXUS contract: `Authorization: Bearer <key>` or
`X-API-Key: <key>`, with the key present in `NEXUS_API_KEYS`. The same
per-identity rate limit and per-tenant daily quota as `/v1/chat` apply,
because the endpoint runs exactly the same loop.

Two NEXUS-specific fields ride along in the response so a client can see
what actually happened:

- `nexus.session_id` - pass it back as `session_id` to continue the thread;
- `nexus.tools_used`, `nexus.memories_recalled`, `nexus.thought_count` - what
  the brain did to produce the answer.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from nexus.domain.value_objects.identity import Identity
from nexus.infrastructure.adapters.execution.extended_tools import set_execution_context
from nexus.infrastructure.api.dependencies import (
    get_container,
    require_identity,
    require_quota,
    require_rate_limit,
)
from nexus.infrastructure.di.container import Container

router = APIRouter(
    prefix="/v1",
    tags=["openai-compat"],
    dependencies=[
        Depends(require_identity),
        Depends(require_rate_limit("chat")),
        Depends(require_quota("chat")),
    ],
)

# The model name a client sends to ask for NEXUS itself. The provider model
# that actually answered (e.g. nvidia/nemotron-3.5-lightning-30b-a3b) is
# reported back in the response.
NEXUS_MODEL = "nexus"


class ChatMessage(BaseModel):
    """One OpenAI chat message."""

    role: Literal["system", "developer", "user", "assistant", "tool"]
    content: str | list[dict[str, Any]] | None = None


class ChatCompletionRequest(BaseModel):
    """The OpenAI Chat Completions request, plus a few NEXUS extensions."""

    model: str = NEXUS_MODEL
    messages: list[ChatMessage] = Field(default_factory=list)
    temperature: float | None = None
    max_tokens: int | None = None
    top_p: float | None = None
    stream: bool = False
    stop: str | list[str] | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: str | dict[str, Any] | None = None
    user: str | None = None
    # NEXUS extensions. `session_id` keeps the thread; `mode` picks the
    # specialist ("general" or a coding focus).
    session_id: str | None = None
    mode: str = "general"
    effort: Literal["auto", "fast", "balanced", "deep", "max"] = "auto"


def _text_of(content: str | list[dict[str, Any]] | None) -> str:
    """Flatten OpenAI's string-or-parts content into plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for part in content:
        if isinstance(part, dict):
            text = part.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "\n".join(parts)


def _split_messages(messages: list[ChatMessage]) -> tuple[str, str]:
    """Split an OpenAI conversation into ``(system_prompt, message)``.

    System (and developer) messages become the system prompt. The final user
    message is the request. Earlier turns are rendered as a transcript, because
    an OpenAI client resends the whole history on every call and NEXUS would
    otherwise only see the last turn - unless the caller keeps a
    ``session_id``, in which case NEXUS already remembers the thread.
    """
    system_parts: list[str] = []
    turns: list[tuple[str, str]] = []
    for message in messages:
        text = _text_of(message.content).strip()
        if not text:
            continue
        if message.role in ("system", "developer"):
            system_parts.append(text)
            continue
        turns.append((message.role, text))

    if not turns:
        return "\n\n".join(system_parts), ""

    last_role, last_text = turns[-1]
    if last_role not in ("user", "tool"):
        # A trailing assistant message is not a request; keep it as context.
        last_text = ""
    history = turns[:-1] if last_role in ("user", "tool") else turns

    if history:
        transcript = "\n".join(f"{role}: {text}" for role, text in history)
        message_text = f"Conversation so far:\n{transcript}\n\nuser: {last_text}"
    else:
        message_text = last_text

    return "\n\n".join(system_parts), message_text


def _usage_of(usage_records: list[dict[str, Any]] | None) -> dict[str, int]:
    """Fold NEXUS's per-provider usage records into OpenAI's usage shape."""
    prompt = completion = 0
    for record in usage_records or []:
        if not isinstance(record, dict):
            continue
        prompt += int(record.get("prompt_tokens") or 0)
        completion += int(record.get("completion_tokens") or 0)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


def _completion(
    *,
    model: str,
    answer: str,
    session_id: str | None,
    tools_used: list[str],
    memories_recalled: int,
    thought_count: int,
    usage: list[dict[str, Any]] | None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build an OpenAI Chat Completions response body."""
    payload: dict[str, Any] = {
        "id": f"chatcmpl-{uuid.uuid4().hex}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": answer},
                "finish_reason": "stop",
            }
        ],
        "usage": _usage_of(usage),
        "nexus": {
            "session_id": session_id,
            "tools_used": tools_used,
            "memories_recalled": memories_recalled,
            "thought_count": thought_count,
        },
    }
    if extra:
        payload["nexus"].update(extra)
    return payload


def _chunk(
    *,
    completion_id: str,
    created: int,
    model: str,
    delta: dict[str, Any],
    finish_reason: str | None = None,
    extra: dict[str, Any] | None = None,
) -> str:
    """Build one SSE frame of an OpenAI streaming response."""
    body: dict[str, Any] = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
    }
    if extra:
        body["nexus"] = extra
    return f"data: {json.dumps(body)}\n\n"


def _bind_caller(identity: Identity) -> None:
    """Bind tool approval checks to the authenticated caller, never the prompt."""
    role = getattr(identity.role, "value", identity.role)
    set_execution_context({"tenant_id": identity.tenant_id, "actor": identity.user_id, "role": str(role)})


def _provider_model(container: Container) -> str | None:
    """The provider model NEXUS is configured to answer with, if any."""
    return getattr(getattr(container, "config", None), "nim_model", None)


def _extra_meta(container: Container) -> dict[str, Any] | None:
    """Extra NEXUS metadata worth reporting alongside a completion."""
    provider_model = _provider_model(container)
    return {"provider_model": provider_model} if provider_model else None


@router.post("/chat/completions")
async def chat_completions(
    req: ChatCompletionRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """Run a conscious-loop turn and answer in the OpenAI Chat Completions shape."""
    system_prompt, message = _split_messages(req.messages)
    if not message.strip():
        return _completion(
            model=req.model,
            answer="No user message was supplied.",
            session_id=req.session_id,
            tools_used=[],
            memories_recalled=0,
            thought_count=0,
            usage=None,
        )

    _bind_caller(identity)
    started = time.perf_counter()
    try:
        if req.stream:
            return await _stream_completion(
                req=req,
                identity=identity,
                container=container,
                message=message,
                system_prompt=system_prompt or None,
            )

        result = await container.process_message.execute(
            user_id=identity.user_id,
            message=message,
            session_id=req.session_id,
            stream=False,
            tenant_id=identity.tenant_id,
            system_prompt=system_prompt or None,
            mode=req.mode,
            effort=req.effort,
            tool_choice=_tool_choice(req.tool_choice),
        )
    finally:
        set_execution_context(None)

    extra = _extra_meta(container) or {}
    extra["duration_ms"] = int((time.perf_counter() - started) * 1000)
    return _completion(
        model=req.model,
        answer=result.response,
        session_id=result.session_id,
        tools_used=list(result.tools_used),
        memories_recalled=result.memories_recalled,
        thought_count=len(result.thoughts),
        usage=result.usage,
        extra=extra,
    )


def _tool_choice(tool_choice: str | dict[str, Any] | None) -> str:
    """Map OpenAI's tool_choice onto NEXUS's `auto` / `none` / `required`."""
    if isinstance(tool_choice, str):
        lowered = tool_choice.strip().lower()
        if lowered in ("none", "required", "auto"):
            return lowered
        return "auto"
    if isinstance(tool_choice, dict):
        # An explicit function selection means "use a tool".
        return "required"
    return "auto"


async def _stream_completion(
    *,
    req: ChatCompletionRequest,
    identity: Identity,
    container: Container,
    message: str,
    system_prompt: str | None,
):
    """Stream a conscious-loop turn as OpenAI SSE chunks."""
    completion_id = f"chatcmpl-{uuid.uuid4().hex}"
    created = int(time.time())
    model = req.model

    async def event_stream():
        yield _chunk(
            completion_id=completion_id,
            created=created,
            model=model,
            delta={"role": "assistant", "content": ""},
        )

        queue: asyncio.Queue = asyncio.Queue()

        async def sink(event: dict) -> None:
            await queue.put(event)

        task = asyncio.create_task(
            container.process_message.execute(
                user_id=identity.user_id,
                message=message,
                session_id=req.session_id,
                stream=True,
                tenant_id=identity.tenant_id,
                system_prompt=system_prompt,
                on_event=sink,
                mode=req.mode,
                effort=req.effort,
                tool_choice=_tool_choice(req.tool_choice),
            )
        )

        answer_sent = False
        nexus_meta: dict[str, Any] = {}
        failure: str | None = None
        try:
            while True:
                if task.done() and queue.empty():
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.25)
                except asyncio.TimeoutError:
                    if task.done():
                        break
                    continue

                kind = event.get("type")
                if kind == "answer":
                    text = str(event.get("content") or "")
                    if text and not answer_sent:
                        answer_sent = True
                        yield _chunk(
                            completion_id=completion_id,
                            created=created,
                            model=model,
                            delta={"content": text},
                        )
                else:
                    # Thoughts, tool calls and observations have no OpenAI
                    # equivalent. They ride along in the chunk so nothing is
                    # lost - clients ignore fields they do not know.
                    yield _chunk(
                        completion_id=completion_id,
                        created=created,
                        model=model,
                        delta={},
                        extra={"event": event},
                    )

            # The task's result is authoritative: it carries the final answer
            # and the session id even when no "answer" event was emitted.
            try:
                result = await task
            except Exception as exc:  # noqa: BLE001 - reported to the client
                failure = f"{type(exc).__name__}: {exc}"
            else:
                nexus_meta = {
                    "session_id": result.session_id,
                    "tools_used": list(result.tools_used),
                    "memories_recalled": result.memories_recalled,
                    "thought_count": len(result.thoughts),
                }
                provider_model = _provider_model(container)
                if provider_model:
                    nexus_meta["provider_model"] = provider_model
                if not answer_sent and result.response:
                    answer_sent = True
                    yield _chunk(
                        completion_id=completion_id,
                        created=created,
                        model=model,
                        delta={"content": result.response},
                    )
        finally:
            if not task.done():
                task.cancel()

        if failure:
            yield _chunk(
                completion_id=completion_id,
                created=created,
                model=model,
                delta={},
                extra={"error": failure},
            )

        yield _chunk(
            completion_id=completion_id,
            created=created,
            model=model,
            delta={},
            finish_reason="stop",
            extra=nexus_meta or None,
        )
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.get("/models")
async def list_models(
    container: Container = Depends(get_container),
) -> dict[str, Any]:
    """The models a client may ask for, in the OpenAI list shape."""
    created = int(time.time())
    data: list[dict[str, Any]] = [
        {
            "id": NEXUS_MODEL,
            "object": "model",
            "created": created,
            "owned_by": "nexus",
            "description": "The NEXUS conscious loop: reasoning, tools, memory and web search.",
        }
    ]

    provider_model = _provider_model(container)
    if provider_model and provider_model != NEXUS_MODEL:
        data.append(
            {
                "id": provider_model,
                "object": "model",
                "created": created,
                "owned_by": "nvidia-nim",
                "description": "The provider model NEXUS is configured to answer with.",
            }
        )

    return {"object": "list", "data": data}
