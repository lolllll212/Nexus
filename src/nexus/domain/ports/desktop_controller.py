"""The port through which the agent can drive a desktop.

The application layer never imports a concrete desktop driver: it speaks to
this port, and the composition root picks the adapter (Windows today, a
headless fake in tests). That is what makes the approval gate and the kill
switch testable without a display.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from nexus.domain.value_objects.computer_use import ComputerAction


class DesktopUnavailableError(RuntimeError):
    """Raised when there is no desktop to drive (headless host, no display)."""


class DesktopController(ABC):
    """A desktop the agent can observe and act on."""

    @abstractmethod
    def screen_size(self) -> tuple[int, int]:
        """The size of the primary screen in pixels."""

    @abstractmethod
    def list_windows(self) -> list[dict[str, Any]]:
        """The visible top-level windows, with their titles and handles."""

    @abstractmethod
    def capture_screen(self) -> dict[str, Any]:
        """A screenshot of the primary screen (PNG bytes plus its size)."""

    @abstractmethod
    def perform(self, action: ComputerAction) -> dict[str, Any]:
        """Carry out one action and describe what happened."""
