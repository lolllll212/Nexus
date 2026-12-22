"""Tests for Plan C: ARTEX portable export/import bundle, cascade deletes & live NIM latency probe."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from nexus.infrastructure.adapters.persistence.artex_store import ArtexStore
from nexus.infrastructure.api.main import create_app
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


def test_artex_bundle_export_import_dedup_validation_and_cascade_deletes(tmp_path: Path) -> None:
    src = ArtexStore(path=tmp_path / "src.json")
    n1 = src.add_node(title="Root goal", kind="goal")
    n2 = src.add_node(title="Verified finding", kind="finding")
    src.add_edge(from_id=n1.id, to_id=n2.id, kind="yields")
    lesson = src.add_lesson(cue="on 429", action="rotate", evidence="log line 42")
    gap = src.add_skill_gap(tool_name="write_file", symptom="plan_gate error", severity="high")
    src.add_dreamer_candidate(
        fact="Retry recovers socket drops",
        verbatim_quotes=["ConnectionResetError"],
        topic="nim",
    )

    bundle = src.export_bundle()
    assert bundle["schema_version"] == "1.0"

    # Inject one ungrounded lesson (missing evidence) and one dangling edge; import must skip them.
    bundle["lessons"].append({"id": "bad_lesson", "cue": "x", "action": "y", "evidence": ""})
    bundle["edges"].append({"id": "bad_edge", "from_id": n1.id, "to_id": "nonexistent", "kind": "proves"})

    dst = ArtexStore(path=tmp_path / "dst.json")
    first = dst.import_bundle(bundle)
    assert first["total_imported"] == 6
    assert first["skipped"]["lessons"] == 1
    assert first["skipped"]["edges"] == 1

    # Re-importing the same bundle deduplicates every valid item cleanly.
    second = dst.import_bundle(bundle)
    assert second["total_imported"] == 0

    # Deleting n1 cascades its edge.
    assert dst.delete_node(n1.id) is True
    assert dst.delete_node(n1.id) is False
    graph = dst.get_exploration()
    assert graph["node_count"] == 1
    assert graph["edge_count"] == 0

    assert dst.delete_lesson(lesson.id) is True
    assert dst.delete_skill_gap(gap.id) is True
    assert dst.delete_lesson("missing") is False


def test_artex_probe_export_import_and_delete_http_routes(tmp_path: Path) -> None:
    container = FakeContainer()
    container.artex_store = ArtexStore(path=tmp_path / "http.json")
    container.nim_provider = SimpleNamespace(
        model="nvidia/nemotron-3.5-lightning-30b-a3b",
        base_url="https://integrate.api.nvidia.com/v1",
        verify_connection=AsyncMock(
            return_value={
                "connected": True,
                "status": "connected",
                "message": "ok",
                "model": "nvidia/nemotron-3.5-lightning-30b-a3b",
                "base_url": "https://integrate.api.nvidia.com/v1",
            }
        ),
    )

    app = create_app()
    app.state.container = container
    client = TestClient(app)

    probe = client.post("/api/artex/diagnostics/probe", headers=AUTH)
    assert probe.status_code == 200
    assert probe.json()["connected"] is True
    assert isinstance(probe.json()["latency_ms"], float)

    node = client.post(
        "/api/artex/exploration/nodes",
        headers=AUTH,
        json={"kind": "goal", "title": "Export test"},
    ).json()
    exported = client.get("/api/artex/export", headers=AUTH)
    assert exported.status_code == 200
    assert len(exported.json()["nodes"]) == 1

    # Delete + 404 verification
    assert client.delete(f"/api/artex/exploration/nodes/{node['id']}", headers=AUTH).status_code == 200
    assert client.delete(f"/api/artex/exploration/nodes/{node['id']}", headers=AUTH).status_code == 404

    # Re-import from exported snapshot
    imp = client.post("/api/artex/import", headers=AUTH, json=exported.json())
    assert imp.status_code == 200
    assert imp.json()["total_imported"] == 1
