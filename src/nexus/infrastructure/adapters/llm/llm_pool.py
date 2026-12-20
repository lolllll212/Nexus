"""
ARTEX-inspired process-wide LLM circuit breaker and round-robin rotation pool.

Tracks per-model transient and deterministic failures across concurrent chat
sessions so unhealthy models are skipped immediately rather than re-hit on
every turn:
- Backoff ladder: 1m -> 5m -> 30m (``(60.0, 300.0, 1800.0)`` seconds).
- Soft trip: opens after ``soft_trip_after`` (default 3) consecutive transient
  failures (HTTP 429, 404, 5xx, timeout, connection errors).
- Hard trip: opens immediately on deterministic auth/billing/EOL errors
  (HTTP 401, 402, 410 or matching error markers).
- Reset on success: clears consecutive failures, trip level, and cooldown.
- Pre-first-event failover: ``LlmRotationPool.stream`` only switches models
  before the first chunk is yielded, never splicing two models mid-reply.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

logger = logging.getLogger("nexus.llm_pool")

T = TypeVar("T")

DEFAULT_BACKOFF_LADDER_S: tuple[float, ...] = (60.0, 300.0, 1800.0)
HARD_TRIP_STATUS_CODES: frozenset[int] = frozenset({401, 402, 410})
_HARD_TRIP_MARKERS: tuple[str, ...] = (
    "invalid api key",
    "unauthorized",
    "payment required",
    "insufficient credits",
    "insufficient quota",
    "end of life",
    "model retired",
    "decommissioned",
)
_STATUS_CODE_RE = re.compile(r"\b(401|402|403|404|410|429|500|502|503|504)\b")


def classify_error_status(exc: Exception | str) -> int | None:
    """Extract an HTTP status code from an exception object or message text."""
    if not isinstance(exc, str):
        status = getattr(exc, "status_code", None)
        if isinstance(status, int):
            return status
        response = getattr(exc, "response", None)
        resp_status = getattr(response, "status_code", None)
        if isinstance(resp_status, int):
            return resp_status
        cls_name = exc.__class__.__name__.lower()
        if "ratelimit" in cls_name:
            return 429
        if "authentication" in cls_name or "unauthorized" in cls_name:
            return 401
        text = str(exc)
    else:
        text = exc
    match = _STATUS_CODE_RE.search(text)
    return int(match.group(1)) if match else None


def is_hard_trip_error(error: str, status_code: int | None = None) -> bool:
    """Return True for deterministic auth/billing/retired-model errors."""
    if status_code in HARD_TRIP_STATUS_CODES:
        return True
    lowered = error.lower()
    return any(marker in lowered for marker in _HARD_TRIP_MARKERS)


@dataclass
class CircuitBreakerState:
    """Health record for a single LLM model ID."""

    model_id: str
    consecutive_failures: int = 0
    trip_count: int = 0
    opened_at: float | None = None
    open_until: float | None = None
    opened_at_wall: float | None = None
    open_until_wall: float | None = None
    last_error: str = ""
    last_status_code: int | None = None
    last_success_at: float | None = None
    last_failure_at: float | None = None
    total_requests: int = 0
    total_successes: int = 0
    total_failures: int = 0
    hard_tripped: bool = False

    def is_open(self, now_mono: float) -> bool:
        return self.open_until is not None and now_mono < self.open_until

    def remaining_seconds(self, now_mono: float) -> float:
        if self.open_until is None:
            return 0.0
        return max(0.0, self.open_until - now_mono)

    def to_dict(self, now_mono: float) -> dict[str, Any]:
        remaining = self.remaining_seconds(now_mono)
        if remaining > 0:
            status = "open"
        elif self.consecutive_failures > 0:
            status = "degraded"
        elif self.total_successes > 0:
            status = "healthy"
        else:
            status = "idle"
        return {
            "model_id": self.model_id,
            "status": status,
            "is_open": remaining > 0,
            "remaining_cooldown_s": round(remaining, 2),
            "consecutive_failures": self.consecutive_failures,
            "trip_count": self.trip_count,
            "hard_tripped": self.hard_tripped,
            "last_error": self.last_error[:240],
            "last_status_code": self.last_status_code,
            "last_success_at": self.last_success_at,
            "last_failure_at": self.last_failure_at,
            "open_until": self.open_until_wall if remaining > 0 else None,
            "total_requests": self.total_requests,
            "total_successes": self.total_successes,
            "total_failures": self.total_failures,
        }


class CircuitBreakerRegistry:
    """Thread-safe registry of per-model circuit breakers."""

    def __init__(
        self,
        *,
        soft_trip_after: int = 3,
        backoff_ladder_s: Sequence[float] = DEFAULT_BACKOFF_LADDER_S,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        if soft_trip_after < 1:
            raise ValueError("soft_trip_after must be >= 1")
        if not backoff_ladder_s:
            raise ValueError("backoff_ladder_s must not be empty")
        self._soft_trip_after = soft_trip_after
        self._backoff_ladder = tuple(float(x) for x in backoff_ladder_s)
        self._clock = clock
        self._wall_clock = wall_clock
        self._lock = threading.Lock()
        self._states: dict[str, CircuitBreakerState] = {}

    def _get_or_create(self, model_id: str) -> CircuitBreakerState:
        state = self._states.get(model_id)
        if state is None:
            state = CircuitBreakerState(model_id=model_id)
            self._states[model_id] = state
        return state

    def is_open(self, model_id: str) -> bool:
        with self._lock:
            state = self._states.get(model_id)
            if state is None:
                return False
            return state.is_open(self._clock())

    def remaining_seconds(self, model_id: str) -> float:
        with self._lock:
            state = self._states.get(model_id)
            if state is None:
                return 0.0
            return state.remaining_seconds(self._clock())

    def record_success(self, model_id: str) -> None:
        with self._lock:
            state = self._get_or_create(model_id)
            now_wall = self._wall_clock()
            state.total_requests += 1
            state.total_successes += 1
            state.last_success_at = now_wall
            state.consecutive_failures = 0
            state.trip_count = 0
            state.opened_at = None
            state.open_until = None
            state.opened_at_wall = None
            state.open_until_wall = None
            state.hard_tripped = False
            state.last_error = ""
            state.last_status_code = None

    def record_failure(
        self,
        model_id: str,
        error: str = "",
        status_code: int | None = None,
    ) -> bool:
        """Record a failure for ``model_id``. Returns True if the breaker tripped."""
        with self._lock:
            state = self._get_or_create(model_id)
            now_mono = self._clock()
            now_wall = self._wall_clock()
            state.total_requests += 1
            state.total_failures += 1
            state.consecutive_failures += 1
            state.last_failure_at = now_wall
            state.last_error = (error or "").strip()[:400]
            state.last_status_code = status_code if status_code is not None else classify_error_status(error)

            hard = is_hard_trip_error(state.last_error, state.last_status_code)
            should_trip = hard or state.consecutive_failures >= self._soft_trip_after
            if not should_trip:
                return False

            ladder_idx = min(state.trip_count, len(self._backoff_ladder) - 1)
            cooldown_s = self._backoff_ladder[ladder_idx]
            state.trip_count += 1
            state.hard_tripped = hard
            state.opened_at = now_mono
            state.open_until = now_mono + cooldown_s
            state.opened_at_wall = now_wall
            state.open_until_wall = now_wall + cooldown_s
            logger.warning(
                "LLM circuit breaker %s tripped for %.0fs (model=%s, status=%s, failures=%d)",
                "HARD" if hard else "SOFT",
                cooldown_s,
                model_id,
                state.last_status_code,
                state.consecutive_failures,
            )
            return True

    def reset(self, model_id: str | None = None) -> bool:
        """Reset a single model's breaker (or all when ``model_id`` is None)."""
        with self._lock:
            if model_id is None:
                had_any = bool(self._states)
                self._states.clear()
                return had_any
            state = self._states.get(model_id)
            if state is None:
                return False
            state.consecutive_failures = 0
            state.trip_count = 0
            state.opened_at = None
            state.open_until = None
            state.opened_at_wall = None
            state.open_until_wall = None
            state.hard_tripped = False
            state.last_error = ""
            state.last_status_code = None
            return True

    def prioritize_candidates(self, candidates: Sequence[str]) -> list[str]:
        """Put closed-breaker candidates first; if all are open, order by soonest recovery."""
        deduped = list(dict.fromkeys(c for c in candidates if c))
        if len(deduped) <= 1:
            return deduped
        with self._lock:
            now_mono = self._clock()
            healthy: list[str] = []
            tripped: list[tuple[float, int, str]] = []
            for idx, model_id in enumerate(deduped):
                state = self._states.get(model_id)
                if state is not None and state.is_open(now_mono):
                    tripped.append((state.open_until or 0.0, idx, model_id))
                else:
                    healthy.append(model_id)
            if healthy:
                return healthy + [m for _, _, m in sorted(tripped)]
            return [m for _, _, m in sorted(tripped)]

    def snapshot(self, known_models: Sequence[str] | None = None) -> dict[str, Any]:
        """Return a serializable health snapshot across known and observed models."""
        with self._lock:
            now_mono = self._clock()
            ordered_ids = list(dict.fromkeys([*(known_models or ()), *self._states.keys()]))
            models = [
                (
                    self._states[mid].to_dict(now_mono)
                    if mid in self._states
                    else CircuitBreakerState(model_id=mid).to_dict(now_mono)
                )
                for mid in ordered_ids
            ]
            open_count = sum(1 for m in models if m["is_open"])
            degraded_count = sum(1 for m in models if m["status"] == "degraded")
            healthy_count = sum(1 for m in models if m["status"] == "healthy")
            return {
                "backoff_ladder_s": list(self._backoff_ladder),
                "soft_trip_after": self._soft_trip_after,
                "total_models": len(models),
                "open_count": open_count,
                "degraded_count": degraded_count,
                "healthy_count": healthy_count,
                "models": models,
                "generated_at": self._wall_clock(),
            }


