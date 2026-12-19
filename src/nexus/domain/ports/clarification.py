"""Clarification question rendezvous port.

Decouples the conscious ReAct loop from HTTP route globals so clarification
questions can be backed by in-process events or a distributed store (e.g. Redis).
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class ClarificationStore(ABC):
    """Cross-layer rendezvous for pending user clarification questions."""

    @abstractmethod
    async def wait_for_answer(self, key: str, timeout: float = 300.0) -> str:
        """Park until an answer arrives for ``key`` or ``timeout`` elapses."""

    @abstractmethod
    async def submit_answer(self, key: str, answer: str) -> None:
        """Record an answer for ``key`` and wake any waiting coroutine."""
