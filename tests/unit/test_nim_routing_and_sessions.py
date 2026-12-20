"""Tests for Plan A: NVIDIA NIM live catalog, smart routing, failover, and concurrent isolation."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from nexus.domain.exceptions import LLMRateLimitError
from nexus.infrastructure.adapters.llm import nvidia_nim_provider as nim_mod
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    NIM_FALLBACK_CHAINS,
    RETIRED_NIM_MODELS,
    NvidiaNimProvider,
    _is_chat_capable_nim_id,
    fallback_nim_models_for,
    fetch_live_nim_models,
    get_cached_nim_model_ids,
    infer_nim_model_entry,
    select_nim_model_for_profile,
)
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def test_live_catalog_filter_and_inference_exclude_retired_and_non_chat_ids() -> None:
    for retired in RETIRED_NIM_MODELS:
        assert _is_chat_capable_nim_id(retired) is False
    assert _is_chat_capable_nim_id("nvidia/nv-embedqa-e5-v5") is False
    assert _is_chat_capable_nim_id("nvidia/rerank-qa-mistral-4b") is False
    assert _is_chat_capable_nim_id("deepseek-ai/deepseek-v4.1-flash") is True
    assert _is_chat_capable_nim_id("mistralai/mistral-large-3") is True

    entry = infer_nim_model_entry("deepseek-ai/deepseek-v4.1-flash")
    assert entry["free"] is True
    assert entry["source"] == "nvidia-nim-live"
    assert "reasoning" in entry["capabilities"]
    assert entry["speed"] == "fastest"
    assert "DeepSeek" in entry["provider"]


def test_task_aware_nim_routing_covers_vision_coding_research_and_efforts() -> None:
    vision = select_nim_model_for_profile(SimpleNamespace(has_images=True, effective_effort="fast"))
    assert vision == "nvidia/nemotron-3.5-super-vl-120b-a12b"

    research = select_nim_model_for_profile(
        SimpleNamespace(
            has_images=False, deep_research=True, effective_effort="deep", workstream="current_research"
        )
    )
    assert research == "moonshotai/kimi-k3.1-pro"

    coding_fast = select_nim_model_for_profile(
        SimpleNamespace(
            has_images=False,
            deep_research=False,
            effective_effort="balanced",
            workstream="code_change",
            coding=SimpleNamespace(is_coding=True),
        )
    )
    assert coding_fast == "poolside/laguna-xs-2.1"

    coding_deep = select_nim_model_for_profile(
        SimpleNamespace(
            has_images=False,
            deep_research=False,
            effective_effort="max",
            workstream="code_change",
            coding=SimpleNamespace(is_coding=True),
        )
    )
    assert coding_deep == "nvidia/nemotron-3-ultra-550b-a55b"

    fast = select_nim_model_for_profile(
        SimpleNamespace(has_images=False, deep_research=False, effective_effort="fast", workstream="chat")
    )
    assert fast == NIM_FALLBACK_CHAINS["fast"][0]


async def test_fetch_live_nim_models_merges_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    monkeypatch.setitem(nim_mod._LIVE_CATALOG_CACHE, "ts", 0.0)
    monkeypatch.setitem(nim_mod._LIVE_CATALOG_CACHE, "base_url", "")
    monkeypatch.setitem(nim_mod._LIVE_CATALOG_CACHE, "models", [])

    class _Resp:
        status_code = 200

        def json(self):
            return {
                "data": [
                    {"id": "deepseek-ai/deepseek-v4.1-flash"},
                    {"id": "nvidia/nv-embedqa-e5-v5"},
                    {"id": "meta/llama-3.3-70b-instruct"},
                ]
            }

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            return _Resp()

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    models, source = await fetch_live_nim_models(force_refresh=True)
    ids = {m["id"] for m in models}
    assert source == "live+curated"
    assert "deepseek-ai/deepseek-v4.1-flash" in ids
    assert "nvidia/nv-embedqa-e5-v5" not in ids
    assert "meta/llama-3.3-70b-instruct" not in ids
    assert "deepseek-ai/deepseek-v4.1-flash" in get_cached_nim_model_ids()

    # Clean module cache so later offline tests see curated-only catalog.
    monkeypatch.setitem(nim_mod._LIVE_CATALOG_CACHE, "ts", 0.0)
    monkeypatch.setitem(nim_mod._LIVE_CATALOG_CACHE, "base_url", "")
    monkeypatch.setitem(nim_mod._LIVE_CATALOG_CACHE, "models", [])


async def test_complete_and_stream_fail_over_across_free_tier_chain() -> None:
    provider = NvidiaNimProvider(api_key="nvapi-test-key", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    called_models: list[str] = []

    async def _fake_create(**kwargs):
        called_models.append(kwargs["model"])
        if len(called_models) == 1:
            raise LLMRateLimitError("429 throttled")
        if kwargs.get("stream"):

            async def _gen():
                yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="hello"))])

            return _gen()
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content="recovered ok", reasoning_content=None))
            ],
            usage=None,
        )

    provider._create_with_retry = _fake_create  # type: ignore[method-assign]
    reply = await provider.complete([{"role": "user", "content": "hi"}])
    assert reply == "recovered ok"
    assert len(called_models) == 2
    assert called_models[1] in fallback_nim_models_for(called_models[0])

    called_models.clear()
    chunks = [chunk async for chunk in provider.stream([{"role": "user", "content": "hi"}])]
    assert "".join(chunks) == "hello"
    assert len(called_models) == 2


async def test_nim_api_does_not_mutate_shared_model_and_chat_handles_concurrent_sessions() -> None:
    app = create_app()
    fake = FakeContainer()
    fake.nim_provider.set_api_key("")
    original_model = fake.nim_provider.model
    app.state.container = fake
    client = TestClient(app, raise_server_exceptions=False)

    r_models = client.get("/api/nim/models?live=false", headers=AUTH)
    assert r_models.status_code == 200
    assert "routing_tiers" in r_models.json()

    r_nim = client.post(
        "/api/nim/chat",
        headers=AUTH,
        json={"prompt": "hi", "model": "qwen/qwen4-35b-a3b"},
    )
    assert r_nim.status_code == 200
    assert r_nim.json()["model"] == "qwen/qwen4-35b-a3b"
    assert fake.nim_provider.model == original_model

    async def _send_one(sid: str, msg: str):
        return await asyncio.to_thread(
            client.post,
            "/v1/chat",
            headers=AUTH,
            json={"message": msg, "session_id": sid, "model": "auto"},
        )

    responses = await asyncio.gather(
        _send_one("sess-alpha", "alpha prompt"),
        _send_one("sess-beta", "beta prompt"),
        _send_one("sess-gamma", "gamma prompt"),
    )
    assert [r.status_code for r in responses] == [200, 200, 200]
    assert {r.json()["session_id"] for r in responses} == {"sess-alpha", "sess-beta", "sess-gamma"}