_GLOBAL_NIM_BREAKERS = CircuitBreakerRegistry()


def get_global_nim_breaker_registry() -> CircuitBreakerRegistry:
    """Return the process-wide circuit-breaker registry for NVIDIA NIM models."""
    return _GLOBAL_NIM_BREAKERS


class LlmRotationPool:
    """
    Round-robin model rotation pool backed by a ``CircuitBreakerRegistry``.

    Skips open breakers when healthy models remain and enforces ARTEX's
    pre-first-event-only failover contract during streaming.
    """

    def __init__(
        self,
        model_ids: Sequence[str],
        registry: CircuitBreakerRegistry | None = None,
    ) -> None:
        cleaned = list(dict.fromkeys(m for m in model_ids if m))
        if not cleaned:
            raise ValueError("LlmRotationPool requires at least one model_id")
        self._models = cleaned
        self._registry = registry or CircuitBreakerRegistry()
        self._cursor = 0
        self._lock = threading.Lock()

    @property
    def registry(self) -> CircuitBreakerRegistry:
        return self._registry

    def ordered_candidates(self) -> list[str]:
        """Return candidates rotated from the current cursor, skipping open breakers."""
        with self._lock:
            n = len(self._models)
            start = self._cursor % n
            self._cursor = (start + 1) % n
            rotated = self._models[start:] + self._models[:start]
        return self._registry.prioritize_candidates(rotated)

    def next_candidate(self) -> str:
        return self.ordered_candidates()[0]

    async def execute(self, call_fn: Callable[[str], Awaitable[T]]) -> T:
        """Execute ``call_fn(model_id)`` against healthy candidates in round-robin order."""
        candidates = self.ordered_candidates()
        last_exc: Exception | None = None
        for model_id in candidates:
            try:
                result = await call_fn(model_id)
            except Exception as exc:
                last_exc = exc
                self._registry.record_failure(
                    model_id,
                    str(exc),
                    status_code=classify_error_status(exc),
                )
                continue
            self._registry.record_success(model_id)
            return result
        assert last_exc is not None
        raise last_exc

    async def stream(
        self,
        stream_fn: Callable[[str], AsyncGenerator[str, None]],
    ) -> AsyncGenerator[str, None]:
        """Yield from the first healthy candidate; only fail over before the first chunk."""
        candidates = self.ordered_candidates()
        last_exc: Exception | None = None
        for model_id in candidates:
            emitted = False
            try:
                async for chunk in stream_fn(model_id):
                    if chunk:
                        emitted = True
                        yield chunk
            except Exception as exc:
                last_exc = exc
                self._registry.record_failure(
                    model_id,
                    str(exc),
                    status_code=classify_error_status(exc),
                )
                if emitted:
                    raise
                continue
            self._registry.record_success(model_id)
            return
        if last_exc is not None:
            raise last_exc
