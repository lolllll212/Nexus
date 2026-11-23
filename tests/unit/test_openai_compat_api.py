"""Tests for the OpenAI-compatible API surface.

NEXUS exposes ``POST /v1/chat/completions`` and ``GET /v1/models`` so any
OpenAI client - the official SDK, LangChain, a chat UI - can drive the
conscious loop. These tests pin the parts an OpenAI client actually relies
on: the response shape, the streaming contract, the session handling, and
the fact that the endpoint is authenticated.

The use case is stubbed, so no LLM is called and the tests are hermetic.
"""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from nexus.infrastructure.api.main import create_app
from nexus.infrastructure.api.routes import openai_compat as openai_routes
from tests.fakes.container import TEST_API_KEY_1, TEST_API_KEY_2, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def _all_routes(router_or_routes) -> list:
    """Every APIRoute in the app, including the ones behind included routers."""
    routes: list = []
    items = (
        router_or_routes if isinstance(router_or_routes, list) else getattr(router_or_routes, "routes", [])
    )
    for route in items:
        if isinstance(route, APIRoute):
            routes.append(route)
        elif hasattr(route, "original_router"):
            routes.extend(_all_routes(route.original_router))
        elif hasattr(route, "routes"):
            routes.extend(_all_routes(route.routes))
    return routes


def _result(
    response: str = "The principal is Rajesh Kumar Singh.",
    session_id: str = "session-1",
    tools_used: list[str] | None = None,
    memories_recalled: int = 6,
    thoughts: int = 2,
    usage: list[dict] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        response=response,
        session_id=session_id,
        thoughts=[SimpleNamespace(content=f"thought {i}") for i in range(thoughts)],
        tools_used=tools_used if tools_used is not None else ["web_search"],
        memories_recalled=memories_recalled,
        usage=usage if usage is not None else [],
    )


def _client(fake: FakeContainer) -> TestClient:
    client = TestClient(create_app())
    client.app.state.container = fake
    return client


def _stub(fake: FakeContainer, handler) -> dict:
    """Replace the use case with a stub and capture the call kwargs.

    The handler may be a plain function returning a result, or a coroutine
    function for the streaming tests.
    """
    captured: dict = {}

    async def execute(**kwargs):
        captured.update(kwargs)
        outcome = handler(kwargs)
        if inspect.isawaitable(outcome):
            outcome = await outcome
        return outcome

    fake.process_message.execute = execute  # type: ignore[method-assign]
    return captured


# --------------------------------------------------------------------------- #
# The response shape
# --------------------------------------------------------------------------- #


def test_chat_completions_returns_the_openai_shape():
    """The body must satisfy an OpenAI client's response model."""
    fake = FakeContainer()
    _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "nexus",
            "messages": [{"role": "user", "content": "Who is the principal?"}],
        },
        headers=AUTH,
    )

    assert response.status_code == 200
    body = response.json()

    assert body["object"] == "chat.completion"
    assert body["id"].startswith("chatcmpl-")
    assert isinstance(body["created"], int)
    assert body["model"] == "nexus"

    choices = body["choices"]
    assert len(choices) == 1
    assert choices[0]["index"] == 0
    assert choices[0]["finish_reason"] == "stop"
    assert choices[0]["message"]["role"] == "assistant"
    assert choices[0]["message"]["content"] == "The principal is Rajesh Kumar Singh."

    assert set(body["usage"]) == {"prompt_tokens", "completion_tokens", "total_tokens"}


def test_chat_completions_reports_what_the_brain_did():
    """The `nexus` block exposes the session and the work behind the answer."""
    fake = FakeContainer()
    _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    body = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "Who is the principal?"}]},
        headers=AUTH,
    ).json()

    nexus = body["nexus"]
    assert nexus["session_id"] == "session-1"
    assert nexus["tools_used"] == ["web_search"]
    assert nexus["memories_recalled"] == 6
    assert nexus["thought_count"] == 2


def test_chat_completions_folds_the_usage_records():
    """Per-provider token usage becomes OpenAI's usage block."""
    fake = FakeContainer()
    _stub(
        fake,
        lambda kwargs: _result(
            usage=[
                {"prompt_tokens": 120, "completion_tokens": 30},
                {"prompt_tokens": 5, "completion_tokens": 2},
            ]
        ),
    )
    client = _client(fake)

    body = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers=AUTH,
    ).json()

    assert body["usage"]["prompt_tokens"] == 125
    assert body["usage"]["completion_tokens"] == 32
    assert body["usage"]["total_tokens"] == 157


