"""Regression tests proving error, outage, rate-limit, and empty replies are never persisted."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.application.cortex.session_manager import SessionManager
from nexus.domain.entities.conversation import Conversation, MessageRole
from nexus.domain.exceptions import LLMRateLimitError, LLMUnavailableError
from nexus.domain.value_objects.schema import JSONSchema
from nexus.infrastructure.adapters.persistence.chat_history_store import ChatHistoryStore
from nexus.infrastructure.api.main import create_app
from tests.fakes import FakeShortTermMemory
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


class _UnavailableLLM:
    supports_native_tool_calls = False
    supports_json_mode = False

    async def complete(self, *args, **kwargs):
        raise LLMUnavailableError("Connection error.")

    async def extract_structured(self, *args, **kwargs):
        raise LLMUnavailableError("Connection error.")


class _RateLimitedLLM:
    supports_native_tool_calls = False
    supports_json_mode = False

    def __init__(self, retry_after: float = 7.0) -> None:
        self.retry_after = retry_after

    async def complete(self, *args, **kwargs):
        raise LLMRateLimitError("provider throttled", retry_after=self.retry_after)

    async def extract_structured(self, *args, **kwargs):
        raise LLMRateLimitError("provider throttled", retry_after=self.retry_after)


class _InvalidJsonLLM:
    supports_native_tool_calls = False
    supports_json_mode = False

    async def complete(self, *args, **kwargs):
        return "not valid json at all {"


def _wire_process_message(fake: FakeContainer, llm) -> ProcessMessageUseCase:
    fake.llm = llm
    uc = ProcessMessageUseCase(
        llm=llm,
        memory_repo=fake.memory_repo,
        concept_repo=fake.concept_repo,
        working_memory=fake.working_memory,
        tools=fake.tool_registry,
        executor=fake.executor,
        event_bus=fake.event_bus,
        session_manager=fake.session_manager,
    )
    fake.process_message = uc
    return uc


async def test_execute_unavailable_does_not_persist_anywhere():
    fake = FakeContainer()
    uc = _wire_process_message(fake, _UnavailableLLM())
    events: list[dict] = []

    async def sink(ev: dict) -> None:
        events.append(ev)

    result = await uc.execute(
        user_id="u1",
        message="Write a deployment checklist.",
        session_id="sess-outage",
        tenant_id="t1",
        on_event=sink,
    )

    assert result.is_error is True
    assert result.error_kind == "llm_unavailable"
    assert "briefly unavailable" in result.response.lower()

    answer_events = [e for e in events if e.get("type") == "answer"]
    assert len(answer_events) == 1
    assert answer_events[0]["is_error"] is True
    assert answer_events[0]["error_kind"] == "llm_unavailable"
    assert answer_events[0]["ephemeral"] is True

    # No episodic vector memory, no durable chat history, no working memory, no live context leak.
    assert fake.memory_repo.memories == {}
    assert fake.history_store.get_session("sess-outage", "u1", "t1") is None
    assert "session:t1:sess-outage" not in fake.working_memory.store_
    conv = await fake.session_manager.get_or_create("u1", "sess-outage", "t1")
    assert conv.messages == []


async def test_execute_rate_limited_does_not_persist_anywhere():
    fake = FakeContainer()
    uc = _wire_process_message(fake, _RateLimitedLLM(retry_after=9.0))
    events: list[dict] = []

    async def sink(ev: dict) -> None:
        events.append(ev)

    result = await uc.execute(
        user_id="u1",
        message="Explain transformers in detail.",
        session_id="sess-429",
        tenant_id="t1",
        on_event=sink,
    )

    assert result.is_error is True
    assert result.error_kind == "rate_limit"
    assert "rate-limiting" in result.response.lower()
    assert "9 seconds" in result.response.lower()

    answer_events = [e for e in events if e.get("type") == "answer"]
    assert len(answer_events) == 1
    assert answer_events[0]["is_error"] is True
    assert answer_events[0]["ephemeral"] is True

    assert fake.memory_repo.memories == {}
    assert fake.history_store.get_session("sess-429", "u1", "t1") is None
    assert "session:t1:sess-429" not in fake.working_memory.store_
    conv = await fake.session_manager.get_or_create("u1", "sess-429", "t1")
    assert conv.messages == []


async def test_execute_structured_errors_do_not_persist_and_rollback():
    schema = JSONSchema(
        type="object",
        properties={"title": {"type": "string"}},
        required=["title"],
    )

    for llm, expected_kind in [
        (_UnavailableLLM(), "llm_unavailable"),
        (_InvalidJsonLLM(), "structured_invalid"),
    ]:
        fake = FakeContainer()
        uc = _wire_process_message(fake, llm)
        events: list[dict] = []

        async def sink(ev: dict) -> None:
            events.append(ev)

        result = await uc.execute_structured(
            user_id="u1",
            message="Summarize this report.",
            schema=schema,
            session_id="sess-struct",
            tenant_id="t1",
            max_repairs=1,
            on_event=sink,
        )

        assert result.is_error is True
        assert result.error_kind == expected_kind
        assert result.structured is None
        answer_events = [e for e in events if e.get("type") == "answer"]
        assert len(answer_events) == 1
        assert answer_events[0]["is_error"] is True
        assert answer_events[0]["ephemeral"] is True
        assert fake.memory_repo.memories == {}
        conv = await fake.session_manager.get_or_create("u1", "sess-struct", "t1")
        assert conv.messages == []


async def test_session_manager_refuses_error_and_blank_turns():
    store = ChatHistoryStore(path=None)
    mgr = SessionManager(FakeShortTermMemory(), conversation_store=store)
    conv = Conversation(session_id="s-guard", user_id="u1", tenant_id="t1")
    conv.add_message(MessageRole.USER, "hello")

    assert await mgr.remember_turn(conv, "hello", "error text", is_error=True) is False
    assert await mgr.remember_turn(conv, "hello", "   ") is False
    assert store.get_session("s-guard", "u1", "t1") is None

    assert await mgr.remember_turn(conv, "hello", "real reply") is True
    saved = store.get_session("s-guard", "u1", "t1")
    assert saved is not None
    assert [m["content"] for m in saved["messages"]] == ["hello", "real reply"]


def test_history_store_filters_ephemeral_and_error_messages(tmp_path: Path):
    store = ChatHistoryStore(path=tmp_path / "chat_history.json")
    created = store.create_session(
        user_id="u1",
        tenant_id="t1",
        session_id="s-filter",
        messages=[
            {"id": "m1", "role": "user", "content": "hi"},
            {"id": "m2", "role": "assistant", "content": "boom", "is_error": True},
            {"id": "m3", "role": "assistant", "content": "temp", "ephemeral": True},
            {"id": "m4", "role": "assistant", "content": "meta-err", "metadata": {"is_error": True}},
        ],
    )
    assert [m["id"] for m in created["messages"]] == ["m1"]

    updated = store.append_messages(
        "s-filter",
        "u1",
        "t1",
        messages=[
            {"id": "m5", "role": "assistant", "content": "bad", "is_error": True},
            {"id": "m6", "role": "assistant", "content": "good reply"},
            {"id": "m7", "role": "assistant", "content": "transient", "metadata": {"ephemeral": True}},
        ],
    )
    assert updated is not None
    assert [m["id"] for m in updated["messages"]] == ["m1", "m6"]


def test_history_store_concurrent_writes_and_corrupt_backup(tmp_path: Path):
    history_path = tmp_path / "chat_history.json"
    history_path.write_text("{not valid json", encoding="utf-8")

    store = ChatHistoryStore(path=history_path)
    errors: list[BaseException] = []

    def writer(idx: int) -> None:
        try:
            for j in range(5):
                store.append_messages(
                    f"s-{idx}",
                    "u1",
                    "t1",
                    messages=[
                        {"id": f"u-{idx}-{j}", "role": "user", "content": f"msg {idx}-{j}"},
                        {"id": f"a-{idx}-{j}", "role": "assistant", "content": f"ans {idx}-{j}"},
                    ],
                )
        except BaseException as exc:  # pragma: no cover - captured for assertion
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    backups = list(tmp_path.glob("chat_history.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{not valid json"

    reloaded = ChatHistoryStore(path=history_path)
    assert len(reloaded.list_sessions("u1", "t1")) == 6
    assert not list(tmp_path.glob("*.tmp"))


def test_chat_and_stream_routes_emit_error_metadata_flags():
    app = create_app()
    fake = FakeContainer()
    _wire_process_message(fake, _UnavailableLLM())
    app.state.container = fake

    with TestClient(app) as client:
        client.app.state.container = fake
        r = client.post("/v1/chat", json={"message": "hello", "session_id": "route-err"}, headers=AUTH)
        assert r.status_code == 200
        body = r.json()
        assert "briefly unavailable" in body["response"].lower()
        assert body["is_error"] is True
        assert body["error_kind"] == "llm_unavailable"
        assert body["ephemeral"] is True

        sr = client.post(
            "/v1/chat/stream", json={"message": "hello", "session_id": "stream-err"}, headers=AUTH
        )
        assert sr.status_code == 200
        frames = [json.loads(line[6:]) for line in sr.text.splitlines() if line.startswith("data: ")]
        answer_frames = [f for f in frames if f.get("type") == "answer"]
        meta_frames = [f for f in frames if f.get("type") == "metadata"]
        assert answer_frames and answer_frames[-1]["is_error"] is True
        assert answer_frames[-1]["ephemeral"] is True
        assert meta_frames and meta_frames[-1]["is_error"] is True
        assert meta_frames[-1]["error_kind"] == "llm_unavailable"
        assert meta_frames[-1]["ephemeral"] is True

    assert fake.history_store.get_session("route-err", "u1", "t1") is None
    assert fake.history_store.get_session("stream-err", "u1", "t1") is None
