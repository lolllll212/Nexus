"""Opt-in execution limits shared by the sandbox adapters.

Default behavior is unchanged: timeouts, output caps, bridge limits and Docker
resource ceilings stay in force. Setting ``NEXUS_TOOL_EXEC_UNLIMITED`` to a
truthy value (``1``, ``true``, ``yes``, ``on``, ``unlimited``) removes those
limits for local, trusted runs. Security isolation (network/read-only/caps in
Docker, allowlists and approval gates) is never disabled by this switch.

The switch is read on every call so tests and long-running processes can flip
it at runtime without rebuilding adapters.
"""

from __future__ import annotations

import os
from typing import Any

UNLIMITED_ENV = "NEXUS_TOOL_EXEC_UNLIMITED"
_TRUTHY = frozenset({"1", "true", "yes", "on", "unlimited", "enable", "enabled"})


def unlimited_enabled() -> bool:
    """True when the operator opted into unlimited tool execution."""
    return os.getenv(UNLIMITED_ENV, "").strip().lower() in _TRUTHY


def tool_timeout(value: Any = None, default: int = 30, maximum: int | None = None) -> int:
    """Return 0 (unlimited) in unlimited mode, else a timeout in seconds.

    Invalid or missing values fall back to ``default``; otherwise the value is
    forwarded unchanged to preserve each sandbox adapter's existing semantics.
    """
    if unlimited_enabled():
        return 0
    try:
        seconds = int(value) if value is not None else default
    except (TypeError, ValueError):
        seconds = default
    if maximum is not None:
        seconds = min(seconds, maximum)
    return seconds


def script_timeout(value: Any, default: int, maximum: int) -> int | None:
    """Clamp a script timeout; ``None`` means unlimited."""
    if unlimited_enabled():
        return None
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        seconds = default
    return max(1, min(seconds, maximum))


def sub_call_limit(default: int) -> int:
    """Cap on bridge sub-calls per script (effectively unbounded when unlimited)."""
    return 2**31 - 1 if unlimited_enabled() else default


def output_char_limit(default: int) -> int | None:
    """Output truncation budget; ``None`` means do not truncate."""
    return None if unlimited_enabled() else default


def byte_limit(default: int) -> int | None:
    """Byte cap for bridge payloads; ``None`` means no cap."""
    return None if unlimited_enabled() else default


def wait_timeout(default: float | int | None) -> float | int | None:
    """Timeout passed to ``asyncio.wait_for``; ``None`` waits forever."""
    return None if unlimited_enabled() else default
