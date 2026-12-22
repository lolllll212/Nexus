"""Tests for Round 3 backend upgrades: model health, /api/artex/pulse, memory CRUD/stats, history export."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.infrastructure.adapters.llm.llm_pool import get_global_nim_breaker_registry
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, TEST_API_KEY_2, FakeContainer

AUTH_1 = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
AUTH_2 = {"Authorization": f"Bearer {TEST_API_KEY_2}"}


def _client():
    app = create_app()
    fake = FakeContainer()
    app.state.container = fake
    return app, fake


def test_models_catalog_includes_live_breaker_health():
    breakers = get_global_nim_breaker_registry()
    breakers.reset(None)
    app, fake = _client()
    target_model = fake.nim_provider.model
    breakers.record_failure(target_model, "429 quota", status_code=429)
    breakers.record_failure(target_model, "429 quota", status_code=429)
    breakers.record_failure(target_model, "429 quota", status_code=429)

    try:
        with TestClient(app) as client:
            client.app.state.container = fake
            res = client.get("/api/models", headers=AUTH_1)
            assert res.status_code == 200
            body = res.json()
            assert body["health_summary"]["open_count"] >= 1
            hit = next(m for m in body["models"] if m["id"] == target_model)
            assert hit["health"]["status"] == "open"
            assert hit["health"]["is_open"] is True
            assert hit["health"]["remaining_cooldown_s"] > 0
            assert hit["health"]["consecutive_failures"] == 3

            auto = next(m for m in body["models"] if m["id"] == "auto")
            assert auto["health"]["status"] in {"degraded", "open"}
    finally:
        breakers.reset(None)


def test_artex_pulse_aggregates_runtime_metrics():
    app, fake = _client()
    fake.history_store.append_messages(
        "pulse-s1",
        "u1",
        "t1",
        messages=[
            {"id": "p1", "role": "user", "content": "check status"},
            {"id": "p2", "role": "assistant", "content": "all green"},
        ],
    )

    with TestClient(app) as client:
        client.app.state.container = fake
        res = client.get("/api/artex/pulse", headers=AUTH_1)
        assert res.status_code == 200
        body = res.json()
        assert body["uptime_s"] >= 0
        assert body["python_version"]
        assert "open_count" in body["breakers"]
        assert "backend" in body["stt"]
        assert body["history"]["session_count"] == 1
        assert body["history"]["message_count"] == 2
        assert "total_tokens" in body["costs"]
        assert "success_rate" in body["tools"]


def test_memory_crud_and_stats_tenant_scoped():
    app, fake = _client()
    with TestClient(app) as client:
        client.app.state.container = fake
        bad = client.post("/v1/memory", json={"content": "x", "memory_type": "invalid"}, headers=AUTH_1)
        assert bad.status_code == 422

        created = client.post(
            "/v1/memory",
            json={"content": "NEXUS runs hexagonal architecture.", "memory_type": "semantic"},
            headers=AUTH_1,
        )
        assert created.status_code == 201
        mem = created.json()
        assert mem["memory_type"] == "semantic"

        stats_1 = client.get("/v1/memory/stats", headers=AUTH_1)
        assert stats_1.status_code == 200
        assert stats_1.json()["total_items"] == 1
        assert stats_1.json()["by_type"]["semantic"] == 1

        stats_2 = client.get("/v1/memory/stats", headers=AUTH_2)
        assert stats_2.status_code == 200
        assert stats_2.json()["total_items"] == 0

        # Deleting nonexistent memory returns 404; valid delete succeeds.
        assert client.delete("/v1/memory/missing-id", headers=AUTH_1).status_code == 404
        deleted = client.delete(f"/v1/memory/{mem['id']}", headers=AUTH_1)
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True
        assert client.get("/v1/memory/stats", headers=AUTH_1).json()["total_items"] == 0


def test_history_export_bundle_and_single_session_formats():
    app, fake = _client()
    fake.history_store.append_messages(
        "exp-1",
        "u1",
        "t1",
        title="Release Audit",
        messages=[
            {"id": "e1", "role": "user", "content": "Audit PR #4"},
            {"id": "e2", "role": "assistant", "content": "All checks green."},
        ],
    )

    with TestClient(app) as client:
        client.app.state.container = fake
        bundle = client.get("/api/history/export", headers=AUTH_1)
        assert bundle.status_code == 200
        b = bundle.json()
        assert b["format"] == "nexus-history-bundle"
        assert b["session_count"] == 1
        assert b["message_count"] == 2
        assert b["sessions"][0]["id"] == "exp-1"

        # Another tenant sees zero exported sessions and gets 404 on exp-1.
        other_bundle = client.get("/api/history/export", headers=AUTH_2).json()
        assert other_bundle["session_count"] == 0
        assert client.get("/api/history/sessions/exp-1/export", headers=AUTH_2).status_code == 404

        md = client.get("/api/history/sessions/exp-1/export?format=md", headers=AUTH_1)
        assert md.status_code == 200
        assert "attachment;" in md.headers["content-disposition"]
        assert "release-audit.md" in md.headers["content-disposition"]
        assert "# Release Audit" in md.text
        assert "All checks green." in md.text

        js = client.get("/api/history/sessions/exp-1/export?format=json", headers=AUTH_1)
        assert js.status_code == 200
        assert "release-audit.json" in js.headers["content-disposition"]
        parsed = json.loads(js.text)
        assert parsed["id"] == "exp-1"
        assert len(parsed["messages"]) == 2
