"""
Chat API - the conscious loop's entry point.

This layer is a THIN adapter. It parses HTTP, calls the ProcessMessage
use case, and serializes the result. Zero business logic lives here.

Identity comes from the verified bearer token (dependencies.require_identity);
the body no longer accepts a client-supplied user_id.

Multimodal (P3):
  - `image_urls`: attached to the user turn as vision content blocks.
  - `audio`: a base64 data URI (`data:audio/<mime>;base64,...`) transcribed via
    the SpeechToText adapter and used as (or prefixed to) the message text.
  - `voice`: when set, the response is synthesized to speech via TextToSpeech
    and returned as an audio data URI.

Model changer + Claude-style capabilities:
  - `model`: `"auto"` (default) uses the configured cortex LLM. Any NVIDIA
    NIM model id from `GET /api/models` runs THIS request on a fresh provider
    instance bound to that model — the shared container provider is never
    mutated, so concurrent requests cannot bleed models into each other.
  - `extended_thinking`: instructs step-by-step reasoning and returns the
    `thinking` trace (streamed as `thought` events on the SSE endpoint).
  - `deep_research`: multi-source, evidence-citing research behaviour.
  - `artifacts`: deliverables (code/documents) rendered as artifacts.

"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from nexus.domain.value_objects.execution_quality import (
    ExecutionProfile,
    build_execution_profile,
)
from nexus.domain.value_objects.identity import Identity
from nexus.domain.value_objects.schema import JSONSchema
from nexus.infrastructure.adapters.execution.extended_tools import set_execution_context
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    RETIRED_NIM_MODELS,
    NvidiaNimProvider,
    get_cached_nim_model_ids,
    select_nim_model_for_profile,
)
from nexus.infrastructure.api.dependencies import (
    get_container,
    require_identity,
    require_quota,
    require_rate_limit,
)
from nexus.infrastructure.di.container import Container

#: Vision routing for image turns. Verified against the live NIM key: this
#: model answers an image prompt in ~2.6 s, while the Llama 3.2 90B vision
#: model needs ~46 s and overruns the provider's 120 s timeout once the ReAct
#: loop adds context.
VISION_NIM_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"

router = APIRouter(
    prefix="/v1/chat",
    tags=["chat"],
    dependencies=[
        Depends(require_identity),
        Depends(require_rate_limit("chat")),
        Depends(require_quota("chat")),
    ],
)

logger = logging.getLogger("nexus.chat.api")

# Interval between SSE heartbeat comments while the ReAct task is alive but
# silent (a Deep/Max-effort completion can take minutes). Comments keep the
# connection open without producing a client-visible event.
SSE_HEARTBEAT_SECONDS = 15.0

# Clarification-question rendezvous lives behind container.clarification_store
# (a ClarificationStore port) so application code never imports HTTP routes.


def _set_tool_execution_context(identity: Identity) -> None:
    """Bind tool approval checks to the authenticated caller, never the prompt."""
    role = getattr(identity.role, "value", identity.role)
    set_execution_context({"tenant_id": identity.tenant_id, "actor": identity.user_id, "role": str(role)})


class ChatRequest(BaseModel):
    message: str = Field("", min_length=0)
    session_id: str | None = None
    stream: bool = False
    image_urls: list[str] | None = None
    audio: str | None = None  # data URI: data:audio/<mime>;base64,...
    voice: str | None = None
    mode: str = "general"  # general, coding, or a coding-focus id
    coding_focus: Literal[
        "auto",
        "frontend",
        "c",
        "cpp",
        "rust",
        "python",
        "php",
        "html5",
        "xml",
        "ruby",
        "c++",
        "html",
        "front-end",
        "ui",
        "py",
        "rs",
        "cpp",
    ] = "auto"
    model: str | None = None  # "auto" (default) or specific model id
    effort: Literal["auto", "fast", "balanced", "deep", "max"] = "auto"
    extended_thinking: bool = False
    thinking_effort: Literal["auto", "low", "medium", "high", "max"] = "auto"
    deep_research: bool = False
    artifacts: bool = True
    # Structured output: single-shot JSON reply (no tools, no ReAct markers).
    response_format: Literal["text", "json_object", "json_schema"] = "text"
    json_schema: dict[str, Any] | None = None
    # Tool choice control: "auto" (default), "required", "none", or "any".
    tool_choice: Literal["auto", "required", "none", "any"] = "auto"


class QuestionResponseRequest(BaseModel):
    """User's response to a clarification question from Nexus."""

    session_id: str = Field(..., min_length=1)
    response_id: str = Field(..., min_length=1)
    answer: str = Field(..., min_length=0)


