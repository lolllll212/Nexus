"""Session memory regression: transcripts survive a cold start.

Nexus appeared to "forget" a conversation for two compounding reasons:

1. ``SessionManager`` restored only from ``ShortTermMemory``, an in-process,
   TTL'd cache. A restart wiped it and nothing rehydrated the session.
2. Even a warm cache raised ``ValueError`` while restoring, because
   ``to_llm_context`` emits the provider spelling ``assistant`` while the enum
   spells the same role ``nexus``, so ``MessageRole("assistant")`` rejected any
   transcript that contained an answer — exactly the message you'd most want to
   keep.

These tests assert the fix at three levels: the entity (role aliasing,
bounded restore), the manager (durable store + working-memory restore, cache
eviction), and the pipeline (a turn written through
``ProcessMessageUseCase`` is still there after a simulated restart).
"""

from __future__ import annotations

import uuid

from nexus.application.cortex.session_manager import SessionManager
from nexus.domain.entities.conversation import Conversation, MessageRole, llm_role
from nexus.infrastructure.adapters.inmemory.short_term_memory import InMemoryShortTermMemory
from nexus.infrastructure.adapters.persistence.chat_history_store import ChatHistoryStore
from tests.fakes.container import FakeContainer


def test_role_aliasing_accepts_provider_spellings():
    """Stored transcripts use ``assistant``; the enum accepts them back."""
    assert MessageRole.from_value("assistant") is MessageRole.NEXUS
    assert MessageRole.from_value("nexus") is MessageRole.NEXUS
    assert MessageRole.from_value("user") is MessageRole.USER
    assert MessageRole.from_value("unknown-role") is MessageRole.USER

    # Provider-facing spelling is stable across the boundary.
    assert llm_role(MessageRole.NEXUS) == "assistant"
    assert llm_role(MessageRole.USER) == "user"


def test_restore_messages_builds_from_stored_rows():
    conv = Conversation(session_id="s1", user_id="u1", tenant_id="t1")
    restored = conv.restore_messages(
        [
            {"role": "user", "content": "first"},
            {"role": "assistant", "content": "second"},
            {"role": "garbage", "content": "dropped"},  # unknown role -> user
            {"role": "user", "content": ""},  # empty content is skipped
        ]
    )
    assert restored == 3
    assert [(m.role.value, m.content) for m in conv.messages] == [
        ("user", "first"),
        ("nexus", "second"),
        ("user", "dropped"),
    ]


def test_to_llm_context_can_send_whole_transcript():
    conv = Conversation(session_id="s1", user_id="u1", tenant_id="t1")
    for i in range(12):
        conv.add_message(MessageRole.USER if i % 2 == 0 else MessageRole.NEXUS, f"msg {i}")

    # n=None sends everything; the old default of 10 dropped eight messages.
    assert len(conv.to_llm_context(None)) == 12
    assert len(conv.to_llm_context(4)) == 4


def test_sessionmanager_restores_from_durable_store_after_restart():
    """Same durable store, two managers = simulated process restart."""
    store = ChatHistoryStore(path=None)

    # Process 1: one exchange.
    p1 = SessionManager(InMemoryShortTermMemory(), conversation_store=store)
    import asyncio

    async def main():
        c1 = await p1.get_or_create("s1", "u1", "t1")
        c1.add_message(MessageRole.USER, "my code word is TANGERINE42")
        assert await p1.remember_turn(c1, "my code word is TANGERINE42", "Noted.")

        # Process 2: same disk, empty fast tier.
        p2 = SessionManager(InMemoryShortTermMemory(), conversation_store=store)
        restored = await p2.get_or_create("s1", "u1", "t1")
        return restored

    restored = asyncio.run(main())
    assert [(m.role.value, m.content) for m in restored.messages] == [
        ("user", "my code word is TANGERINE42"),
        ("nexus", "Noted."),
    ]


