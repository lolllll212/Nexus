"""One retry ladder: the app owns 429 backoff, the SDK does not retry."""

from __future__ import annotations

from types import SimpleNamespace

import openai
import pytest

from nexus.domain.exceptions import LLMRateLimitError
from nexus.infrastructure.adapters.embedding.openai_embedder import OpenAIEmbedder
from nexus.infrastructure.adapters.llm import nvidia_nim_provider as nim
from nexus.infrastructure.adapters.llm.openai_provider import OpenAIProvider


class _RateLimited(Exception):
    status_code = 429

    def __init__(self, retry_after: str | None = None) -> None:
        super().__init__("429 Too Many Requests")
        headers = {"retry-after": retry_after} if retry_after else {}
        self.response = SimpleNamespace(headers=headers)


def _provider_with(completions) -> nim.NvidiaNimProvider:
    provider = nim.NvidiaNimProvider(api_key="test-key")
    provider._client_instance = SimpleNamespace(
        chat=SimpleNamespace(completions=completions)
    )
    return provider


def test_the_nim_retry_default_is_four(monkeypatch):
    monkeypatch.delenv("NEXUS_NIM_MAX_RETRIES", raising=False)
    assert nim._nim_max_retries() == 4

    monkeypatch.setenv("NEXUS_NIM_MAX_RETRIES", "2")
    assert nim._nim_max_retries() == 2

    # A zero/negative knob must not remove retrying entirely.
    monkeypatch.setenv("NEXUS_NIM_MAX_RETRIES", "0")
    assert nim._nim_max_retries() == 1


async def test_nim_honors_retry_after_and_then_raises(monkeypatch):
    monkeypatch.setenv("NEXUS_NIM_MAX_RETRIES", "3")
    delays: list[float] = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    class Completions:
        async def create(self, **kwargs):
            raise _RateLimited("2")

    provider = _provider_with(Completions())
    monkeypatch.setattr(nim.asyncio, "sleep", fake_sleep)

    with pytest.raises(LLMRateLimitError) as excinfo:
        await provider._create_with_retry(model="m", messages=[])

    assert excinfo.value.retry_after == 2.0
    assert delays == [2.0, 2.0]


async def test_nim_uses_exponential_backoff_without_a_hint(monkeypatch):
    monkeypatch.setenv("NEXUS_NIM_MAX_RETRIES", "4")
    delays: list[float] = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    class Completions:
        async def create(self, **kwargs):
            raise _RateLimited(None)

    provider = _provider_with(Completions())
    monkeypatch.setattr(nim.asyncio, "sleep", fake_sleep)

    with pytest.raises(LLMRateLimitError):
        await provider._create_with_retry(model="m", messages=[])

    assert delays == [1.0, 2.0, 4.0]


async def test_nim_does_not_retry_a_non_rate_limit_error(monkeypatch):
    class Boom(Exception):
        pass

    class Completions:
        async def create(self, **kwargs):
            raise Boom("model not found")

    provider = _provider_with(Completions())

    with pytest.raises(Boom):
        await provider._create_with_retry(model="m", messages=[])


def test_nim_reuses_one_client_without_sdk_retries(monkeypatch):
    created: list[dict] = []

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    provider = nim.NvidiaNimProvider(api_key="k", base_url="https://example.test/v1")

    assert provider._client() is provider._client()
    assert len(created) == 1
    assert created[0]["max_retries"] == 0


def test_openai_provider_reuses_one_client_without_sdk_retries(monkeypatch):
    created: list[dict] = []

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    provider = OpenAIProvider(api_key="k", model="m", base_url="http://localhost:1234/v1")

    assert provider._client() is provider._client()
    assert len(created) == 1
    assert created[0]["max_retries"] == 0
    assert created[0]["timeout"] == 120.0


def test_embedder_reuses_one_client_with_a_bounded_timeout(monkeypatch):
    created: list[dict] = []

    class FakeAsyncOpenAI:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(openai, "AsyncOpenAI", FakeAsyncOpenAI)
    embedder = OpenAIEmbedder(
        api_key="k",
        model="m",
        dimension=384,
        base_url="http://localhost:1234/v1",
    )

    assert embedder._client() is embedder._client()
    assert len(created) == 1
    assert created[0]["max_retries"] == 0
    assert created[0]["timeout"] == 10.0