class EditPromptRequest(BaseModel):
    """Edit the system prompt for a session (edit-prompt feature)."""

    session_id: str = Field(..., min_length=1)
    system_prompt: str = Field(..., min_length=0)


class ChatResponse(BaseModel):
    response: str
    session_id: str
    tools_used: list
    memories_recalled: int
    thought_count: int
    audio: str | None = None  # data URI of synthesized speech (P3)
    model: str | None = None  # model that actually answered
    model_source: str | None = None  # "nexus-default" | "nvidia-nim"
    provider_status: str | None = None  # "live" | "simulation" | "configured"
    thinking: list[str] = []  # reasoning trace (extended_thinking only)
    response_id: str | None = None  # stable ID for /api/ai/feedback
    guardrail: dict[str, Any] | None = None  # safe input/output policy metadata
    context_sources: list[dict[str, Any]] = Field(default_factory=list)  # cited evidence provenance
    execution: dict[str, Any] | None = None  # adaptive effort/evidence profile
    quality: dict[str, Any] | None = None  # deterministic final-answer quality verdict
    coding: dict[str, Any] | None = None  # frontend/polyglot specialist profile
    artifacts: list[dict[str, Any]] = Field(default_factory=list)  # interactive deliverables
    usage: list[dict[str, Any]] = Field(default_factory=list)  # real provider token counts
    structured_output: dict[str, Any] | None = None  # set when response_format != text
    is_error: bool = False  # True when provider errored/rate-limited/degraded (not persisted)
    error_kind: str | None = (
        None  # rate_limit | llm_unavailable | empty_llm | degraded_fallback | structured_invalid
    )
    ephemeral: bool = False  # True when caller must not save this turn into durable history