def test_sessionmanager_restores_from_working_memory_without_durable_store():
    """Cold start against a warm TTL cache still recovers past messages."""
    wm = InMemoryShortTermMemory()
    p1 = SessionManager(wm)

    import asyncio

    async def main():
        c = await p1.get_or_create("s2", "u1", "t1")
        c.add_message(MessageRole.USER, "hi")
        c.add_message(MessageRole.NEXUS, "hello")
        await wm.set(
            "session:t1:s2",
            {"recent": c.to_llm_context(None)},
            ttl_seconds=3600,
        )
        # Fresh manager = restart, same cache.
        return await SessionManager(wm).get_or_create("s2", "u1", "t1")

    restored = asyncio.run(main())
    assert [(m.role.value, m.content) for m in restored.messages] == [
        ("user", "hi"),
        ("nexus", "hello"),
    ]


def test_unknown_session_is_fresh_and_foreign_owner_sees_nothing():
    store = ChatHistoryStore(path=None)
    import asyncio

    async def main():
        p = SessionManager(InMemoryShortTermMemory(), conversation_store=store)
        fresh = await p.get_or_create("never-seen", "u1", "t1")
        foreign = await p.get_or_create("s1", "intruder", "t1")
        return fresh, foreign

    fresh, foreign = asyncio.run(main())
    assert fresh.messages == []
    assert foreign.messages == []


def test_pipeline_turn_survives_simulated_restart():
    """End-to-end through ProcessMessageUseCase with FakeContainer.

    The regression: the old role-aliasing bug raised ValueError when restoring
    any transcript that contained an answer, so a second call over the same
    session crashed. This asserts two calls succeed and that the durable
    transcript actually received the turns (independent of what the fake LLM
    says).
    """
    container = FakeContainer()
    store = container.history_store

    import asyncio

    async def main():
        first = await container.process_message.execute(
            user_id="u1",
            message="Remember the code word TANGERINE42.",
            session_id="s-pipeline",
            tenant_id="t1",
        )
        second = await container.process_message.execute(
            user_id="u1",
            message="What was the code word? Answer in one word.",
            session_id="s-pipeline",
            tenant_id="t1",
        )
        return first, second

    first, second = asyncio.run(main())
    assert first.session_id == "s-pipeline"
    assert second.session_id == "s-pipeline"

    # The turn really landed in the durable transcript - not just the
    # in-process cache that a restart would wipe.
    assert store.session_exists("s-pipeline", "u1", "t1")
    turns = store.load_turns("s-pipeline", "u1", "t1")
    assert any(t["content"] == "Remember the code word TANGERINE42." for t in turns)

    # A fresh manager (simulated restart) reloads those messages instead of
    # starting empty, and does not raise on the ``assistant`` role spelling.
    async def restarted():
        p2 = SessionManager(InMemoryShortTermMemory(), conversation_store=store, replay_messages=40)
        restored = await p2.get_or_create("s-pipeline", "u1", "t1")
        return [m.content for m in restored.messages]

    contents = asyncio.run(restarted())
    assert "Remember the code word TANGERINE42." in contents


def test_session_cache_evicts_when_full():
    import asyncio

    async def main():
        p = SessionManager(InMemoryShortTermMemory(), cache_size=2)
        c1 = await p.get_or_create("s1", "u1", "t1")
        await p.get_or_create("s2", "u1", "t1")
        c3 = await p.get_or_create("s3", "u1", "t1")
        return p.cached_session_ids(), c1, c3

    ids, c1, c3 = asyncio.run(main())
    assert ids == ["s2", "s3"], ids
    assert c1.session_id not in ids


def test_warm_restart_restores_in_process():
    """The same durable store across manager instances replays turns."""
    store = ChatHistoryStore(path=None)
    import asyncio

    async def main():
        p1 = SessionManager(InMemoryShortTermMemory(), conversation_store=store)
        c1 = await p1.get_or_create("s4", "u1", "t1")
        assert await p1.remember_turn(c1, "alpha", "beta")

        p2 = SessionManager(InMemoryShortTermMemory(), conversation_store=store)
        restored = await p2.get_or_create("s4", "u1", "t1")
        return [(m.role.value, m.content) for m in restored.messages]

    assert asyncio.run(main()) == [("user", "alpha"), ("nexus", "beta")]


def test_new_session_id_when_none():
    store = ChatHistoryStore(path=None)
    import asyncio

    async def main():
        p = SessionManager(InMemoryShortTermMemory(), conversation_store=store)
        c = await p.get_or_create(None, "u1", "t1")
        return c.session_id

    sid = asyncio.run(main())
    assert uuid.UUID(sid)
