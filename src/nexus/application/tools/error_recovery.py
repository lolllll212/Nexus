"""Top-level error handling with quality grading and gated self-healing.

Any workflow can route an uncaught exception here (the FastAPI app installs it
as a global handler). The handler is deliberately defensive:

* redacts credentials from the message before it is logged or returned,
* classifies the failure (transient / dependency / logic / safety),
* grades the explanation with the shared ``execution_quality`` contract,
* optionally runs a bounded defensive audit,
* optionally invokes ``SelfHealUseCase`` through an *injected* hook (which is
  itself budget- and approval-gated), never directly.

It never writes files, never retries automatically and never modifies code.
"""

from __future__ import annotations

import hashlib
import inspect
import re
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from nexus.domain.value_objects.execution_quality import (
    assess_response_quality,
    build_execution_profile,
)

_SECRET_RE = re.compile(
    r"(?i)([A-Za-z0-9_-]*(?:api[_-]?key|token|password|secret|authorization|bearer)"
    r"[A-Za-z0-9_-]*)\s*[=:]\s*(?!Bearer\s+\[REDACTED\]|\[REDACTED\])\S+"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")
_AUTH_RE = re.compile(r"(?i)\bauthorization\s*:\s*bearer\s+\S+")
_BACKOFF = {"transient": 1.0, "dependency": 5.0, "logic": 0.0, "safety": 0.0, "unknown": 2.0}

_TRANSIENT = (TimeoutError, ConnectionError, OSError)
_DEPENDENCY = (ImportError, ModuleNotFoundError, AttributeError)
_SAFETY = (PermissionError,)


def redact(text: str) -> str:
    """Strip credential-shaped substrings from an error message."""
    cleaned = _AUTH_RE.sub("Authorization: Bearer [REDACTED]", str(text or ""))
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    cleaned = _SECRET_RE.sub(r"\1=[REDACTED]", cleaned)
    return cleaned[:600]


@dataclass
class ErrorRecoveryReport:
    error_type: str
    message: str
    classification: str
    retryable: bool
    backoff_seconds: float
    context: dict[str, Any] = field(default_factory=dict)
    quality: dict[str, Any] = field(default_factory=dict)
    audit: dict[str, Any] = field(default_factory=dict)
    heal: dict[str, Any] = field(default_factory=dict)
    recovery_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": self.error_type,
            "message": self.message,
            "classification": self.classification,
            "retryable": self.retryable,
            "backoff_seconds": self.backoff_seconds,
            "context": self.context,
            "quality": self.quality,
            "audit": self.audit,
            "heal": self.heal,
            "recovery_id": self.recovery_id,
            "note": "No automatic code modification was performed.",
        }


HealHook = Callable[[dict[str, Any]], Any | Awaitable[Any]]
AuditHook = Callable[[dict[str, Any]], Any | Awaitable[Any]]


class TopLevelErrorHandler:
    """One handler for every workflow's uncaught failure."""

    def __init__(self, heal_hook: HealHook | None = None, audit_hook: AuditHook | None = None) -> None:
        self._heal_hook = heal_hook
        self._audit_hook = audit_hook

    @staticmethod
    def classify(exc: BaseException) -> str:
        if isinstance(exc, _SAFETY):
            return "safety"
        if isinstance(exc, _TRANSIENT):
            return "transient"
        if isinstance(exc, _DEPENDENCY):
            return "dependency"
        if isinstance(exc, (ValueError, TypeError, KeyError, IndexError, AssertionError)):
            return "logic"
        return "unknown"

    @staticmethod
    async def _maybe(value: Any | Awaitable[Any]) -> Any:
        return await value if inspect.isawaitable(value) else value

    async def handle(self, exc: BaseException, context: dict[str, Any] | None = None) -> ErrorRecoveryReport:
        context = dict(context or {})
        classification = self.classify(exc)
        message = redact(f"{type(exc).__name__}: {exc}")
        report = ErrorRecoveryReport(
            error_type=type(exc).__name__,
            message=message,
            classification=classification,
            retryable=classification in {"transient", "dependency"},
            backoff_seconds=_BACKOFF[classification],
            context=context,
        )

        answer = (
            f"Workflow error {report.error_type} classified as {classification}. "
            f"Retryable: {report.retryable}. Suggested backoff: {report.backoff_seconds} seconds. "
            "The error was redacted before reporting; no state was modified. "
            "Recovery: inspect the trace, run a defensive audit, and submit any patch through "
            "the consensus review queue rather than applying it directly."
        )
        profile = build_execution_profile("Handle an uncaught workflow error and propose recovery.")
        report.quality = assess_response_quality(profile, answer).as_dict()

        payload = report.to_dict()
        if self._audit_hook is not None and classification in {"dependency", "logic", "safety", "unknown"}:
            try:
                report.audit = await self._maybe(self._audit_hook(payload)) or {}
            except Exception as hook_exc:
                report.audit = {"status": "error", "reason": redact(str(hook_exc))}
        if self._heal_hook is not None and classification in {"dependency", "logic"}:
            try:
                report.heal = await self._maybe(self._heal_hook(report.to_dict())) or {}
            except Exception as hook_exc:
                report.heal = {"status": "error", "reason": redact(str(hook_exc))}
        elif classification in {"dependency", "logic"}:
            report.heal = {
                "status": "proposal_needed",
                "review_required": True,
                "hint": "python scripts/heal_loop.py --dry-run --deep-audit",
            }

        digest = repr((report.error_type, report.message, classification, sorted(context.items())))
        report.recovery_id = hashlib.sha256(digest.encode()).hexdigest()[:16]
        return report
