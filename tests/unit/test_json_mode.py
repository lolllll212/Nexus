"""
JSON mode and structured outputs.

Verifies that:
- JSONSchema builds an OpenAI-compatible strict response_format
- providers forward response_format only when they advertise support
- execute_structured parses JSON, repairs invalid answers, and never fakes one
- the /v1/chat route exposes json_object / json_schema modes
- invalid tool arguments are fed back to the model before execution
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.domain.entities.conversation import Conversation, MessageRole
from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.value_objects.schema import JSONSchema
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import NvidiaNimProvider
from nexus.infrastructure.adapters.llm.openai_provider import OpenAIProvider
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


# --------------------------------------------------------------------------- #
# Schema -> response_format
# --------------------------------------------------------------------------- #


def test_schema_builds_strict_response_format():
    schema = JSONSchema(
        type="object",
        properties={"city": {"type": "string"}, "temp_c": {"type": "number"}},
        required=["city", "temp_c"],
    )
    fmt = schema.to_response_format("weather")
    assert fmt["type"] == "json_schema"
    body = fmt["json_schema"]
    assert body["name"] == "weather"
    assert body["strict"] is True
    assert body["schema"]["type"] == "object"
    assert body["schema"]["required"] == ["city", "temp_c"]
    assert body["schema"]["additionalProperties"] is False


def test_parse_json_object_tolerates_fences_and_prose():
    uc = ProcessMessageUseCase.__new__(ProcessMessageUseCase)
    assert uc._parse_json_object('{"a": 1}') == {"a": 1}
    assert uc._parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert uc._parse_json_object('Here you go: {"a": 1} thanks') == {"a": 1}
    assert uc._parse_json_object("not json") is None
    assert uc._parse_json_object("[1, 2]") is None


# --------------------------------------------------------------------------- #
# Provider passthrough
# --------------------------------------------------------------------------- #


class _CapturingCompletions:
    def __init__(self, content: str) -> None:
        self.content = content
        self.kwargs: list[dict] = []

    async def create(self, **kwargs):
        self.kwargs.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=self.content, tool_calls=None))]
        )


class _CapturingClient:
    def __init__(self, completions: _CapturingCompletions) -> None:
        self.chat = SimpleNamespace(completions=completions)


def test_openai_forwards_response_format():
    completions = _CapturingCompletions('{"ok": true}')
    provider = OpenAIProvider(api_key="k", model="gpt-4o")
    provider._client = lambda: _CapturingClient(completions)  # type: ignore[method-assign]

    import asyncio

    fmt = {"type": "json_object"}
    answer = asyncio.run(provider.complete([{"role": "user", "content": "hi"}], response_format=fmt))
    assert answer == '{"ok": true}'
    assert completions.kwargs[0]["response_format"] == fmt
    assert provider.supports_json_mode is True


def test_nim_forwards_response_format():
    completions = _CapturingCompletions('{"ok": true}')
    provider = NvidiaNimProvider(api_key="nvapi-test", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    provider._client = lambda: _CapturingClient(completions)  # type: ignore[method-assign]

    import asyncio

    fmt = {"type": "json_object"}
    asyncio.run(provider.complete([{"role": "user", "content": "hi"}], response_format=fmt))
    assert completions.kwargs[0]["response_format"] == fmt
    assert provider.supports_json_mode is True


# --------------------------------------------------------------------------- #
# execute_structured
# --------------------------------------------------------------------------- #


class _StructuredLLM:
    supports_native_tool_calls = False
    supports_json_mode = True

    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.calls = 0
        self.kwargs: list[dict] = []

    async def complete(self, messages, temperature=0.7, max_tokens=None, tools=None, **kwargs):
        self.kwargs.append(kwargs)
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return reply

    async def extract_structured(self, *args, **kwargs):
        return {}


class _PlainStructuredLLM(_StructuredLLM):
    supports_json_mode = False


SCHEMA = JSONSchema(
    type="object",
    properties={"city": {"type": "string"}, "temp_c": {"type": "number"}},
    required=["city", "temp_c"],
)


async def test_execute_structured_returns_validated_json():
    fake = FakeContainer()
    llm = _StructuredLLM(['{"city": "Paris", "temp_c": 21}'])

    result = await fake.process_message.execute_structured(
        user_id="u1",
        message="Weather in Paris as JSON?",
        schema=SCHEMA,
        session_id="json-1",
        tenant_id="t1",
        llm=llm,
    )

    assert result.structured == {"city": "Paris", "temp_c": 21}
    assert json.loads(result.response) == result.structured
    assert result.quality is not None and result.quality["passed"] is True
    # Native JSON mode was advertised, so the provider saw a strict schema.
    assert llm.kwargs[0]["response_format"]["type"] == "json_schema"


async def test_execute_structured_repairs_invalid_json():
    fake = FakeContainer()
    llm = _StructuredLLM(["not json", '{"city": "Paris", "temp_c": 21}'])
    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    result = await fake.process_message.execute_structured(
        user_id="u1",
        message="Weather in Paris as JSON?",
        schema=SCHEMA,
        session_id="json-2",
        tenant_id="t1",
        llm=llm,
        on_event=sink,
    )

    assert result.structured == {"city": "Paris", "temp_c": 21}
    assert llm.calls == 2
    assert any(e.get("type") == "structured_repair" for e in events)


async def test_execute_structured_never_invents_output_after_exhaustion():
    fake = FakeContainer()
    llm = _StructuredLLM(["not json"])

    result = await fake.process_message.execute_structured(
        user_id="u1",
        message="Weather in Paris as JSON?",
        schema=SCHEMA,
        session_id="json-3",
        tenant_id="t1",
        llm=llm,
        max_repairs=1,
    )

    assert result.structured is None
    assert result.response == "not json"
    assert result.quality is not None
    assert result.quality["passed"] is False
    assert result.quality["status"] == "structured_invalid"
    assert llm.calls == 2  # one attempt + one repair, then stop


async def test_execute_structured_omits_response_format_when_unsupported():
    fake = FakeContainer()
    llm = _PlainStructuredLLM(['{"city": "Paris", "temp_c": 21}'])

    result = await fake.process_message.execute_structured(
        user_id="u1",
        message="Weather in Paris as JSON?",
        schema=SCHEMA,
        session_id="json-4",
        tenant_id="t1",
        llm=llm,
    )

    assert result.structured == {"city": "Paris", "temp_c": 21}
    assert "response_format" not in llm.kwargs[0]


# --------------------------------------------------------------------------- #
# Route
# --------------------------------------------------------------------------- #


def _client(script: str) -> TestClient:
    app = create_app()
    fake = FakeContainer(llm_script={"complete": script})
    app.state.container = fake
    client = TestClient(app, raise_server_exceptions=False)
    client.app.state.container = fake
    return client


def test_chat_json_schema_returns_structured_output():
    client = _client('{"city": "Paris", "temp_c": 21}')
    response = client.post(
        "/v1/chat",
        headers=AUTH,
        json={
            "message": "Weather in Paris as JSON",
            "response_format": "json_schema",
            "json_schema": {
                "type": "object",
                "properties": {"city": {"type": "string"}, "temp_c": {"type": "number"}},
                "required": ["city", "temp_c"],
            },
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["structured_output"] == {"city": "Paris", "temp_c": 21}
    assert json.loads(body["response"]) == body["structured_output"]


def test_chat_json_schema_requires_a_schema():
    client = _client("{}")
    response = client.post(
        "/v1/chat",
        headers=AUTH,
        json={"message": "hi", "response_format": "json_schema"},
    )
    assert response.status_code == 422


def test_chat_structured_rejects_streaming():
    client = _client("{}")
    response = client.post(
        "/v1/chat",
        headers=AUTH,
        json={"message": "hi", "response_format": "json_object", "stream": True},
    )
    assert response.status_code == 400


def test_chat_json_object_returns_null_on_non_json_reply():
    client = _client("this is not json")
    response = client.post(
        "/v1/chat",
        headers=AUTH,
        json={"message": "hi", "response_format": "json_object"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["structured_output"] is None
    assert body["quality"]["status"] == "structured_invalid"


# --------------------------------------------------------------------------- #
# Tool-argument validation with repair
# --------------------------------------------------------------------------- #


class _ToolRepairLLM:
    supports_native_tool_calls = False

    def __init__(self) -> None:
        self.calls = 0
        self.contexts: list[list[dict]] = []

    async def complete(self, messages, temperature=0.7, max_tokens=None, tools=None, **kwargs):
        self.contexts.append([dict(m) for m in messages])
        self.calls += 1
        if self.calls == 1:
            return 'TOOL_CALL: {"tool_id": "make_thing", "params": {}}'
        return "FINAL ANSWER: done"

    async def extract_structured(self, *args, **kwargs):
        return {}


async def test_invalid_tool_arguments_are_repaired_before_execution():
    fake = FakeContainer()
    fake.tool_registry.tools["make_thing"] = Tool(
        id="make_thing",
        name="make_thing",
        description="Make a thing",
        input_schema=JSONSchema(
            type="object",
            properties={"name": {"type": "string"}},
            required=["name"],
        ),
        output_schema=JSONSchema(type="object", properties={}, required=[]),
        status=ToolStatus.READY,
    )
    llm = _ToolRepairLLM()
    conv = Conversation(session_id="args", user_id="u1", tenant_id="default")
    conv.add_message(MessageRole.USER, "Make a thing called widget.")

    answer = await fake.process_message._react_loop(
        conv,
        [],
        [],
        [],
        llm=llm,
        tools=fake.tool_registry,
    )

    assert llm.calls >= 2
    assert fake.executor.executed == []  # invalid call never reached the executor
    second_turn = " ".join(str(m.get("content", "")) for m in llm.contexts[1])
    assert "invalid arguments" in second_turn
    assert "Missing required field: name" in second_turn
    assert "done" in answer.lower()