def _parse_data_uri(data_uri: str) -> tuple[str, bytes]:
    """Split `data:<mime>;base64,<payload>` into (mime, bytes)."""
    head, _, payload = data_uri.partition(",")
    mime = head.removeprefix("data:").split(";")[0] or "audio/mpeg"
    try:
        return mime, base64.b64decode(payload, validate=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 audio data") from exc


@router.post("", response_model=ChatResponse)
async def chat(
    req: ChatRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> ChatResponse:
    message = await _prepare_message(req, container)
    request_effort = _request_effort(container, req)
    request_mode = _request_mode(req)
    llm_override, model_label, model_source, provider_status = _resolve_request_llm(
        container,
        req.model,
        message=message,
        effort=request_effort,
        mode=request_mode,
        extended_thinking=req.extended_thinking,
        deep_research=req.deep_research,
        has_images=bool(req.image_urls),
    )

    system_prompt = _coding_prompt(message) if request_mode != "general" else None
    system_prompt = _capability_system_prompt(system_prompt, req, effort=request_effort)

    if req.response_format != "text":
        if req.stream:
            raise HTTPException(
                status_code=400,
                detail="Structured output is a single JSON document; use stream=false",
            )
        if req.response_format == "json_schema":
            if not isinstance(req.json_schema, dict) or not req.json_schema:
                raise HTTPException(
                    status_code=422,
                    detail="json_schema is required when response_format='json_schema'",
                )
            schema = JSONSchema(
                type=str(req.json_schema.get("type", "object")),
                properties=dict(req.json_schema.get("properties", {}) or {}),
                required=list(req.json_schema.get("required", []) or []),
                description=str(req.json_schema.get("description", "")),
            )
            strict = True
        else:
            schema = JSONSchema(type="object", properties={}, required=[])
            strict = False

        _set_tool_execution_context(identity)
        try:
            structured_result = await container.process_message.execute_structured(
                user_id=identity.user_id,
                message=message,
                schema=schema,
                session_id=req.session_id,
                tenant_id=identity.tenant_id,
                system_prompt=system_prompt,
                llm=llm_override,
                strict=strict,
            )
        finally:
            set_execution_context(None)

        structured_audio = None
        if req.voice:
            audio_bytes = await container.text_to_speech.synthesize(structured_result.response, req.voice)
            structured_audio = _to_data_uri(audio_bytes, "audio/mpeg")

        return ChatResponse(
            response=structured_result.response,
            session_id=structured_result.session_id,
            tools_used=[],
            memories_recalled=structured_result.memories_recalled,
            thought_count=len(structured_result.thoughts),
            audio=structured_audio,
            model=model_label,
            model_source=model_source,
            provider_status=provider_status,
            thinking=[],
            response_id=getattr(structured_result, "response_id", None),
            guardrail=getattr(structured_result, "guardrail", None),
            context_sources=getattr(structured_result, "context_sources", []),
            execution=getattr(structured_result, "execution", None),
            quality=getattr(structured_result, "quality", None),
            coding=None,
            artifacts=[],
            usage=getattr(structured_result, "usage", []),
            structured_output=structured_result.structured,
            is_error=bool(getattr(structured_result, "is_error", False)),
            error_kind=getattr(structured_result, "error_kind", None),
            ephemeral=bool(getattr(structured_result, "is_error", False)),
        )

    _set_tool_execution_context(identity)
    try:
        result = await container.process_message.execute(
            user_id=identity.user_id,
            message=message,
            session_id=req.session_id,
            stream=req.stream,
            tenant_id=identity.tenant_id,
            image_urls=req.image_urls,
            system_prompt=system_prompt,
            llm=llm_override,
            effort=request_effort,
            mode=request_mode,
            tool_choice=req.tool_choice,
            thinking_effort=req.thinking_effort,
        )
    finally:
        set_execution_context(None)

    audio = None
    if req.voice:
        audio_bytes = await container.text_to_speech.synthesize(result.response, req.voice)
        audio = _to_data_uri(audio_bytes, "audio/mpeg")

    thinking: list[str] = []
    if req.extended_thinking:
        thinking = [
            cleaned for t in result.thoughts if (cleaned := _clean_thinking(str(getattr(t, "content", t))))
        ]

    return ChatResponse(
        response=result.response,
        session_id=result.session_id,
        tools_used=result.tools_used,
        memories_recalled=result.memories_recalled,
        thought_count=len(result.thoughts),
        audio=audio,
        model=model_label,
        model_source=model_source,
        provider_status=provider_status,
        thinking=thinking,
        response_id=getattr(result, "response_id", None),
        guardrail=getattr(result, "guardrail", None),
        context_sources=getattr(result, "context_sources", []),
        execution=getattr(result, "execution", None),
        quality=getattr(result, "quality", None),
        coding=_result_coding(result),
        artifacts=getattr(result, "artifacts", []),
        usage=getattr(result, "usage", []),
        is_error=bool(getattr(result, "is_error", False)),
        error_kind=getattr(result, "error_kind", None),
        ephemeral=bool(getattr(result, "is_error", False)),
    )


@router.post("/stream")
async def chat_stream(
    req: ChatRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """True SSE streaming — runs the full cognitive ReAct loop and emits events
    per thought, tool call, and observation as they happen, then the answer.

    Frame types: `start`, `thought`, `tool_call`, `observation`, `compaction`,
    `answer`, `done`, `error`. The `start` and `answer` frames carry `model`,
    `model_source` and `provider_status` from the model changer. Consume
    with `fetch`/SSE and render each reasoning step.
    """
    message = await _prepare_message(req, container)
    logger.info(
        "chat stream request: session=%s chars=%d preview=%r",
        req.session_id,
        len(message),
        message[:160],
    )
    request_effort = _request_effort(container, req)
    request_mode = _request_mode(req)
    llm_override, model_label, model_source, provider_status = _resolve_request_llm(
        container,
        req.model,
        message=message,
        effort=request_effort,
        mode=request_mode,
        extended_thinking=req.extended_thinking,
        deep_research=req.deep_research,
        has_images=bool(req.image_urls),
    )

    system_prompt = _coding_prompt(message) if request_mode != "general" else None
    system_prompt = _capability_system_prompt(system_prompt, req, effort=request_effort)

    model_meta = {
        "model": model_label,
        "model_source": model_source,
        "provider_status": provider_status,
        "effort": request_effort,
        "mode": request_mode,
        "coding_focus": _request_coding_focus(req),
    }

    async def event_generator():
        yield f"data: {json.dumps({'type': 'start', 'session_id': req.session_id, **model_meta})}\n\n"

        task: asyncio.Task | None = None
        try:
            # The ReAct loop pushes events into a queue; we yield each frame as
            # it is produced so users watch the brain think in real time.
            queue: asyncio.Queue = asyncio.Queue()

            async def sink(ev: dict) -> None:
                await queue.put(ev)

            # create_task copies the current ContextVar context, so bind the
            # authenticated tenant/actor immediately before spawning ReAct.
            _set_tool_execution_context(identity)
            loop = asyncio.get_running_loop()
            task = loop.create_task(
                container.process_message.execute(
                    user_id=identity.user_id,
                    message=message,
                    session_id=req.session_id,
                    stream=True,
                    tenant_id=identity.tenant_id,
                    image_urls=req.image_urls,
                    system_prompt=system_prompt,
                    on_event=sink,
                    llm=llm_override,
                    effort=request_effort,
                    mode=request_mode,
                    thinking_effort=req.thinking_effort,
                )
            )

            # Keep the stream open for as long as the ReAct task is alive. A
            # Deep/Max-effort model can spend minutes inside one completion with
            # no intermediate events; breaking on an idle tick used to end the
            # stream before the answer arrived, so the UI reported "stream ended
            # without an answer" even though the loop had produced one. SSE
            # comment frames keep proxies from timing the connection out.
            answer_sent = False
            heartbeat_seconds = SSE_HEARTBEAT_SECONDS
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                except (TimeoutError, asyncio.TimeoutError):
                    if task.done() and queue.empty():
                        break
                    yield ": keepalive\n\n"
                    continue
                if ev.get("type") == "answer":
                    ev = {**ev, **model_meta}
                    answer_sent = True
                try:
                    data_str = json.dumps(ev)
                except Exception as e:
                    yield f"data: {json.dumps({'type': 'error', 'content': f'SSE serialization failed: {type(e).__name__}: {e}'})}\n\n"
                    break
                yield f"data: {data_str}\n\n"
                if ev.get("type") == "answer":
                    break

            try:
                result = await task
            except Exception as e:
                yield f"data: {json.dumps({'type': 'error', 'content': f'{type(e).__name__}: {e}', 'ephemeral': True, 'is_error': True})}\n\n"
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            result_is_error = bool(getattr(result, "is_error", False))
            result_error_kind = getattr(result, "error_kind", None)
            # The use case always returns the final text; if its answer event
            # never reached the queue (completed between the last read and the
            # drain), emit it now instead of closing without an answer.
            if not answer_sent:
                final_answer = str(getattr(result, "response", "") or "").strip()
                if final_answer:
                    fallback_answer_ev: dict[str, Any] = {
                        "type": "answer",
                        "content": final_answer,
                        "response_id": getattr(result, "response_id", None),
                        **model_meta,
                    }
                    if result_is_error:
                        fallback_answer_ev["is_error"] = True
                        fallback_answer_ev["error_kind"] = result_error_kind
                        fallback_answer_ev["ephemeral"] = True
                    yield f"data: {json.dumps(fallback_answer_ev)}\n\n"
                    answer_sent = True
            yield (
                "data: "
                + json.dumps(
                    {
                        "type": "metadata",
                        **model_meta,
                        "session_id": getattr(result, "session_id", req.session_id),
                        "response_id": getattr(result, "response_id", None),
                        "guardrail": getattr(result, "guardrail", None),
                        "context_sources": getattr(result, "context_sources", []),
                        "execution": getattr(result, "execution", None),
                        "quality": getattr(result, "quality", None),
                        "coding": _result_coding(result),
                        "artifacts": getattr(result, "artifacts", []),
                        "usage": getattr(result, "usage", []),
                        "is_error": result_is_error,
                        "error_kind": result_error_kind,
                        "ephemeral": result_is_error,
                    }
                )
                + "\n\n"
            )
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        except asyncio.CancelledError:
            raise
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'content': f'{type(e).__name__}: {e}', 'ephemeral': True, 'is_error': True})}\n\n"
            yield f"data: {json.dumps({'type': 'done'})}\n\n"
        finally:
            if task is not None and not task.done():
                # Client disconnected before the loop finished: cancel the
                # in-flight ReAct run rather than burning provider tokens with
                # nobody listening.
                task.cancel()
                with contextlib.suppress(BaseException):
                    await task
            set_execution_context(None)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/compaction")