def test_chat_completions_passes_the_session_and_the_caller():
    """A client can keep a thread by sending back the session_id."""
    fake = FakeContainer()
    captured = _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "and the chairman?"}],
            "session_id": "session-1",
        },
        headers=AUTH,
    )

    assert captured["session_id"] == "session-1"
    assert captured["user_id"] == "u1"
    assert captured["tenant_id"] == "t1"
    assert captured["stream"] is False


def test_system_messages_become_the_system_prompt():
    """A system message must not be mistaken for the user's question."""
    fake = FakeContainer()
    captured = _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    client.post(
        "/v1/chat/completions",
        json={
            "messages": [
                {"role": "system", "content": "You are concise."},
                {"role": "user", "content": "Who is the principal?"},
            ]
        },
        headers=AUTH,
    )

    assert captured["system_prompt"] == "You are concise."
    assert captured["message"] == "Who is the principal?"


def test_earlier_turns_are_folded_into_the_message():
    """An OpenAI client resends the whole history; NEXUS must still see it."""
    fake = FakeContainer()
    captured = _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    client.post(
        "/v1/chat/completions",
        json={
            "messages": [
                {"role": "user", "content": "Who is the principal?"},
                {"role": "assistant", "content": "Rajesh Kumar Singh."},
                {"role": "user", "content": "And the chairman?"},
            ]
        },
        headers=AUTH,
    )

    message = captured["message"]
    assert "Conversation so far:" in message
    assert "user: Who is the principal?" in message
    assert "assistant: Rajesh Kumar Singh." in message
    assert message.endswith("user: And the chairman?")


def test_structured_content_parts_are_flattened():
    """OpenAI's `content` may be a list of parts; only the text matters here."""
    fake = FakeContainer()
    captured = _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    client.post(
        "/v1/chat/completions",
        json={
            "messages": [
                {
                    "role": "user",
                    "content": [{"type": "text", "text": "Who is the principal?"}],
                }
            ]
        },
        headers=AUTH,
    )

    assert captured["message"] == "Who is the principal?"


def test_an_empty_conversation_is_answered_not_crashed():
    """A client that sends no user message gets a valid completion back."""
    fake = FakeContainer()
    _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    response = client.post(
        "/v1/chat/completions",
        json={"messages": []},
        headers=AUTH,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["choices"][0]["message"]["content"] == "No user message was supplied."
    assert body["nexus"]["tools_used"] == []


def test_tool_choice_is_mapped_onto_the_nexus_loop():
    """OpenAI's tool_choice must reach the ReAct loop."""
    fake = FakeContainer()
    captured = _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    client.post(
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "search for it"}],
            "tool_choice": "required",
        },
        headers=AUTH,
    )

    assert captured["tool_choice"] == "required"


# --------------------------------------------------------------------------- #
# Authentication
# --------------------------------------------------------------------------- #


def test_the_endpoint_requires_a_key():
    """An unauthenticated caller must not reach the brain."""
    fake = FakeContainer()
    _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
    )

    assert response.status_code == 401


def test_the_endpoint_accepts_the_api_key_header():
    """`X-API-Key` is the other half of NEXUS's auth contract."""
    fake = FakeContainer()
    _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    response = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers={"X-API-Key": TEST_API_KEY_2},
    )

    assert response.status_code == 200


def test_models_requires_a_key():
    fake = FakeContainer()
    client = _client(fake)

    assert client.get("/v1/models").status_code == 401
    assert client.get("/v1/models", headers=AUTH).status_code == 200


# --------------------------------------------------------------------------- #
# /v1/models
# --------------------------------------------------------------------------- #


def test_models_lists_nexus_in_the_openai_shape():
    fake = FakeContainer()
    client = _client(fake)

    body = client.get("/v1/models", headers=AUTH).json()

    assert body["object"] == "list"
    ids = [entry["id"] for entry in body["data"]]
    assert "nexus" in ids
    entry = next(e for e in body["data"] if e["id"] == "nexus")
    assert entry["object"] == "model"
    assert entry["owned_by"] == "nexus"


def test_models_also_lists_the_configured_provider_model():
    """A client that wants the raw provider model must be able to find it."""
    fake = FakeContainer()
    fake.config = SimpleNamespace(nim_model="nvidia/nemotron-3.5-lightning-30b-a3b")
    client = _client(fake)

    body = client.get("/v1/models", headers=AUTH).json()

    ids = [entry["id"] for entry in body["data"]]
    assert "nexus" in ids
    assert "nvidia/nemotron-3.5-lightning-30b-a3b" in ids


def test_the_completion_reports_the_provider_model():
    fake = FakeContainer()
    fake.config = SimpleNamespace(nim_model="nvidia/nemotron-3.5-lightning-30b-a3b")
    _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    body = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers=AUTH,
    ).json()

    assert body["nexus"]["provider_model"] == "nvidia/nemotron-3.5-lightning-30b-a3b"


