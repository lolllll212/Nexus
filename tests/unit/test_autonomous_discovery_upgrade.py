"""Tests for the phased autonomous-discovery / simulation / audit upgrade.

Everything here is offline and deterministic: the datasets are committed, the
phase is fixed with an injected clock, and no model, container or network is
used. The point of the suite is to pin the *gates* as much as the happy paths.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from nexus.application.autonomy.phase_gate import PhaseGate
from nexus.application.discovery.engine import GenerativeDiscoveryUseCase
from nexus.application.discovery.seeding import CorpusSeeder, concept_id
from nexus.application.subcortex.dreaming.compress import consolidate_adapters
from nexus.application.subcortex.dreaming.multi_physics import SimulationSpec, WorldSimulation
from nexus.application.subcortex.dreaming.prune import prune_adapters
from nexus.application.subcortex.neural_core import LearningSample, build_neural_core
from nexus.application.tools.deep_audit import DeepAuditUseCase
from nexus.application.tools.error_recovery import TopLevelErrorHandler, redact
from nexus.application.training.coding_store import CodingStore
from nexus.application.training.continuous_learner import ContinuousLearner
from nexus.application.training.curriculum import TOTAL_REPOSITORIES, CurriculumIndex
from nexus.application.training.git_ingester import CurriculumIngester
from nexus.application.training.lora_pipeline import LoRAPipeline, PreferencePair
from nexus.domain.discovery.complexity import assess, classify_exponent_growth, make_candidate
from nexus.domain.discovery.identities import identity_catalog, verify_catalog
from nexus.domain.discovery.paradigms import FAMILIES, demonstrate, paradigm_catalog
from nexus.domain.value_objects.synapse import AdapterDelta, merge_adapter_deltas, prune_adapter_delta
from nexus.infrastructure.adapters.discovery.loaders import load_corpus, load_curriculum
from nexus.infrastructure.adapters.security.defensive_monitor import DefensiveSecurityMonitor
from nexus.infrastructure.adapters.swarm.consensus import review_discovery_candidate
from nexus.infrastructure.adapters.swarm.discovery_swarm import DiscoverySwarm

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def corpus():
    return load_corpus()


def _gate(phase_date: datetime) -> PhaseGate:
    return PhaseGate(now=lambda: phase_date, env={})


# ── Phased execution gate ───────────────────────────────────────────────────


def test_pre_board_allows_only_passive_capabilities() -> None:
    gate = _gate(datetime(2026, 11, 6, tzinfo=UTC))
    assert gate.phase.value == "pre_board"
    for capability in (
        "passive_indexing",
        "concept_graph_seeding",
        "nightly_eval",
        "defensive_monitoring",
        "error_handling",
        "corpus_curation",
    ):
        assert gate.allow(capability).allowed, capability
    for capability in (
        "full_training",
        "simulation_rollout",
        "robotics_training",
        "autonomous_theorem_synthesis",
        "internet_learning",
        "live_osint_collection",
        "autonomous_goal_execution",
    ):
        assert not gate.allow(capability).allowed, capability


def test_post_board_unlock_still_requires_eval_gate() -> None:
    gate = PhaseGate(
        now=lambda: datetime(2027, 4, 2, tzinfo=UTC),
        env={"NEXUS_EVAL_MIN_PASS_RATE": "0.5"},
    )
    assert gate.phase.value == "post_board"
    assert gate.unlock_training(0.4)[0] is False
    assert gate.unlock_training(0.5)[0] is True
    assert not gate.allow("full_training").allowed  # no pass rate supplied
    assert gate.allow("full_training", eval_pass_rate=0.9).allowed


def test_phase_override_does_not_bypass_eval_gate() -> None:
    gate = PhaseGate(
        now=lambda: datetime(2026, 11, 6, tzinfo=UTC),
        env={"NEXUS_PHASE_OVERRIDE": "post_board", "NEXUS_EVAL_MIN_PASS_RATE": "0.8"},
    )
    assert gate.phase.value == "post_board"
    assert gate.unlock_training(0.1)[0] is False
    assert gate.unlock_training(0.8)[0] is True


# ── Datasets ────────────────────────────────────────────────────────────────


def test_corpus_is_large_cross_epoch_and_valid(corpus) -> None:
    assert corpus.validate() == []
    stats = corpus.stats()
    assert len(corpus) == stats["records"] == 109
    assert stats["links"] == 102
    assert set(stats["eras"]) >= {"ancient", "medieval", "modern"}
    assert stats["rejected_or_superseded"] >= 20
    assert len(corpus.cross_epoch_pairs()) > 0
    assert len(corpus.rejected_bridges()) > 0


def test_curriculum_manifest_has_exactly_110_valid_repositories() -> None:
    index = CurriculumIndex.from_manifest(load_curriculum())
    assert len(index) == TOTAL_REPOSITORIES == 110
    assert index.validate() == []
    assert index.counts()["coding"] == 30
    assert all(len(index.by_track(track)) == 10 for track in index.counts() if track != "coding")
    assert all(entry.mode == "passive-indexing" for entry in index.entries)


def test_curriculum_ingester_indexes_only_local_checkouts(tmp_path: Path) -> None:
    store = CodingStore(store_path=tmp_path / "examples.json")
    ingester = CurriculumIngester(store, phase_gate=_gate(datetime(2026, 11, 6, tzinfo=UTC)))
    stats = ingester.index_manifest()
    assert stats["total"] == 110
    report = ingester.ingest(repos_root=tmp_path / "checkouts", limit=3)
    payload = report.to_dict()
    assert payload["total_repositories"] == 110
    assert payload["repos_missing_locally"] == 3
    assert payload["examples_added"] == 0


# ── Identities, paradigms and the complexity firewall ──────────────────────


def test_all_historical_identities_verify_exactly() -> None:
    results = verify_catalog(samples=12)
    assert len(results) == len(identity_catalog()) == 6
    assert all(result.passed for result in results.values())


def test_paradigm_catalog_solves_every_family_independently() -> None:
    specs = paradigm_catalog(seed=99)
    assert {spec.family for spec in specs} == set(FAMILIES)
    assert all(demonstrate(spec).verified for spec in specs)


def test_complexity_firewall_never_claims_a_resolution() -> None:
    verdict = assess(make_candidate("p_vs_np", "tropical", "a possible approach"))
    assert verdict.verified is False
    assert any("open conjecture" in reason for reason in verdict.reasons)
    probe = classify_exponent_growth([(n, 2 ** (0.9 + 1.0 / n)) for n in range(10, 30)])
    assert probe["eth_downgraded"] is False
    assert probe["status"] == "suggestive_only"


# ── Generative engine, swarm and seeding ────────────────────────────────────


def test_generative_engine_stays_passive_and_honest(corpus) -> None:
    batch = GenerativeDiscoveryUseCase(corpus, phase_gate=_gate(datetime(2026, 11, 6, tzinfo=UTC))).run(
        count=3, dataset_rows=8
    )
    assert batch.phase == "pre_board"
    assert len(batch.ideas) == 3
    assert len(batch.datasets) == 4
    assert all(dataset.verified for dataset in batch.datasets)
    assert all(value for value in batch.identity_checks.values())
    assert batch.complexity["eth_probe"]["eth_downgraded"] is False
    assert batch.complexity["claims_resolved"] == []
    assert all(not item["verified"] for item in batch.complexity["candidates"])


def test_reviewer_rejects_unfalsifiable_and_resolved_conjecture_claims() -> None:
    assert review_discovery_candidate({})["verdict"] == "request_changes"
    asserted = review_discovery_candidate(
        {
            "falsifiable_prediction": "a numeric output",
            "verification_plan": ["run checker"],
            "corpus_refs": ["degen_eight_square"],
            "claim": "proves P = NP",
        }
    )
    assert asserted["verdict"] == "request_changes"


def test_discovery_swarm_approves_and_converges(corpus) -> None:
    left = DiscoverySwarm(corpus, phase_gate=_gate(datetime(2026, 11, 6, tzinfo=UTC)))
    right = DiscoverySwarm(corpus)
    report = left.run(count=3, dataset_rows=6)
    assert report.generated == 3 and report.approved == 3 and report.rejected == 0
    assert report.rollout_allowed is False
    assert report.state_hash == right.merge(left)


@pytest.mark.asyncio
async def test_corpus_seeder_is_idempotent_and_typed(corpus) -> None:
    from tests.fakes import FakeConceptRepository, FakeMemoryRepository

    seeder = CorpusSeeder(corpus)
    first = await seeder.seed_all(FakeConceptRepository(), FakeMemoryRepository())
    second = await seeder.seed_all(FakeConceptRepository(), FakeMemoryRepository())
    assert (first.concepts, first.connections, first.memories) == (109, 102, 109)
    assert first.to_dict() == second.to_dict()
    assert concept_id("brahmagupta_identity") == concept_id("brahmagupta_identity")


# ── Neural mini-architecture and adapter consolidation ──────────────────────


def test_adapter_delta_algebra_merges_and_prunes() -> None:
    deltas = [
        AdapterDelta("physics", {"a": 0.9, "b": 0.01}, 1),
        AdapterDelta("physics", {"a": 0.4, "c": 0.3}, 2),
    ]
    merged = merge_adapter_deltas(deltas, max_rank=8)
    assert merged.cycle == 2
    assert merged.weights["a"] > 1.0
    assert "b" not in prune_adapter_delta(merged).weights
    _, pruning = prune_adapters(deltas)
    assert pruning.weights_before == 4 and pruning.weights_after == 3
    assert prune_adapter_delta(deltas[0], threshold=0.5).weights == {"a": 0.9}


@pytest.mark.asyncio
async def test_neural_core_learns_and_exposes_module_signatures() -> None:
    from tests.fakes.container import FakeContainer

    container = FakeContainer()
    core = build_neural_core(container.event_bus, container.column_registry, container.policy_store)
    samples = [LearningSample(f"physics sample {i}", "recall", ("recall", "derive")) for i in range(5)]
    report = await core.learn("physics", samples)
    assert report.samples == 5
    assert 0 <= report.correct <= 5
    assert 0.0 <= report.accuracy <= 1.0
    assert core.consolidate()
    assert {"amygdala", "thalamus", "fourier_router", "basal_ganglia"} == {
        entry["name"] for entry in core.module_signatures()
    }


def test_lora_pipeline_reports_adapter_consolidation_on_every_path() -> None:
    deltas = [AdapterDelta("physics", {"a": 0.9, "b": 0.01}, 1)]
    for pairs in ([], [PreferencePair("t", "chosen", "rejected", "p1")]):
        pipeline = LoRAPipeline(
            pairs_source=lambda ps=pairs: ps,
            train=lambda _p, _o: True,
            evaluate=lambda _o: 0.9,
            baseline_pass_rate=0.8,
            swap_model=lambda _o: True,
            min_pass_rate=0.5,
            adapter_deltas=lambda: deltas,
        )
        result = pipeline.run()
        assert result.adapter_report is not None
        assert result.adapter_report["weights_kept"] >= 1
    assert consolidate_adapters(deltas).to_dict()["deltas_in"] == 1


# ── Passive continuous learning ─────────────────────────────────────────────


def test_continuous_learner_is_idempotent_and_never_trains(tmp_path: Path) -> None:
    store = CodingStore(store_path=tmp_path / "examples.json")
    learner = ContinuousLearner(store=store, phase_gate=_gate(datetime(2026, 11, 6, tzinfo=UTC)))
    first = learner.run_cycle()
    second = learner.run_cycle()
    assert first["allowed"] and first["phase"] == "pre_board"
    assert first["topics_indexed"] == 12 and first["curriculum_repositories"] == 110
    assert first["full_training_allowed"] is False
    assert second["topics_indexed"] == 0 and second["topics_skipped"] == 12
    assert len(store._examples) == 12
    assert first["perception"]["beyond_binary"] is True
    assert first["perception"]["trit_string"] == "-0+00+"


# ── Multi-physics world simulation ──────────────────────────────────────────


def test_world_simulation_default_suite_passes_all_invariants() -> None:
    engine = WorldSimulation()
    result = engine.run_many(engine.default_suite(steps=80))
    assert result.all_verified
    assert set(result.domains) == {"coding", "biology", "physics", "math", "chemistry", "quantum", "robotics"}
    assert all(report.checksum for report in result.reports)


def test_quantum_simulator_rejects_unknown_gate() -> None:
    with pytest.raises(ValueError):
        WorldSimulation().run(SimulationSpec("quantum", "bad", {"gates": ["NOPE:0"]}))


# ── Defensive audit and error recovery ──────────────────────────────────────


@pytest.mark.asyncio
async def test_deep_audit_grades_itself_and_reports_unavailable_bridges() -> None:
    async def bridge(tool: str, args: dict) -> dict:
        return {"output": "", "error": "REA is not built"}

    use_case = DeepAuditUseCase(
        rea_bridge=bridge,
        security_monitor=DefensiveSecurityMonitor(),
    )
    report = await use_case.run(
        "src/nexus/application/tools/deep_audit.py",
        tools=[{"tool": "inspect_pe_resources", "args": {}}],
        max_files=1,
    )
    assert report.verified
    assert report.quality["passed"] is True
    assert report.security["framework"]["network_calls"] == 0
    assert report.notes and "REA is not built" in report.notes[0]
    assert report.checksum


def test_defensive_monitor_never_leaks_secret_values() -> None:
    posture = DefensiveSecurityMonitor().posture("https://example.com/a")
    assert posture["framework"]["posture"] == "defensive-passive"
    assert posture["target"]["network_calls"] == 0
    assert posture["secrets"]["values_exposed"] is False


@pytest.mark.asyncio
async def test_top_level_error_handler_redacts_and_defers_healing() -> None:
    handler = TopLevelErrorHandler()
    report = await handler.handle(
        ModuleNotFoundError("No module named 'x'; api_key=supersecret"),
        {"path": "/api/test", "method": "POST"},
    )
    assert report.classification == "dependency"
    assert report.retryable is True
    assert "supersecret" not in report.message
    assert report.heal["status"] == "proposal_needed"
    assert report.quality["passed"] is True
    assert len(report.recovery_id) == 16
    assert "Bearer [REDACTED]" in redact("Authorization: Bearer abc.def-123")


# ── Math-tools plugin ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_math_tools_plugin_exposes_verified_discovery_tools() -> None:
    from plugins.math_tools import HANDLERS, TOOLS

    assert all(tool.id in HANDLERS for tool in TOOLS)
    assert len(TOOLS) >= 7
    catalog = await HANDLERS["math_identity_catalog"]({})
    assert catalog["count"] == 6
    check = await HANDLERS["math_identity_check"]({"identity": "degen_eight_square"})
    assert check["passed"] is True
    mapping = await HANDLERS["math_cross_epoch_map"]({"term": "algebra"})
    assert mapping["verified"] is True
    invented = await HANDLERS["math_paradigm_invent"]({"seed": 7})
    assert invented["verified"] is True
    paradigms = await HANDLERS["math_paradigm_catalog"]({})
    assert paradigms["all_verified"] is True
