"""
Rate-limit (HTTP 429) handling for LLM providers and the ReAct loop.

Verifies that:
- 429s are retried with bounded backoff and the provider's Retry-After hint
- exhaustion surfaces a typed ``LLMRateLimitError`` (never a fake completion)
- non-429 failures are re-raised unchanged after a single attempt
- the ReAct loop emits a ``rate_limit`` event and returns an honest message
- NIM ``extract_structured`` does not disguise throttling as a parse fallback
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.cortex.process_message import ProcessMessageUseCase
from nexus.domain.entities.conversation import Conversation, MessageRole
from nexus.domain.exceptions import LLMRateLimitError, LLMUnavailableError
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    NvidiaNimProvider,
    _is_rate_limit_error,
    _retry_after_seconds,
)
from nexus.infrastructure.adapters.llm.openai_provider import OpenAIProvider
from tests.fakes.container import FakeContainer

# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #


class _Throttled429(Exception):
    """Mimics an openai.RateLimitError without the SDK dependency."""

    status_code = 429

    def __init__(self, retry_after: str | None = "0") -> None:
        super().__init__("429 Too Many Requests")
        headers = {} if retry_after is None else {"retry-after": retry_after}
        self.response = SimpleNamespace(headers=headers)


class _FakeCompletions:
    def __init__(self, failures: int, retry_after: str | None = "0") -> None:
        self.failures = failures
        self.retry_after = retry_after
        self.attempts = 0

    async def create(self, **kwargs):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise _Throttled429(self.retry_after)
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content="recovered",
                        tool_calls=None,
                        reasoning_content=None,
                    )
                )
            ]
        )


class _FakeClient:
    def __init__(self, completions: _FakeCompletions) -> None:
        self.chat = SimpleNamespace(completions=completions)


def _nim_with(completions: _FakeCompletions) -> NvidiaNimProvider:
    # Disable fallback to simulation so tests can verify rate-limit error is raised
    import os

    os.environ["NEXUS_NIM_FALLBACK_ON_RATE_LIMIT"] = "false"
    provider = NvidiaNimProvider(api_key="nvapi-test", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    fake_client = _FakeClient(completions)
    provider._client = lambda: fake_client  # type: ignore[method-assign]
    return provider


def _openai_with(completions: _FakeCompletions) -> OpenAIProvider:
    provider = OpenAIProvider(api_key="test", model="gpt-4o")
    fake_client = _FakeClient(completions)
    provider._client = lambda: fake_client  # type: ignore[method-assign]
    return provider


class _RateLimitedLLM:
    """LLM adapter that always reports throttling."""

    supports_native_tool_calls = False

    def __init__(self, retry_after: float | None = 7.0) -> None:
        self.retry_after = retry_after

    async def complete(self, *args, **kwargs):
        raise LLMRateLimitError("provider throttled", retry_after=self.retry_after)

    async def extract_structured(self, *args, **kwargs):
        raise LLMRateLimitError("provider throttled", retry_after=self.retry_after)


# --------------------------------------------------------------------------- #
# Detection helpers
# --------------------------------------------------------------------------- #


def test_is_rate_limit_error_detects_class_status_and_message():
    assert _is_rate_limit_error(_Throttled429()) is True

    class _Status:
        status_code = 429

        def __str__(self) -> str:
            return "nope"

    assert _is_rate_limit_error(_Status()) is True
    assert _is_rate_limit_error(RuntimeError("Rate limit reached for requests")) is True
    assert _is_rate_limit_error(RuntimeError("too many requests")) is True
    assert _is_rate_limit_error(ValueError("bad schema")) is False


def test_retry_after_seconds_parses_header():
    assert _retry_after_seconds(_Throttled429("7")) == 7.0
    assert _retry_after_seconds(_Throttled429(None)) is None

    class _Garbage:
        response = SimpleNamespace(headers={"retry-after": "soon"})

    assert _retry_after_seconds(_Garbage()) is None


def test_rate_limit_error_is_llm_unavailable_subclass():
    """Existing outage handlers must keep working via the base class."""
    assert issubclass(LLMRateLimitError, LLMUnavailableError)


# --------------------------------------------------------------------------- #
# Provider retry/backoff
# --------------------------------------------------------------------------- #


async def test_nim_retries_429_then_succeeds():
    completions = _FakeCompletions(failures=1, retry_after="0")
    provider = _nim_with(completions)

    answer = await provider.complete([{"role": "user", "content": "hi"}])

    assert answer == "recovered"
    assert completions.attempts == 2


async def test_nim_exhausted_429_raises_typed_error_with_retry_after():
    completions = _FakeCompletions(failures=99, retry_after="0")
    provider = _nim_with(completions)

    with pytest.raises(LLMRateLimitError) as exc_info:
        await provider.complete([{"role": "user", "content": "hi"}])

    assert exc_info.value.retry_after == 0.0
    # Bounded, not infinite: four attempts in total (NEXUS_NIM_MAX_RETRIES=4).
    # The SDK's own retries are off, so this ladder is the only one.
    assert completions.attempts == 4
    # Never falls back to a simulated completion on throttling when fallback disabled.
    assert "simulated" not in str(exc_info.value).lower()


async def test_nim_non_429_is_not_retried(monkeypatch):
    class _Boom(_FakeCompletions):
        async def create(self, **kwargs):
            self.attempts += 1
            raise ValueError("request too large")

    completions = _Boom(failures=0)
    provider = _nim_with(completions)

    with pytest.raises(LLMUnavailableError) as exc_info:
        await provider.complete([{"role": "user", "content": "hi"}])

    assert not isinstance(exc_info.value, LLMRateLimitError)
    assert completions.attempts == 1


async def test_nim_extract_structured_reraises_throttling():
    completions = _FakeCompletions(failures=99, retry_after="0")
    provider = _nim_with(completions)

    with pytest.raises(LLMRateLimitError):
        await provider.extract_structured("some text", schema=None)  # type: ignore[arg-type]

    assert completions.attempts == 4


async def test_nim_throttling_does_not_simulate_by_default(monkeypatch):
    """Throttling must not become an answer.

    The simulated fallback is a generic plan. Returning it after a throttled
    live call stored that plan in the session transcript as if it were the
    model's answer, and the session forgot the task without saying so.
    The knob still exists for operators who want the old behaviour.
    """
    monkeypatch.delenv("NEXUS_NIM_FALLBACK_ON_RATE_LIMIT", raising=False)
    completions = _FakeCompletions(failures=99, retry_after="0")
    provider = NvidiaNimProvider(api_key="nvapi-test", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    provider._client = lambda: _FakeClient(completions)  # type: ignore[method-assign]

    with pytest.raises(LLMRateLimitError):
        await provider.complete([{"role": "user", "content": "hi"}])

    assert completions.attempts == 4


async def test_nim_throttling_can_be_configured_to_simulate(monkeypatch):
    """The knob still works - the default changed, the capability did not."""
    monkeypatch.setenv("NEXUS_NIM_FALLBACK_ON_RATE_LIMIT", "true")
    completions = _FakeCompletions(failures=99, retry_after="0")
    provider = NvidiaNimProvider(api_key="nvapi-test", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    provider._client = lambda: _FakeClient(completions)  # type: ignore[method-assign]

    answer = await provider.complete([{"role": "user", "content": "hi"}])

    assert answer
    assert completions.attempts == 4


async def test_openai_retries_429_then_succeeds():
    completions = _FakeCompletions(failures=1, retry_after="0")
    provider = _openai_with(completions)

    answer = await provider.complete([{"role": "user", "content": "hi"}])

    assert answer == "recovered"
    assert completions.attempts == 2


async def test_openai_exhausted_429_raises_typed_error():
    completions = _FakeCompletions(failures=99, retry_after="0")
    provider = _openai_with(completions)

    with pytest.raises(LLMRateLimitError) as exc_info:
        await provider.complete([{"role": "user", "content": "hi"}])

    assert exc_info.value.retry_after == 0.0
    assert completions.attempts == 3


# --------------------------------------------------------------------------- #
# ReAct integration
# --------------------------------------------------------------------------- #


async def test_react_loop_returns_honest_rate_limit_message():
    fake = FakeContainer()
    uc: ProcessMessageUseCase = fake.process_message

    conv = Conversation(session_id="rate-limit", user_id="u1", tenant_id="default")
    conv.add_message(MessageRole.USER, "Write a function that reverses a string.")

    events: list[dict] = []

    async def sink(event: dict) -> None:
        events.append(event)

    answer = await uc._react_loop(conv, [], [], [], on_event=sink, llm=_RateLimitedLLM(7.0))

    assert "rate-limiting" in answer.lower()
    assert "7 seconds" in answer
    # No fabricated final answer, no raw traceback text.
    assert "Traceback" not in answer
    assert "FINAL ANSWER:" not in answer.upper()

    rate_events = [e for e in events if e.get("type") == "rate_limit"]
    assert len(rate_events) == 1
    assert rate_events[0]["retry_after"] == 7.0


async def test_react_loop_rate_limit_message_without_hint():
    fake = FakeContainer()
    uc = fake.process_message

    assert "rate-limiting" in uc._rate_limit_message(LLMRateLimitError("throttled")).lower()
    # No invented wait when the provider gave no hint.
    assert "try again" not in uc._rate_limit_message(LLMRateLimitError("throttled")).lower()
