"""Tests for Plan A: NIM connection resilience, tool-call failover, real STT pipeline & diagnostics."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from nexus.infrastructure.adapters.llm.llm_pool import get_global_nim_breaker_registry
from nexus.infrastructure.adapters.llm.nvidia_nim_provider import (
    NvidiaNimProvider,
    _format_nim_error,
    _is_transient_connection_error,
)
from nexus.infrastructure.api.main import create_app
from nexus.infrastructure.api.routes import audio as audio_route
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def test_format_nim_error_and_transient_classifier_surface_root_cause() -> None:
    root = ConnectionResetError("peer reset keep-alive socket")
    wrapped = RuntimeError("Connection error.")
    wrapped.__cause__ = root
    formatted = _format_nim_error(wrapped)
    assert "Connection error." in formatted
    assert "ConnectionResetError" in formatted
    assert "peer reset keep-alive socket" in formatted
    assert _is_transient_connection_error(wrapped) is True
    assert _is_transient_connection_error(ValueError("invalid json schema")) is False


async def test_create_with_retry_resets_stale_client_and_recovers_on_connection_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = NvidiaNimProvider(api_key="nvapi-test-key", model="nvidia/nemotron-3.5-lightning-30b-a3b")
    stale_client = MagicMock()
    stale_client.close = AsyncMock()
    stale_client.chat.completions.create = AsyncMock(side_effect=RuntimeError("Connection error."))

    fresh_resp = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="ok-after-reset", tool_calls=[]))],
        usage=None,
    )
    fresh_client = MagicMock()
    fresh_client.chat.completions.create = AsyncMock(return_value=fresh_resp)

    clients = iter([stale_client, fresh_client])
    provider._client_instance = stale_client

    def fake_client():
        if provider._client_instance is None:
            provider._client_instance = next(clients)
        return provider._client_instance

    # First call uses stale_client directly.
    next(clients)
    with patch.object(provider, "_client", side_effect=fake_client):
        resp = await provider._create_with_retry(
            model=provider.model,
            messages=[{"role": "user", "content": "ping"}],
        )
    assert resp.choices[0].message.content == "ok-after-reset"
    stale_client.close.assert_awaited_once()
    assert fresh_client.chat.completions.create.await_count == 1


async def test_complete_with_tools_skips_open_breaker_and_fails_over(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    breakers = get_global_nim_breaker_registry()
    breakers.reset(None)
    monkeypatch.setenv("NEXUS_NIM_AUTO_FALLBACK", "true")

    primary = "nvidia/nemotron-3-ultra-550b-a55b"
    breakers.record_failure(primary, "410 Gone", status_code=410)
    provider = NvidiaNimProvider(api_key="nvapi-test-key", model=primary)
    seen_models: list[str] = []

    async def fake_create(**kwargs):
        seen_models.append(kwargs["model"])
        if len(seen_models) == 1:
            err = RuntimeError("Connection error.")
            err.__cause__ = ConnectionResetError("upstream dropped socket")
            raise err
        tc = SimpleNamespace(
            id="call_1",
            function=SimpleNamespace(name="directory_tree", arguments='{"path": "src"}'),
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))],
            usage=None,
        )

    monkeypatch.setattr(provider, "_create_with_retry", fake_create)
    res = await provider.complete_with_tools(
        [{"role": "user", "content": "show src tree"}],
        tools=[{"type": "function", "function": {"name": "directory_tree"}}],
    )
    assert res["type"] == "tool_call"
    assert res["name"] == "directory_tree"
    assert res["arguments"] == {"path": "src"}
    assert primary not in seen_models
    assert len(seen_models) == 2
    assert provider.model == primary
    breakers.reset(None)


def test_audio_stt_pipeline_real_backends_and_honest_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = FakeContainer()
    app = create_app()
    app.state.container = container
    client = TestClient(app)

    # Unconfigured server-side STT returns honest status + 503 instead of fake transcript
    monkeypatch.setenv("NEXUS_STT_BACKEND", "disabled")
    monkeypatch.delenv("NEXUS_STT_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    status = client.get("/api/audio/status", headers=AUTH)
    assert status.status_code == 200
    assert status.json()["stt"]["backend"] == "web_speech_only"
    assert status.json()["stt"]["ready"] is False

    unconfigured = client.post(
        "/api/audio/stt",
        headers=AUTH,
        files={"audio_file": ("clip.webm", b"fake-audio-bytes", "audio/webm")},
    )
    assert unconfigured.status_code == 503

    # transcript_hint still passes through cleanly
    hint = client.post(
        "/api/audio/stt",
        headers=AUTH,
        data={"transcript_hint": "Show repo layout", "language": "en-IN"},
    )
    assert hint.status_code == 200
    assert hint.json()["text"] == "Show repo layout"
    assert hint.json()["backend"] == "web_speech"

    # Neither file nor hint -> 400
    empty = client.post("/api/audio/stt", headers=AUTH)
    assert empty.status_code == 400

    # OpenAI-compatible backend dispatches multipart upload cleanly
    monkeypatch.setenv("NEXUS_STT_BACKEND", "openai_whisper")
    monkeypatch.setenv("NEXUS_STT_API_KEY", "sk-stt-test")
    monkeypatch.setattr(
        audio_route,
        "_transcribe_openai_compatible",
        AsyncMock(return_value=("hello from whisper", "en", 1.8)),
    )
    ok = client.post(
        "/api/audio/stt",
        headers=AUTH,
        data={"language": "en-IN"},
        files={"audio_file": ("clip.webm", b"audio-bytes", "audio/webm")},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["text"] == "hello from whisper"
    assert body["backend"] == "openai_whisper"
    assert body["duration_seconds"] == pytest.approx(1.8)

    # Diagnostics endpoint aggregates NIM + STT + tool stats
    diag = client.get("/api/artex/diagnostics", headers=AUTH)
    assert diag.status_code == 200
    d = diag.json()
    assert d["stt"]["backend"] == "openai_whisper"
    assert d["nim"]["connection_retries"] == 2
    assert "success_rate" in d["tools"]
