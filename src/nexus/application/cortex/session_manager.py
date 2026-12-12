"""
SessionManager - manages the working memory of the conscious loop.

Pure application logic backed by the ShortTermMemory and ConversationStore
ports. Two tiers, for two different reasons:

* ``ShortTermMemory`` is the *fast* tier. It holds the live working set with a
  TTL, so an idle session's context can be dropped without losing the
  conversation.
* ``ConversationStore`` is the *durable* tier. It holds the transcript on disk,
  so a restart (or a TTL expiry, or a second replica) still finds the session.

Restoring only from the fast tier is what made Nexus appear to forget: the
in-process backend never survives a restart, and the restore path itself raised
``ValueError`` on the ``assistant`` role, so even a warm cache silently fell
back to an empty conversation.
"""

from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from typing import Any

from nexus.domain.entities.conversation import Conversation
from nexus.domain.ports.conversation_store import ConversationStore
from nexus.domain.ports.memory_repository import ShortTermMemory

logger = logging.getLogger("nexus.session")

# How many past messages a cold restore replays into the conversation. The
# transcript keeps up to 500 turns; replaying all of them would spend the whole
# context budget on history, so a cold start gets the recent tail.
DEFAULT_REPLAY_MESSAGES = 40

# Sessions kept resident per process. The old cache was unbounded, so a
# long-lived server accumulated one Conversation per session forever.
DEFAULT_CACHE_SIZE = 256


class SessionManager:
    """Creates and restores conversation sessions."""

    def __init__(
        self,
        working_memory: ShortTermMemory,
        conversation_store: ConversationStore | None = None,
        replay_messages: int = DEFAULT_REPLAY_MESSAGES,
        cache_size: int = DEFAULT_CACHE_SIZE,
    ) -> None:
        self._working_memory = working_memory
        self._conversations = conversation_store
        self._replay_messages = max(0, replay_messages)
        self._cache_size = max(1, cache_size)
        self._cache: OrderedDict[str, Conversation] = OrderedDict()

    async def get_or_create(
        self, session_id: str | None, user_id: str, tenant_id: str = "default"
    ) -> Conversation:
        if session_id and session_id in self._cache:
            self._cache.move_to_end(session_id)
            return self._cache[session_id]

        if session_id:
            conv = await self._restore(session_id, user_id, tenant_id)
            if conv is not None:
                self._remember_in_cache(conv)
                return conv

        conv = Conversation(
            session_id=session_id or str(__import__("uuid").uuid4()),
            user_id=user_id,
            tenant_id=tenant_id,
        )
        self._remember_in_cache(conv)
        return conv

    async def _restore(self, session_id: str, user_id: str, tenant_id: str) -> Conversation | None:
        """Rebuild a session from the fast tier, then the durable one.

        Returns ``None`` only when neither tier knows the session, which is the
        one case where a brand-new conversation is correct.
        """
        conv = Conversation(session_id=session_id, user_id=user_id, tenant_id=tenant_id)

        restored_count, known = await self._restore_from_working_memory(conv)
        if restored_count == 0:
            restored_count = self._restore_from_store(conv)

        # A payload with no messages is still a known session: the working set
        # may have aged out while the room's emotional state survived. Treating
        # that as "unknown" and handing back a fresh Conversation is exactly how
        # a restored room forgets its mood.
        if restored_count == 0 and not known:
            return None
        logger.debug("Restored session %s with %d messages", session_id, restored_count)
        return conv

    async def _restore_from_working_memory(self, conv: Conversation) -> tuple[int, bool]:
        """Return ``(messages_restored, session_known)`` from the fast tier."""
        key = f"session:{conv.tenant_id}:{conv.session_id}"
        try:
            restored = await self._working_memory.get(key)
        except Exception as exc:  # a downed Redis must not take a chat down
            logger.debug("Working-memory restore failed for %s: %s", conv.session_id, exc)
            return 0, False
        if not restored:
            return 0, False

        rows = restored.get("recent") or []
        count = conv.restore_messages(list(rows), keep_last=self._replay_messages or None)

        emo = restored.get("emotional_state")
        if emo:
            try:
                from nexus.domain.value_objects.emotion import EmotionalState

                conv.emotional_state = EmotionalState(**emo)
            except Exception as exc:
                logger.debug("Emotional-state restore failed for %s: %s", conv.session_id, exc)
        return count, True

    def _restore_from_store(self, conv: Conversation) -> int:
        if self._conversations is None:
            return 0
        try:
            rows = self._conversations.load_turns(
                conv.session_id,
                conv.user_id,
                conv.tenant_id,
                limit=self._replay_messages or None,
            )
        except Exception as exc:
            logger.debug("Durable restore failed for %s: %s", conv.session_id, exc)
            return 0
        return conv.restore_messages(list(rows))

    def _remember_in_cache(self, conv: Conversation) -> None:
        self._cache[conv.session_id] = conv
        self._cache.move_to_end(conv.session_id)
        while len(self._cache) > self._cache_size:
            evicted, _ = self._cache.popitem(last=False)
            logger.debug("Evicted session %s from the resident cache", evicted)

    async def remember_turn(
        self,
        conv: Conversation,
        user_message: str,
        assistant_message: str,
        *,
        model: str | None = None,
        user_message_id: str | None = None,
        assistant_message_id: str | None = None,
    ) -> bool:
        """Write the exchange to the durable transcript.

        Called after the answer is produced, so a failed turn is never half
        stored. Returns True when the transcript was written.

        The store rewrites its whole document per append, so the write runs on
        a worker thread: a 1 MB+ transcript used to stall the event loop (and
        with it every concurrent request) for tens of milliseconds per turn.
        Stores that expose the off-loop variant get used directly; any other
        ``ConversationStore`` is still called from a worker thread.
        """
        if self._conversations is None:
            return False
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc).isoformat()
        turns: list[dict[str, Any]] = [
            {
                "id": user_message_id or f"{conv.session_id}:u:{len(conv.messages)}:{now}",
                "role": "user",
                "content": user_message,
                "timestamp": now,
            },
            {
                "id": assistant_message_id or f"{conv.session_id}:a:{len(conv.messages)}:{now}",
                "role": "assistant",
                "content": assistant_message,
                "timestamp": now,
                "model": model,
            },
        ]
        try:
            append_async = getattr(self._conversations, "append_turns_async", None)
            if callable(append_async):
                await append_async(
                    conv.session_id,
                    conv.user_id,
                    conv.tenant_id,
                    turns,
                    model=model,
                )
            else:
                await asyncio.to_thread(
                    self._conversations.append_turns,
                    conv.session_id,
                    conv.user_id,
                    conv.tenant_id,
                    turns,
                    model=model,
                )
            return True
        except Exception as exc:
            logger.warning("Durable transcript write failed for %s: %s", conv.session_id, exc)
            return False

    def forget(self, session_id: str) -> None:
        """Drop a session from the resident cache (used after a delete/rename)."""
        self._cache.pop(session_id, None)

    def cached_session_ids(self) -> list[str]:
        return list(self._cache)
