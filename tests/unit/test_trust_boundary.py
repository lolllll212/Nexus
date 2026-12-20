"""The trust boundary: REFUTED and UNKNOWN are immutable.

The tests pin the guarantee that an actor the host refuted - or could not
prove - never becomes routable again on its own say-so. Neither a plugin
supplying evidence, nor a learner ingesting the session, nor a promotion
attempt may move it; only an explicit operator action can.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.application.training.auto_learner import AutoLearner
from nexus.application.trust.trust_boundary import (
    TrustBoundaryError,
    TrustBoundaryService,
)
from nexus.domain.ports.plugin_registry import PluginKind, PluginRecord
from nexus.domain.value_objects.trust import (
    TrustEvidence,
    TrustState,
    apply_verdict,
    evaluate_promotion,
    is_pinned,
    routing_weight,
)
from nexus.infrastructure.adapters.plugins.loader import InMemoryPluginRegistry

CLEAN_EVIDENCE = TrustEvidence(
    sandbox_passed=True,
    effects_verified=True,
    parity_passed=True,
    trials=3,
    failures=0,
)


def _registry(*plugin_ids: str) -> InMemoryPluginRegistry:
    registry = InMemoryPluginRegistry()
    for plugin_id in plugin_ids:
        registry.register(
            PluginRecord(
                plugin_id=plugin_id,
                name=plugin_id.split(":", 1)[-1],
                kind=PluginKind.TOOL,
                tool_ids=(f"{plugin_id}_tool",),
            )
        )
    return registry


# --------------------------------------------------------------------------- #
# Domain: the ladder
# --------------------------------------------------------------------------- #


def test_refuted_and_unknown_are_terminal_rungs():
    assert is_pinned(TrustState.REFUTED)
    assert is_pinned(TrustState.UNKNOWN)
    assert not is_pinned(TrustState.QUARANTINED)
    assert not is_pinned(TrustState.PROBATION)
    assert not is_pinned(TrustState.TRUSTED)


def test_pinned_states_carry_no_routing_weight():
    assert routing_weight(TrustState.REFUTED) == 0.0
    assert routing_weight(TrustState.UNKNOWN) == 0.0
    assert routing_weight(TrustState.TRUSTED) == 1.0


def test_evidence_never_promotes_a_pinned_actor():
    """Even perfect evidence cannot lift a refuted or unproved actor."""
    for pinned in (TrustState.REFUTED, TrustState.UNKNOWN):
        assert evaluate_promotion(pinned, CLEAN_EVIDENCE) is pinned


def test_verdict_mapping_pins_only_the_non_proofs():
    assert apply_verdict(TrustState.PROBATION, "PROVED") is TrustState.PROBATION
    assert apply_verdict(TrustState.PROBATION, "REFUTED") is TrustState.REFUTED
    assert apply_verdict(TrustState.PROBATION, "unknown") is TrustState.UNKNOWN
    with pytest.raises(ValueError):
        apply_verdict(TrustState.PROBATION, "MAYBE")


def test_normal_ladder_still_promotes_one_rung_at_a_time():
    assert evaluate_promotion(TrustState.QUARANTINED, CLEAN_EVIDENCE) is TrustState.PROBATION
    assert evaluate_promotion(TrustState.PROBATION, CLEAN_EVIDENCE) is TrustState.TRUSTED


# --------------------------------------------------------------------------- #
# Plugin registry
# --------------------------------------------------------------------------- #


def test_registry_refuses_to_promote_a_pinned_plugin():
    registry = _registry("tool:demo")
    registry.set_trust("tool:demo", TrustState.PROBATION)
    registry.apply_verdict("tool:demo", "REFUTED", "the host disproved it")

    record = registry.apply_evidence("tool:demo", CLEAN_EVIDENCE)

    assert record.trust is TrustState.REFUTED
    assert record.is_pinned
    assert record.is_routable is False


def test_registry_records_the_verdict_and_the_reason():
    registry = _registry("tool:demo")
    record = registry.apply_verdict("tool:demo", "UNKNOWN", "no test evidence")

    assert record.verdict == "UNKNOWN"
    assert record.metadata["verdict_reason"] == "no test evidence"
    assert record.trust is TrustState.UNKNOWN


def test_a_proved_verdict_does_not_promote_by_itself():
    """A proof is evidence; the evidence ladder decides the rung."""
    registry = _registry("tool:demo")
    record = registry.apply_verdict("tool:demo", "PROVED")

    assert record.trust is TrustState.QUARANTINED
    assert record.verdict == "PROVED"
    assert record.is_routable is False


def test_a_pinned_verdict_survives_a_reload():
    registry = _registry("tool:demo")
    registry.apply_verdict("tool:demo", "REFUTED")

    registry.register(
        PluginRecord(
            plugin_id="tool:demo",
            name="demo",
            kind=PluginKind.TOOL,
            trust=TrustState.PROBATION,
        )
    )

    record = registry.get("tool:demo")
    assert record is not None
    assert record.trust is TrustState.REFUTED
    assert record.verdict == "REFUTED"


# --------------------------------------------------------------------------- #
# The boundary service
# --------------------------------------------------------------------------- #


def test_boundary_pins_a_refuted_actor():
    registry = _registry("tool:demo")
    boundary = TrustBoundaryService(registry)

    decision = boundary.record_verdict("tool:demo", "REFUTED", "cheat filter fired")

    assert decision.pinned is True
    assert decision.trust_after is TrustState.REFUTED
    assert boundary.is_promotable("tool:demo") is False


def test_boundary_refuses_to_promote_a_pinned_actor():
    registry = _registry("tool:demo")
    boundary = TrustBoundaryService(registry)
    boundary.record_verdict("tool:demo", "UNKNOWN")

    with pytest.raises(TrustBoundaryError):
        boundary.assert_promotable("tool:demo")


def test_boundary_rejects_an_unknown_actor_and_a_bad_verdict():
    boundary = TrustBoundaryService(_registry("tool:demo"))

    with pytest.raises(TrustBoundaryError):
        boundary.record_verdict("tool:nope", "REFUTED")
    with pytest.raises(TrustBoundaryError):
        boundary.record_verdict("tool:demo", "MAYBE")


def test_boundary_ledger_lists_pinned_actors():
    registry = _registry("tool:a", "tool:b")
    boundary = TrustBoundaryService(registry)
    boundary.record_verdict("tool:b", "REFUTED")

    assert [record.plugin_id for record in boundary.pinned_actors()] == ["tool:b"]
    ledger = boundary.ledger()
    assert {entry["plugin_id"] for entry in ledger} == {"tool:a", "tool:b"}


def test_operator_can_still_override_a_pin():
    """The pin is sticky against evidence, not against the operator."""
    registry = _registry("tool:demo")
    boundary = TrustBoundaryService(registry)
    boundary.record_verdict("tool:demo", "REFUTED")

    registry.set_trust("tool:demo", TrustState.QUARANTINED)

    assert registry.get("tool:demo").trust is TrustState.QUARANTINED
    assert boundary.is_promotable("tool:demo") is True


# --------------------------------------------------------------------------- #
# The learner
# --------------------------------------------------------------------------- #


def test_learner_refuses_a_refuted_session(tmp_path):
    from nexus.application.training.coding_store import CodingStore

    store = CodingStore(store_path=tmp_path / "coding.json")
    learner = AutoLearner(store)
    solution = "def sort(values):\n    return sorted(values)\n" + "# padding\n" * 10

    assert (
        learner.learn(
            task="sort a list",
            solution=solution,
            tools_used=["run_python"],
            verdict="REFUTED",
        )
        is None
    )
    assert store.list_all() == []


def test_learner_refuses_an_unknown_session(tmp_path):
    from nexus.application.training.coding_store import CodingStore

    store = CodingStore(store_path=tmp_path / "coding.json")
    learner = AutoLearner(store)
    solution = "def sort(values):\n    return sorted(values)\n" + "# padding\n" * 10

    assert (
        learner.learn(
            task="sort a list",
            solution=solution,
            tools_used=["run_python"],
            verdict="UNKNOWN",
        )
        is None
    )
    assert store.list_all() == []


def test_learner_refuses_a_session_with_no_verdict(tmp_path):
    """Unverified is not verified."""
    from nexus.application.training.coding_store import CodingStore

    store = CodingStore(store_path=tmp_path / "coding.json")
    learner = AutoLearner(store)
    solution = "def sort(values):\n    return sorted(values)\n" + "# padding\n" * 10

    assert (
        learner.learn(
            task="sort a list",
            solution=solution,
            tools_used=["run_python"],
        )
        is None
    )
    assert store.list_all() == []


def test_learner_ingests_a_proved_session(tmp_path):
    from nexus.application.training.coding_store import CodingStore

    store = CodingStore(store_path=tmp_path / "coding.json")
    learner = AutoLearner(store)
    solution = "def sort(values):\n    return sorted(values)\n" + "# padding\n" * 10

    learned = learner.learn(
        task="sort a list",
        solution=solution,
        tools_used=["run_python"],
        verdict="PROVED",
    )

    assert learned is not None
    assert learned.source == "auto-learned"


# --------------------------------------------------------------------------- #
# The trust_gate tool
# --------------------------------------------------------------------------- #


def test_trust_gate_records_the_verdict_against_the_actor(tmp_path):
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_trust_boundary,
    )

    registry = _registry("tool:demo")
    boundary = TrustBoundaryService(registry)
    target = tmp_path / "demo.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    set_trust_boundary(boundary)
    try:
        result = asyncio.run(
            EXTENDED_HANDLERS["trust_gate"](
                {
                    "path": str(target),
                    "before": "def f():\n    return 1\n",
                    "after": "def f():\n    return 1\n",
                    "prove": False,
                    "actor": "tool:demo",
                }
            )
        )
    finally:
        set_trust_boundary(None)

    assert result["status"] in {"PROVED", "UNKNOWN"}
    assert result["trust"]["recorded"] is True
    assert result["trust"]["actor"] == "tool:demo"
    # UNKNOWN (no test evidence) pins the actor; PROVED only records.
    record = registry.get("tool:demo")
    assert record is not None
    assert record.verdict == result["status"]
    assert record.is_pinned == (result["status"] == "UNKNOWN")


def test_trust_gate_reports_an_unknown_actor_without_recording(tmp_path):
    from nexus.infrastructure.adapters.execution.extended_tools import (
        EXTENDED_HANDLERS,
        set_trust_boundary,
    )

    boundary = TrustBoundaryService(_registry("tool:demo"))
    target = tmp_path / "demo.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    set_trust_boundary(boundary)
    try:
        result = asyncio.run(
            EXTENDED_HANDLERS["trust_gate"](
                {
                    "path": str(target),
                    "before": "def f():\n    return 1\n",
                    "after": "def f():\n    return 1\n",
                    "prove": False,
                    "actor": "tool:ghost",
                }
            )
        )
    finally:
        set_trust_boundary(None)

    assert result["trust"]["recorded"] is False
    assert "ghost" in result["trust"]["reason"]


# --------------------------------------------------------------------------- #
# The API
# --------------------------------------------------------------------------- #


def test_trust_routes_expose_the_ledger_and_refuse_a_pinned_promotion():
    from fastapi.testclient import TestClient

    from nexus.infrastructure.api.main import create_app
    from tests.fakes.container import TEST_API_KEY_1, FakeContainer

    app = create_app()
    container = FakeContainer()
    container.plugin_registry = _registry("tool:demo")
    container.trust_boundary = TrustBoundaryService(container.plugin_registry)
    app.state.container = container
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {TEST_API_KEY_1}"}

    ledger = client.get("/v1/trust/ledger", headers=headers)
    assert ledger.status_code == 200
    assert ledger.json()["counts"]["total"] == 1

    verdict = client.post(
        "/v1/trust/actors/tool:demo/verdict",
        params={"verdict": "REFUTED", "reason": "cheat filter fired"},
        headers=headers,
    )
    assert verdict.status_code == 200
    assert verdict.json()["pinned"] is True

    promote = client.post("/v1/trust/actors/tool:demo/promote", headers=headers)
    assert promote.status_code == 409
    assert "pinned" in promote.json()["detail"]


def test_trust_routes_require_authentication():
    from fastapi.testclient import TestClient

    from nexus.infrastructure.api.main import create_app
    from tests.fakes.container import FakeContainer

    app = create_app()
    app.state.container = FakeContainer()
    client = TestClient(app)

    assert client.get("/v1/trust/ledger").status_code == 401
