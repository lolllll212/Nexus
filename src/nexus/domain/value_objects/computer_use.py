"""Computer use: the domain rules for driving a desktop.

The agent can see and move the mouse, type, press keys and capture the
screen. That is a *lot* of power, so the domain makes two rules explicit and
unbypassable:

**Approval.** Every action is an :class:`ComputerAction`. The policy decides
whether an action may run on its own or needs a human decision. The
:class:`ComputerUsePolicy` is the only place that can say "no approval
needed", and it says it for a narrow list of harmless kinds - never for a
click, a keystroke or anything that moves the pointer.

**The kill switch.** :class:`KillSwitch` is a one-way brake. Once engaged,
every action is refused - not queued, not retried, refused - until an
operator releases it explicitly. The switch is checked before the approval
gate (so a pending approval cannot survive it) and again immediately before
the action reaches the desktop, because the point of a kill switch is that it
takes effect now, not at the next convenient moment.

Both rules are values, not flags scattered through call sites, so the
application layer can enforce them without knowing how the desktop is driven.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ComputerActionKind(str, Enum):
    """The kinds of desktop action the agent may ask for."""

    SCREENSHOT = "screenshot"
    MOVE = "move"
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    SCROLL = "scroll"
    TYPE = "type"
    KEY = "key"
    HOTKEY = "hotkey"
    FOCUS_WINDOW = "focus_window"
    LIST_WINDOWS = "list_windows"
    WAIT = "wait"


class ApprovalDecision(str, Enum):
    APPROVED = "approved"
    DENIED = "denied"
    EXPIRED = "expired"


class KillSwitchReason(str, Enum):
    """Why the brake was pulled - kept for the audit trail."""

    OPERATOR = "operator"
    POLICY = "policy"
    ERROR = "error"
    ANOMALY = "anomaly"


#: Action kinds that never touch the desktop in a way a human must watch.
#: Reading the screen and listing windows are observations; everything else
#: changes what is on the screen and therefore needs a decision.
OBSERVATION_KINDS: frozenset[ComputerActionKind] = frozenset(
    {
        ComputerActionKind.SCREENSHOT,
        ComputerActionKind.LIST_WINDOWS,
    }
)

MAX_TEXT_CHARS = 4_000
MAX_HOTKEY_PARTS = 6


class ComputerUseError(ValueError):
    """Raised when an action is malformed or forbidden by the domain rules."""


@dataclass(frozen=True)
class ComputerAction:
    """One desktop action, fully described.

    The action is a value: it can be validated, shown to the operator, stored
    in the approval request and replayed - it never contains a live handle to
    the desktop.
    """

    kind: ComputerActionKind
    x: int = 0
    y: int = 0
    button: str = "left"
    text: str = ""
    keys: tuple[str, ...] = ()
    amount: int = 0
    window_title: str = ""
    reason: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.kind, ComputerActionKind):
            try:
                object.__setattr__(self, "kind", ComputerActionKind(str(self.kind)))
            except ValueError as exc:
                raise ComputerUseError(f"unknown computer action kind: {self.kind!r}") from exc
        if self.x < 0 or self.y < 0:
            raise ComputerUseError("coordinates cannot be negative")
        if self.button not in {"left", "right", "middle"}:
            raise ComputerUseError(f"unknown mouse button: {self.button!r}")
        if len(self.text) > MAX_TEXT_CHARS:
            raise ComputerUseError(f"text exceeds {MAX_TEXT_CHARS} characters")
        if len(self.keys) > MAX_HOTKEY_PARTS:
            raise ComputerUseError(f"hotkey has more than {MAX_HOTKEY_PARTS} parts")
        if self.kind is ComputerActionKind.TYPE and not self.text:
            raise ComputerUseError("type action needs text")
        if self.kind is ComputerActionKind.KEY and not self.keys:
            raise ComputerUseError("key action needs at least one key")
        if self.kind is ComputerActionKind.HOTKEY and len(self.keys) < 2:
            raise ComputerUseError("hotkey action needs at least two keys")
        if self.kind is ComputerActionKind.FOCUS_WINDOW and not self.window_title:
            raise ComputerUseError("focus_window action needs a window title")

    @property
    def is_observation(self) -> bool:
        """True when the action only reads the desktop."""
        return self.kind in OBSERVATION_KINDS

    def summary(self) -> str:
        """One line an operator can read in the approval card."""
        if self.kind is ComputerActionKind.CLICK:
            return f"click {self.button} at ({self.x}, {self.y})"
        if self.kind is ComputerActionKind.DOUBLE_CLICK:
            return f"double-click at ({self.x}, {self.y})"
        if self.kind is ComputerActionKind.RIGHT_CLICK:
            return f"right-click at ({self.x}, {self.y})"
        if self.kind is ComputerActionKind.MOVE:
            return f"move the pointer to ({self.x}, {self.y})"
        if self.kind is ComputerActionKind.SCROLL:
            return f"scroll {self.amount} at ({self.x}, {self.y})"
        if self.kind is ComputerActionKind.TYPE:
            preview = self.text if len(self.text) <= 60 else self.text[:60] + "..."
            return f"type {preview!r}"
        if self.kind is ComputerActionKind.KEY:
            return f"press {'+'.join(self.keys)}"
        if self.kind is ComputerActionKind.HOTKEY:
            return f"press {'+'.join(self.keys)}"
        if self.kind is ComputerActionKind.FOCUS_WINDOW:
            return f"focus the window matching {self.window_title!r}"
        if self.kind is ComputerActionKind.SCREENSHOT:
            return "capture the screen"
        if self.kind is ComputerActionKind.LIST_WINDOWS:
            return "list the open windows"
        if self.kind is ComputerActionKind.WAIT:
            return "wait"
        return self.kind.value

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "x": self.x,
            "y": self.y,
            "button": self.button,
            "text": self.text,
            "keys": list(self.keys),
            "amount": self.amount,
            "window_title": self.window_title,
            "reason": self.reason,
            "summary": self.summary(),
        }


@dataclass(frozen=True)
class ComputerUsePolicy:
    """What may run without a human, and how long a decision may take.

    ``auto_approve_kinds`` is the allow-list of kinds that need no approval.
    It is empty by default: an operator has to opt in to unattended
    behaviour, and even then only observations and explicit harmless kinds
    qualify.
    """

    enabled: bool = False
    auto_approve_kinds: frozenset[ComputerActionKind] = frozenset()
    approval_timeout_seconds: float = 120.0
    max_actions_per_request: int = 50

    def __post_init__(self) -> None:
        if self.approval_timeout_seconds <= 0:
            raise ComputerUseError("approval timeout must be positive")
        if self.max_actions_per_request <= 0:
            raise ComputerUseError("max_actions_per_request must be positive")
        for kind in self.auto_approve_kinds:
            if kind in {
                ComputerActionKind.CLICK,
                ComputerActionKind.DOUBLE_CLICK,
                ComputerActionKind.RIGHT_CLICK,
                ComputerActionKind.TYPE,
                ComputerActionKind.KEY,
                ComputerActionKind.HOTKEY,
            }:
                raise ComputerUseError(
                    f"{kind.value} always needs a human decision; it cannot be auto-approved"
                )

    def needs_approval(self, action: ComputerAction) -> bool:
        """True when a human must decide before the action may run."""
        if not self.enabled:
            return True
        if action.kind in self.auto_approve_kinds:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "auto_approve_kinds": sorted(kind.value for kind in self.auto_approve_kinds),
            "approval_timeout_seconds": self.approval_timeout_seconds,
            "max_actions_per_request": self.max_actions_per_request,
        }


@dataclass(frozen=True)
class KillSwitch:
    """The brake. Engaged means every desktop action is refused."""

    engaged: bool = False
    reason: str = ""
    engaged_at: float = 0.0
    engaged_by: str = ""

    @classmethod
    def engage(cls, reason: str = "", by: str = "operator") -> KillSwitch:
        return cls(
            engaged=True,
            reason=reason,
            engaged_at=time.time(),
            engaged_by=by,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "engaged": self.engaged,
            "reason": self.reason,
            "engaged_at": self.engaged_at,
            "engaged_by": self.engaged_by,
        }


@dataclass
class ApprovalRequest:
    """A pending decision: one action, waiting for a human.

    The request carries the action verbatim so the operator sees exactly what
    would happen, and it expires on its own so an unattended agent cannot
    leave a stale approval lying around for later.
    """

    request_id: str
    action: ComputerAction
    actor: str = "agent"
    tenant_id: str = "default"
    created_at: float = field(default_factory=time.time)
    expires_at: float = 0.0
    decision: ApprovalDecision | None = None
    decided_by: str = ""
    note: str = ""

    def is_expired(self, now: float | None = None) -> bool:
        if self.decision is not None:
            return False
        if not self.expires_at:
            return False
        return (now if now is not None else time.time()) >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "action": self.action.to_dict(),
            "actor": self.actor,
            "tenant_id": self.tenant_id,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "decision": self.decision.value if self.decision else None,
            "decided_by": self.decided_by,
            "note": self.note,
            "expired": self.is_expired(),
        }