# --------------------------------------------------------------------------- #
# Streaming
# --------------------------------------------------------------------------- #


def _sse(lines: list[str]) -> list[dict]:
    events = []
    for line in lines:
        if not line.startswith("data: "):
            continue
        payload = line[len("data: ") :].strip()
        if payload == "[DONE]":
            events.append({"object": "[DONE]"})
            continue
        events.append(json.loads(payload))
    return events


def test_streaming_emits_openai_chunks_and_terminates():
    """The stream must speak the OpenAI SSE dialect, ending with [DONE]."""
    fake = FakeContainer()

    async def handler(kwargs):
        on_event = kwargs["on_event"]
        await on_event({"type": "thought", "content": "checking the school website"})
        await on_event({"type": "tool_call", "tool_id": "web_search", "params": {"query": "dav"}})
        await on_event({"type": "answer", "content": "Rajesh Kumar Singh."})
        return _result(response="Rajesh Kumar Singh.")

    _stub(fake, handler)
    client = _client(fake)

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "Who is the principal?"}],
            "stream": True,
        },
        headers=AUTH,
    ) as response:
        assert response.status_code == 200
        lines = list(response.iter_lines())

    events = _sse(lines)
    assert events[-1]["object"] == "[DONE]"

    chunks = events[:-1]
    assert all(c["object"] == "chat.completion.chunk" for c in chunks)
    assert len({c["id"] for c in chunks}) == 1
    assert all(c["model"] == "nexus" for c in chunks)

    # The first chunk opens the assistant role.
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"

    # The answer arrives as content.
    content = "".join(c["choices"][0]["delta"].get("content", "") for c in chunks)
    assert content == "Rajesh Kumar Singh."

    # The last chunk closes the completion.
    assert chunks[-1]["choices"][0]["finish_reason"] == "stop"


def test_streaming_carries_the_nexus_events_alongside_the_chunks():
    """Thoughts and tool calls have no OpenAI equivalent - they ride along."""
    fake = FakeContainer()

    async def handler(kwargs):
        on_event = kwargs["on_event"]
        await on_event({"type": "thought", "content": "checking the school website"})
        await on_event({"type": "answer", "content": "done"})
        return _result(response="done")

    _stub(fake, handler)
    client = _client(fake)

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
        headers=AUTH,
    ) as response:
        events = _sse(list(response.iter_lines()))

    carried = [c["nexus"]["event"] for c in events if "nexus" in c and "event" in c["nexus"]]
    assert carried
    assert carried[0]["type"] == "thought"
    assert carried[0]["content"] == "checking the school website"


def test_streaming_falls_back_to_the_result_when_no_answer_event_arrives():
    """The task's result is authoritative - the answer must never be lost."""
    fake = FakeContainer()

    async def handler(kwargs):
        return _result(response="the result carries the answer")

    _stub(fake, handler)
    client = _client(fake)

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
        headers=AUTH,
    ) as response:
        events = _sse(list(response.iter_lines()))

    content = "".join(
        c["choices"][0]["delta"].get("content", "") for c in events if c.get("object") != "[DONE]"
    )
    assert content == "the result carries the answer"

    final = [c for c in events if c.get("object") != "[DONE]"][-1]
    assert final["nexus"]["session_id"] == "session-1"


def test_streaming_reports_a_failure_instead_of_hanging():
    """A broken turn must still close the stream."""
    fake = FakeContainer()

    async def handler(kwargs):
        raise RuntimeError("the provider did not respond")

    _stub(fake, handler)
    client = _client(fake)

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
        headers=AUTH,
    ) as response:
        events = _sse(list(response.iter_lines()))

    assert events[-1]["object"] == "[DONE]"
    errors = [c["nexus"]["error"] for c in events if "nexus" in c and "error" in c["nexus"]]
    assert errors
    assert "the provider did not respond" in errors[0]


def test_the_stream_uses_the_session_id():
    fake = FakeContainer()
    captured = _stub(fake, lambda kwargs: _result())
    client = _client(fake)

    with client.stream(
        "POST",
        "/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
            "session_id": "stream-session",
        },
        headers=AUTH,
    ) as response:
        list(response.iter_lines())

    assert captured["session_id"] == "stream-session"
    assert captured["stream"] is True


# --------------------------------------------------------------------------- #
# The route module itself
# --------------------------------------------------------------------------- #


def test_the_router_is_registered_in_the_app():
    """The surface must be reachable - a forgotten include_router is silent."""
    client = TestClient(create_app())
    paths = {route.path for route in _all_routes(client.app)}
    assert "/v1/chat/completions" in paths
    assert "/v1/models" in paths


def test_the_model_name_is_nexus():
    assert openai_routes.NEXUS_MODEL == "nexus"
