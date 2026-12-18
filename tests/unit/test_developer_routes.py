"""Developer workbench API tests.

Covers engine status, workspace read/search, path confinement and denylist
rejections, admin-only mutations and runners, and the approval flow through
`/v1/tools/approvals/grant`.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexus.infrastructure.adapters.autonomy.policy import DefaultAutonomyPolicy
from nexus.infrastructure.adapters.execution.extended_tools import set_autonomy_policy
from nexus.infrastructure.adapters.security.in_memory_rate_limiter import InMemoryRateLimiter
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, TEST_API_KEY_2, FakeContainer

ADMIN = {"Authorization": f"Bearer {TEST_API_KEY_1}"}
USER = {"Authorization": f"Bearer {TEST_API_KEY_2}"}


@pytest.fixture
def workbench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.delenv("NEXUS_SANDBOX_BACKEND", raising=False)
    monkeypatch.delenv("NEXUS_TOOL_EXEC_UNLIMITED", raising=False)
    app = create_app()
    fake = FakeContainer()
    policy = DefaultAutonomyPolicy(rate_limiter=InMemoryRateLimiter(), allowlist=[])
    fake.autonomy_policy = policy
    app.state.container = fake
    set_autonomy_policy(policy)
    client = TestClient(app, raise_server_exceptions=False)
    try:
        yield client, fake, tmp_path
    finally:
        set_autonomy_policy(None)
        client.close()


def test_status_reports_engine_and_helper_fields(workbench):
    client, _fake, root = workbench
    response = client.get("/v1/dev/status", headers=USER)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["status"] == "ok"
    assert data["workspace_root"] == str(root.resolve())
    assert data["sandbox"]["active_backend"] == "FakeSandbox"
    assert data["sandbox"]["configured_backend"] == "docker"
    assert isinstance(data["sandbox"]["fast_available"], bool)
    assert data["sandbox"]["binary_path"]
    assert data["unlimited_enabled"] is False
    helper = data["native_helper"]
    assert set(helper) >= {"available", "path", "version", "parallelism", "unlimited"}
    assert isinstance(helper["available"], bool)
    assert isinstance(helper["parallelism"], int)


def test_status_reflects_unlimited_switch(workbench, monkeypatch):
    client, _fake, _root = workbench
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    response = client.get("/v1/dev/status", headers=USER)
    assert response.status_code == 200
    assert response.json()["unlimited_enabled"] is True


def test_read_list_and_search_are_confined(workbench):
    client, _fake, root = workbench
    (root / "hello.py").write_text("print('hi')\n", encoding="utf-8")
    (root / "sub").mkdir()
    (root / "sub" / "note.txt").write_text("needle here\n", encoding="utf-8")
    (root / ".env").write_text("SECRET=1\n", encoding="utf-8")

    listing = client.get("/v1/dev/files", params={"path": "."}, headers=USER)
    assert listing.status_code == 200, listing.text
    names = {entry["name"] for entry in listing.json()["entries"]}
    assert {"hello.py", "sub"} <= names

    read = client.get("/v1/dev/file", params={"path": "hello.py"}, headers=USER)
    assert read.status_code == 200, read.text
    assert read.json()["content"].replace("\r\n", "\n") == "print('hi')\n"

    search = client.get(
        "/v1/dev/search",
        params={"pattern": "needle", "path": "."},
        headers=USER,
    )
    assert search.status_code == 200, search.text
    matches = search.json()["matches"]
    assert any(match["file"].replace("\\", "/").endswith("sub/note.txt") for match in matches)

    traversal = client.get("/v1/dev/file", params={"path": "../outside.txt"}, headers=USER)
    assert traversal.status_code == 400

    denylisted = client.get("/v1/dev/file", params={"path": ".env"}, headers=USER)
    assert denylisted.status_code == 400

    bad_regex = client.get("/v1/dev/search", params={"pattern": "("}, headers=USER)
    assert bad_regex.status_code == 400


def test_auth_and_admin_boundaries(workbench):
    client, _fake, root = workbench
    assert client.get("/v1/dev/status").status_code == 401
    assert client.get("/v1/dev/files").status_code == 401

    save_body = {"path": "notes.txt", "content": "hello\n"}
    assert client.post("/v1/dev/file/save", json=save_body).status_code == 401
    forbidden = client.post("/v1/dev/file/save", json=save_body, headers=USER)
    assert forbidden.status_code == 403
    assert not (root / "notes.txt").exists()

    for path, body in [
        ("/v1/dev/file/delete", {"path": "notes.txt", "confirm": True}),
        ("/v1/dev/directory/create", {"path": "newdir"}),
        ("/v1/dev/file/move", {"source": "a", "destination": "b"}),
        ("/v1/dev/run/python", {"code": "print(1)"}),
        ("/v1/dev/run/shell", {"command": "echo hi"}),
    ]:
        response = client.post(path, json=body, headers=USER)
        assert response.status_code == 403, f"{path}: {response.status_code} {response.text}"


def test_file_mutations_require_approval_then_succeed(workbench):
    client, _fake, root = workbench

    blocked = client.post(
        "/v1/dev/file/save",
        json={"path": "notes.txt", "content": "hello\n"},
        headers=ADMIN,
    )
    assert blocked.status_code == 403, blocked.text
    detail = blocked.json()["detail"]
    assert detail["approval_required"] is True
    assert detail["action"].startswith("tool:write_file:")
    assert not (root / "notes.txt").exists()

    grant = client.post(
        "/v1/tools/approvals/grant",
        json={"tool_ids": ["write_file", "create_directory", "move_path", "delete_file"]},
        headers=ADMIN,
    )
    assert grant.status_code == 200, grant.text

    saved = client.post(
        "/v1/dev/file/save",
        json={"path": "notes.txt", "content": "hello\n"},
        headers=ADMIN,
    )
    assert saved.status_code == 200, saved.text
    assert (root / "notes.txt").read_text(encoding="utf-8") == "hello\n"

    created = client.post(
        "/v1/dev/directory/create",
        json={"path": "docs"},
        headers=ADMIN,
    )
    assert created.status_code == 200, created.text
    assert (root / "docs").is_dir()

    moved = client.post(
        "/v1/dev/file/move",
        json={"source": "notes.txt", "destination": "docs/notes.txt"},
        headers=ADMIN,
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["moved"] is True
    assert (root / "docs" / "notes.txt").is_file()

    unconfirmed = client.post(
        "/v1/dev/file/delete",
        json={"path": "docs/notes.txt", "confirm": False},
        headers=ADMIN,
    )
    assert unconfirmed.status_code == 400

    deleted = client.post(
        "/v1/dev/file/delete",
        json={"path": "docs/notes.txt", "confirm": True},
        headers=ADMIN,
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["deleted"] is True
    assert not (root / "docs" / "notes.txt").exists()


def test_runners_enforce_approval_and_return_results(workbench):
    client, fake, _root = workbench

    python_run = client.post(
        "/v1/dev/run/python",
        json={"code": "print(1)"},
        headers=ADMIN,
    )
    assert python_run.status_code == 200, python_run.text
    assert python_run.json()["output"] == "Fake sandbox executed code successfully"

    command = "echo hi"
    action_hash = hashlib.sha256(command.encode("utf-8")).hexdigest()[:16]
    blocked = client.post("/v1/dev/run/shell", json={"command": command}, headers=ADMIN)
    assert blocked.status_code == 403, blocked.text
    assert blocked.json()["detail"]["action"] == f"tool:run_shell:{action_hash}"
    assert fake.executor.executed == []

    grant = client.post(
        "/v1/tools/approvals/grant",
        json={"tool_ids": ["run_shell"]},
        headers=ADMIN,
    )
    assert grant.status_code == 200, grant.text

    shell_run = client.post("/v1/dev/run/shell", json={"command": command}, headers=ADMIN)
    assert shell_run.status_code == 200, shell_run.text
    assert shell_run.json()["ok"] is True
    assert fake.executor.executed == ["run_shell"]