async def compaction_status(
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
) -> dict:
    """Recent context-compaction progress for dashboards and late joiners.

    The ReAct loop emits `compaction` frames on the SSE stream while it folds
    old observations. A client that connects after that moment, or an
    operator watching the backend, reads the same state here.
    """
    tracker = getattr(container.process_message, "compaction", None)
    if tracker is None:
        return {"active": False, "current": None, "recent": []}
    return await tracker.snapshot()


@router.post("/question/answer")
async def question_answer(
    req: QuestionResponseRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """Record a user's answer to a clarification question and resume the ReAct loop."""
    # Keyed by tenant:session:response so concurrent users cannot answer each
    # other's questions.
    key = f"{identity.tenant_id}:{req.session_id}:{req.response_id}"
    store = getattr(container, "clarification_store", None)
    if store is None:
        store = getattr(container.process_message, "_clarification_store", None)
    if store is not None:
        await store.submit_answer(key, req.answer)
    return {"status": "accepted"}


class UndoRequest(BaseModel):
    """Request to undo the most recent file-write operation for a session."""

    session_id: str = Field(..., min_length=1)


@router.post("/undo")
async def undo_file_operation(
    req: UndoRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """Undo the last file write/edit for a session (restores previous content)."""
    result = await container.process_message.undo_file_operation(req.session_id)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "undo failed"))
    return result


