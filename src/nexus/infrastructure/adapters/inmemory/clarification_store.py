"""In-memory ClarificationStore adapter for single-process deployments and tests."""

from __future__ import annotations

import asyncio

from nexus.domain.ports.clarification import ClarificationStore


class InMemoryClarificationStore(ClarificationStore):
    """Process-local asyncio.Event rendezvous for clarification questions."""

    def __init__(self) -> None:
        self._pending: dict[str, asyncio.Event] = {}
        self._answers: dict[str, str] = {}

    async def wait_for_answer(self, key: str, timeout: float = 300.0) -> str:
        event = asyncio.Event()
        self._pending[key] = event
        # If an answer raced ahead of registration, deliver it immediately.
        if key in self._answers:
            self._pending.pop(key, None)
            return self._answers.pop(key)
        try:
            await asyncio.wait_for(event.wait(), timeout=timeout)
            return self._answers.pop(key, "")
        except TimeoutError:
            return "[TIMEOUT] User did not respond in time"
        finally:
            self._pending.pop(key, None)

    async def submit_answer(self, key: str, answer: str) -> None:
        self._answers[key] = answer
        event = self._pending.get(key)
        if event is not None:
            event.set()
