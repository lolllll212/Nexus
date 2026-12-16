"""Workspace dashboard state + live overview API tests."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.infrastructure.adapters.persistence.dashboard_state_store import (
    CONVERSATIONS_MAX_SECTION_BYTES,
    DEFAULT_MAX_SECTION_BYTES,
    MAX_TOTAL_BYTES,
    DashboardStateStore,
    DashboardStateValidationError,
)
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, TEST_API_KEY_2, FakeContainer

AUTH_1 = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
AUTH_2 = {"Authorization": f"Bearer {TEST_API_KEY_2}"}


def _make_client(store: DashboardStateStore | None = None):
    app = create_app()
    fake = FakeContainer()
    if store is not None:
        fake.dashboard_state_store = store
    app.state.container = fake
    client = TestClient(app, raise_server_exceptions=False)
    client.app.state.container = fake
    return client, fake


@pytest.fixture
def client_and_fake():
    return _make_client(DashboardStateStore(path=None))


def test_dashboard_routes_require_authentication(client_and_fake):
    client, _fake = client_and_fake

    assert client.get("/api/dashboard/state").status_code == 401
    assert client.put("/api/dashboard/state", json={"sections": {}}).status_code == 401
    assert client.delete("/api/dashboard/state").status_code == 401
    assert client.delete("/api/dashboard/state/sections/view").status_code == 401
    assert client.get("/api/dashboard/overview").status_code == 401


def test_empty_state_and_partial_merge(client_and_fake):
    client, _fake = client_and_fake

    initial = client.get("/api/dashboard/state", headers=AUTH_1)
    assert initial.status_code == 200
    assert initial.json()["sections"] == {}
    assert initial.json()["updated_at"] is None
    assert initial.json()["tenant_id"] == "t1"
    assert initial.json()["user_id"] == "u1"

    updated = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={"sections": {"view": "chat", "theme": "dark", "model": "auto"}},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["sections"] == {"view": "chat", "theme": "dark", "model": "auto"}
    assert body["updated_at"]

    # Partial update replaces only the supplied section.
    merged = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={"sections": {"tasks": [{"id": "t1", "title": "Ship"}], "view": "tasks"}},
    )
    assert merged.status_code == 200
    sections = merged.json()["sections"]
    assert sections["view"] == "tasks"
    assert sections["theme"] == "dark"
    assert sections["tasks"] == [{"id": "t1", "title": "Ship"}]

    # null removes a section.
    removed = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={"sections": {"model": None}},
    )
    assert removed.status_code == 200
    assert "model" not in removed.json()["sections"]
    assert removed.json()["sections"]["theme"] == "dark"

    fetched = client.get("/api/dashboard/state", headers=AUTH_1)
    assert fetched.status_code == 200
    assert fetched.json()["sections"]["view"] == "tasks"
    assert "model" not in fetched.json()["sections"]


def test_state_is_scoped_per_identity_and_tenant(client_and_fake):
    client, _fake = client_and_fake

    client.put("/api/dashboard/state", headers=AUTH_1, json={"sections": {"view": "tools"}})
    client.put("/api/dashboard/state", headers=AUTH_2, json={"sections": {"view": "skills"}})

    one = client.get("/api/dashboard/state", headers=AUTH_1).json()
    two = client.get("/api/dashboard/state", headers=AUTH_2).json()
    assert one["sections"] == {"view": "tools"}
    assert one["tenant_id"] == "t1"
    assert one["user_id"] == "u1"
    assert two["sections"] == {"view": "skills"}
    assert two["tenant_id"] == "t2"
    assert two["user_id"] == "u2"

    # Deleting one operator's state never touches the other's.
    cleared = client.delete("/api/dashboard/state", headers=AUTH_1)
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] is True
    assert client.get("/api/dashboard/state", headers=AUTH_1).json()["sections"] == {}
    assert client.get("/api/dashboard/state", headers=AUTH_2).json()["sections"] == {"view": "skills"}


def test_validation_rejects_unknown_and_oversized_sections(client_and_fake):
    client, _fake = client_and_fake

    unknown = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={"sections": {"not_a_section": {"x": 1}}},
    )
    assert unknown.status_code == 400
    assert "unknown dashboard section" in unknown.json()["detail"]

    oversized = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={"sections": {"findings": "x" * (DEFAULT_MAX_SECTION_BYTES + 64)}},
    )
    assert oversized.status_code == 413

    conversations_oversized = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={
            "sections": {
                "conversations": "x" * (CONVERSATIONS_MAX_SECTION_BYTES + 64),
            }
        },
    )
    assert conversations_oversized.status_code == 413

    bad_shape = client.put("/api/dashboard/state", headers=AUTH_1, json={"sections": []})
    assert bad_shape.status_code == 422

    # Failed writes never leave partial state behind.
    remaining = client.get("/api/dashboard/state", headers=AUTH_1).json()["sections"]
    assert "findings" not in remaining
    assert "conversations" not in remaining


def test_delete_section_and_clear(client_and_fake):
    client, _fake = client_and_fake

    missing = client.delete("/api/dashboard/state/sections/view", headers=AUTH_1)
    assert missing.status_code == 200
    assert missing.json()["deleted"] is False

    client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={"sections": {"view": "tasks", "agents": [{"id": "main"}]}},
    )

    unknown = client.delete("/api/dashboard/state/sections/nope", headers=AUTH_1)
    assert unknown.status_code == 400

    deleted = client.delete("/api/dashboard/state/sections/view", headers=AUTH_1)
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert deleted.json()["section"] == "view"

    after = client.get("/api/dashboard/state", headers=AUTH_1).json()["sections"]
    assert "view" not in after
    assert after["agents"] == [{"id": "main"}]

    clear = client.delete("/api/dashboard/state", headers=AUTH_1)
    assert clear.status_code == 200
    assert clear.json()["cleared"] is True
    assert client.get("/api/dashboard/state", headers=AUTH_1).json()["sections"] == {}
    second_clear = client.delete("/api/dashboard/state", headers=AUTH_1)
    assert second_clear.json()["cleared"] is False


def test_state_persists_across_store_reload(tmp_path):
    path = tmp_path / "dashboard.json"
    client, _fake = _make_client(DashboardStateStore(path=path))

    put = client.put(
        "/api/dashboard/state",
        headers=AUTH_1,
        json={
            "sections": {
                "view": "dashboard",
                "theme": "dark",
                "conversations": [{"id": "c1", "title": "Persisted"}],
            }
        },
    )
    assert put.status_code == 200
    assert path.exists()

    # Fresh process/app using the same file sees the operator's state.
    client2, _fake2 = _make_client(DashboardStateStore(path=path))
    reloaded = client2.get("/api/dashboard/state", headers=AUTH_1)
    assert reloaded.status_code == 200
    sections = reloaded.json()["sections"]
    assert sections["view"] == "dashboard"
    assert sections["theme"] == "dark"
    assert sections["conversations"] == [{"id": "c1", "title": "Persisted"}]

    # Another operator starts empty on the same shared store.
    other = client2.get("/api/dashboard/state", headers=AUTH_2)
    assert other.json()["sections"] == {}


def test_store_tolerates_corrupt_file_and_rejects_non_json(tmp_path):
    path = tmp_path / "dashboard.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = DashboardStateStore(path=path)
    assert store.get_state("u1", "t1")["sections"] == {}

    with pytest.raises(DashboardStateValidationError):
        store.update_sections("u1", "t1", {"view": object()})

    # Corrupt file is replaced by the next valid write.
    store.update_sections("u1", "t1", {"view": "tools"})
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["version"] == 1
    assert written["owners"]
    assert DashboardStateStore(path=path).get_state("u1", "t1")["sections"] == {"view": "tools"}


def test_store_enforces_total_and_section_caps(tmp_path):
    store = DashboardStateStore(path=tmp_path / "dashboard.json")

    with pytest.raises(DashboardStateValidationError):
        store.update_sections("u1", "t1", {"tasks": "x" * (DEFAULT_MAX_SECTION_BYTES + 1)})

    # Nine ~512KB sections exceed the 4MB total cap; the failed update must
    # not mutate previously stored state.
    store.update_sections("u1", "t1", {"view": "dashboard"})
    chunk = "x" * (DEFAULT_MAX_SECTION_BYTES - 16)
    updates = {
        str(section): chunk
        for section in (
            "tasks",
            "findings",
            "assets",
            "tools",
            "skills",
            "notifications",
            "approvals",
            "quarantine",
            "assetPolicies",
        )
    }
    with pytest.raises(DashboardStateValidationError):
        store.update_sections("u1", "t1", updates)
    assert store.get_state("u1", "t1")["sections"] == {"view": "dashboard"}

    # Sanity: the total cap is a positive multiple of the per-section cap.
    assert MAX_TOTAL_BYTES >= DEFAULT_MAX_SECTION_BYTES


def test_overview_aggregates_live_container_data(client_and_fake):
    client, _fake = client_and_fake

    response = client.get("/api/dashboard/overview", headers=AUTH_1)
    assert response.status_code == 200
    data = response.json()

    assert data["identity"] == {
        "user_id": "u1",
        "tenant_id": "t1",
        "role": "admin",
        "display_name": "",
    }
    assert data["health"]["status"] == "healthy"
    assert data["health"]["tools_loaded"] == data["tools"]["count"]
    assert isinstance(data["mcp"]["tools"], int)
    assert isinstance(data["mcp"]["resources"], int)
    assert data["mcp"]["resources"] >= 1
    assert isinstance(data["skills"]["count"], int)
    assert data["models"]["count"] >= 1
    assert data["models"]["provider_status"] in {"live", "simulation"}
    assert "active_model" in data["models"]
    assert data["projects"]["count"] >= 0
    assert data["conversations"]["count"] == 0
    assert "costs" in data
    assert data["costs"]["tenant_id"] == "t1"
    assert "total_tokens" in data["costs"]
    assert data["limits"]["default_section_bytes"] == DEFAULT_MAX_SECTION_BYTES
    assert data["limits"]["total_bytes"] == MAX_TOTAL_BYTES
    assert data["generated_at"]

    # Scoped to the caller's identity and tenant.
    other = client.get("/api/dashboard/overview", headers=AUTH_2).json()
    assert other["identity"]["user_id"] == "u2"
    assert other["identity"]["tenant_id"] == "t2"
    assert other["identity"]["role"] == "user"
    assert other["costs"]["tenant_id"] == "t2"