@router.post("/edit-prompt")
async def edit_system_prompt(
    req: EditPromptRequest,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """Edit the system prompt for a session (edit-prompt feature).

    Stores a per-session system prompt override that ``execute()`` uses instead
    of the default prompt for subsequent messages in that session.
    """
    container.process_message.set_system_prompt(req.session_id, req.system_prompt)
    return {"status": "ok", "session_id": req.session_id}


@router.get("/rl/metrics")
async def rl_metrics(
    window_hours: int = 48,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """RL improvement metrics for the trailing window.

    Returns how much Nexus has improved from cold start ("bottom") to advanced
    policy ("advance") over the last ``window_hours`` (default 48 = 2 days).
    Includes success rate, average reward, weighted scores, and stage.
    """
    metrics = await container.policy_store.improvement_metrics(window_hours=window_hours)
    return metrics


@router.get("/rl/outcomes")
async def rl_outcomes(
    window_hours: int = 48,
    limit: int = 100,
    identity: Identity = Depends(require_identity),
    container: Container = Depends(get_container),
):
    """Recent RL outcome traces (state, action, reward, succeeded, timestamp)."""
    outcomes = await container.policy_store.recent_outcomes(window_hours=window_hours, limit=limit)
    return {"outcomes": outcomes}


async def _prepare_message(req: ChatRequest, container: Container) -> str:
    # Image URLs are attached as vision content blocks by the ReAct loop, so
    # the text message only needs to carry the written prompt here.
    message = req.message or ""
    if req.audio:
        mime, data = _parse_data_uri(req.audio)
        transcription = await container.speech_to_text.transcribe(data, mime)
        message = f"{transcription}\n{message}" if message else transcription
    if not message and not req.image_urls:
        raise HTTPException(status_code=422, detail="Provide a message, audio, or image")
    return message


def _request_effort(container: Container, req: ChatRequest) -> str:
    config = getattr(container, "ai_execution_config", None)
    if req.effort != "auto":
        return req.effort
    if config:
        return config.get("default_effort", "auto")
    return "auto"


def _request_mode(req: ChatRequest) -> str:
    if req.mode != "general":
        return req.mode
    if req.coding_focus != "auto":
        return "coding"
    return "general"


def _resolve_request_llm(
    container: Container,
    model_id: str | None,
    *,
    message: str = "",
    effort: str = "auto",
    mode: str = "general",
    extended_thinking: bool = False,
    deep_research: bool = False,
    has_images: bool = False,
):
    """Resolve the model changer's selection for one request.

    Returns ``(llm_override, model_label, model_source, provider_status)``.
    ``llm_override=None`` means "use the container's configured cortex LLM".
    A NIM selection builds a NEW provider bound to that model (copying the
    shared provider's credentials/endpoint) — the shared instance is never
    mutated, unlike the legacy nim.py per-request override pattern.

    In Auto mode on a NIM-backed cortex, the execution profile chooses
    between fast, balanced, deep/flagship, and vision catalog entries.  An
    explicit model selection always wins over adaptive routing.
    """
    nim = getattr(container, "nim_provider", None)
    requested = (model_id or "auto").strip()

    if requested in ("", "auto"):
        label = (
            getattr(getattr(container, "llm", None), "model", None) or getattr(nim, "model", None) or "auto"
        )
        if nim is not None and getattr(container, "llm", None) is nim:
            status = _nim_provider_status(nim)
            profile = build_execution_profile(
                message,
                requested_effort=effort,
                mode=mode,
                extended_thinking=extended_thinking,
                deep_research=deep_research,
                has_images=has_images,
            )
            selected = _select_auto_nim_model(profile, getattr(nim, "model", None))
            if selected and selected != getattr(nim, "model", None):
                provider = _fresh_nim_provider(nim, selected)
                return provider, selected, "nexus-auto", _nim_provider_status(provider)
            return nim, label, "nexus-auto", status
        return None, label, "nexus-default", "configured"

    # Explicit model requested — curated + live-discovered free NIM models are accepted.
    allowed_ids = get_cached_nim_model_ids()
    if nim is not None and requested not in RETIRED_NIM_MODELS and requested in allowed_ids:
        provider = _fresh_nim_provider(nim, requested)
        status = _nim_provider_status(provider)
        return provider, requested, "nvidia-nim", status

    known = ", ".join(allowed_ids)
    raise HTTPException(
        status_code=400,
        detail=f"Unknown model '{requested}'. Choose 'auto' or one of: {known}",
    )


def _nim_provider_status(nim: NvidiaNimProvider) -> str:
    return "live" if getattr(nim, "has_api_key", False) else "simulation"


def _fresh_nim_provider(nim: NvidiaNimProvider, model: str) -> NvidiaNimProvider:
    clone_fn = getattr(nim, "clone_for_model", None)
    if callable(clone_fn):
        return clone_fn(model)
    from nexus.infrastructure.adapters.llm.nvidia_nim_provider import NvidiaNimProvider

    return NvidiaNimProvider(
        api_key=nim._api_key,
        model=model,
        base_url=nim._base_url,
        temperature=nim._temperature,
        default_max_tokens=nim._default_max_tokens,
    )


def _select_auto_nim_model(profile: ExecutionProfile, current_model: str | None) -> str | None:
    """Select the best free NIM model for the given execution profile."""
    if profile.has_images:
        return VISION_NIM_MODEL
    return select_nim_model_for_profile(profile)


def _coding_prompt(message: str) -> str:
    """Add coding-specific system prompt if the request is coding-related."""
    coding_keywords = [
        "code",
        "function",
        "class",
        "debug",
        "fix",
        "refactor",
        "test",
        "implement",
        "script",
        "api",
        "endpoint",
        "database",
        "schema",
        "algorithm",
        "data structure",
        "optimize",
        "performance",
    ]
    lower = message.lower()
    if any(k in lower for k in coding_keywords):
        return (
            "You are an expert software engineer. Write clean, well-tested, "
            "idiomatic code. Use type hints, docstrings, and handle errors "
            "gracefully. Prefer standard library solutions. Explain your "
            "reasoning briefly before writing code."
        )
    return None


def _capability_system_prompt(system_prompt: str | None, req: ChatRequest, effort: str) -> str | None:
    """Build a system prompt that describes the model's capabilities."""
    parts = [system_prompt] if system_prompt else []
    parts.append(
        f"Your response effort is: {effort}. "
        'Use `TOOL_CALL: {"tool_id": "...", "params": {...}}` for tools. '
        "Reply with FINAL ANSWER: when done."
    )
    if req.extended_thinking:
        parts.append(
            "EXTENDED THINKING MODE: Show your step-by-step reasoning "
            "before making tool calls. Think through the problem, plan "
            "your approach, then act."
        )
    if req.deep_research:
        parts.append(
            "DEEP RESEARCH MODE: Gather multiple sources, cross-check "
            "facts, cite evidence, and synthesize a comprehensive answer."
        )
    if req.artifacts:
        parts.append(
            "ARTIFACTS MODE: Produce interactive deliverables (code, "
            "documents, test results) that will be rendered in the UI."
        )
    return "\n\n".join(parts) if parts else None


def _request_coding_focus(req: ChatRequest) -> str:
    if req.coding_focus != "auto":
        return req.coding_focus
    if req.mode == "coding":
        return "auto"
    return "auto"


def _clean_thinking(text: str) -> str:
    """Remove THINKING/FINAL ANSWER scaffolding from a thought for display."""
    cleaned = re.sub(r"^\s*THINKING:\s*", "", text, flags=re.IGNORECASE)
    cleaned = re.split(r"\bFINAL\s+ANSWER\s*:", cleaned, maxsplit=1, flags=re.IGNORECASE)[0]
    return cleaned.strip()


def _result_coding(result) -> dict[str, Any] | None:
    """Extract coding-specific metadata from a MessageResult."""
    if not getattr(result, "coding", None):
        return None
    return {
        "is_coding": True,
        "focus": result.coding.get("focus", "auto"),
        "languages": result.coding.get("languages", []),
        "language_labels": result.coding.get("language_labels", []),
        "frameworks": result.coding.get("frameworks", []),
        "frontend_kind": result.coding.get("frontend_kind"),
        "is_frontend": result.coding.get("is_frontend", False),
    }


def _to_data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"
