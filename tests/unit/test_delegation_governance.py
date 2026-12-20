"""Delegation governance tests - capability scopes, budget escrow, plugin trust.

Covers:
  - CapabilityScope: path/host matching, intersection-only narrowing, no
    escalation, dict round-trip.
  - BudgetEscrow + EscrowLedger: share, depth limit, min-token floor, reclaim
    on settle/release/failure, clamping.
  - Trust ladder: one rung at a time, automatic demotion on failure, routing
    weights, registry transitions.
  - CapabilityGate + ScopedToolRegistry: effect catalog, read-only hiding,
    allowlist, quarantined plugin tools, delegation to the inner registry.
  - Wiring: agent capability through the register use case and the swarm API,
    redis dict round-trip, executor hiding disallowed tools, budget refusal,
    and clean release when the cortex raises.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from fastapi.testclient import TestClient

from nexus.application.cortex.process_message import MessageResult
from nexus.application.swarm.escrow import EscrowLedger, usage_tokens
from nexus.application.swarm.swarm import RegisterAgentUseCase
from nexus.application.tools.capability_gate import (
    CapabilityGate,
    ScopedToolRegistry,
    classify_tool,
    scoped_view,
)
from nexus.domain.entities.agent import Agent
from nexus.domain.entities.tool import Tool
from nexus.domain.ports.plugin_registry import PluginKind, PluginRecord
from nexus.domain.value_objects.budget_escrow import BudgetEscrow, BudgetExhausted
from nexus.domain.value_objects.capability import (
    CapabilityEscalation,
    CapabilityScope,
    Effect,
)
from nexus.domain.value_objects.schema import JSONSchema
from nexus.domain.value_objects.trust import (
    TrustEvidence,
    TrustState,
    evaluate_promotion,
    routing_weight,
)
from nexus.infrastructure.adapters.persistence.redis_agent_repository import _agent_from_dict
from nexus.infrastructure.adapters.plugins.loader import (
    InMemoryPluginRegistry,
    _parse_capability,
)
from nexus.infrastructure.adapters.swarm.executor import SwarmAgentExecutor
from nexus.infrastructure.adapters.swarm.repositories import InMemoryAgentRepository
from nexus.infrastructure.api.main import create_app
from tests.fakes import FakeToolRegistry
from tests.fakes.container import TEST_API_KEY_1, FakeContainer

AUTH = {"Authorization": f"Bearer {TEST_API_KEY_1}"}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #


def _tool(registry: FakeToolRegistry, tool_id: str) -> Tool:
    tool = Tool(
        name=tool_id,
        description=tool_id,
        input_schema=JSONSchema(type="object", properties={}),
        output_schema=JSONSchema(type="object", properties={}),
        id=tool_id,
    )
    registry.tools[tool.id] = tool
    return tool


class _RecordingChat:
    """Minimal cortex stand-in: records the run and returns fixed usage."""

    def __init__(self, result: MessageResult | None = None, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self._result = result
        self._error = error

    async def execute(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def _result(usage_tokens_value: int = 0, tools_used: list[str] | None = None) -> MessageResult:
    return MessageResult(
        response="done",
        session_id="s",
        thoughts=[],
        tools_used=list(tools_used or []),
        memories_recalled=0,
        usage=([{"total_tokens": usage_tokens_value}] if usage_tokens_value is not None else []),
    )


# --------------------------------------------------------------------------- #
# CapabilityScope
# --------------------------------------------------------------------------- #


def test_workspace_scope_bounds_paths_in_both_directions():
    scope = CapabilityScope.workspace("src")
    assert scope.allows_read("src/nexus/app.py")
    assert scope.allows_write("src/nexus/app.py")
    assert not scope.allows_write("tests/test_app.py")
    assert not scope.allows_read("../etc/passwd")


def test_read_only_scope_denies_writes_even_with_wildcard_paths():
    scope = CapabilityScope.read_only()
    assert scope.allows_read("anywhere.txt")
    assert not scope.allows_write("anywhere.txt")
    assert not scope.allows_host("example.com")
    assert not scope.allows_effect(Effect.FS_WRITE)


def test_empty_effect_set_denies_everything():
    scope = CapabilityScope.none()
    assert scope.effects == frozenset()
    assert not scope.permits(Effect.READ_ONLY)
    assert not scope.permits(Effect.EXEC)


def test_narrow_is_intersection_and_never_widens():
    parent = CapabilityScope.workspace("src", effects=frozenset({Effect.READ_ONLY, Effect.FS_WRITE}))
    child = CapabilityScope.workspace("src/nexus")
    narrowed = child.narrow(parent)
    assert narrowed.effects == frozenset({Effect.READ_ONLY, Effect.FS_WRITE})
    assert narrowed.allows_write("src/nexus/a.py")
    assert not narrowed.allows_write("src/other/a.py")

    empty_narrow = CapabilityScope.workspace("docs").narrow(parent)
    assert empty_narrow.write_paths == ()
    assert not empty_narrow.allows_write("docs/a.md")


def test_scope_escalation_is_rejected():
    parent = CapabilityScope.workspace("src")
    escalated = CapabilityScope.unrestricted()
    assert not escalated.is_subset_of(parent)
    with pytest.raises(CapabilityEscalation):
        escalated.require_within(parent)
    assert parent.require_within(parent) is parent


def test_host_wildcard_and_port_agnostic_hosts():
    scope = CapabilityScope(effects=frozenset({Effect.NET}), net_hosts=("*.example.com",))
    assert scope.allows_host("api.example.com")
    assert scope.allows_host("example.com")
    assert not scope.allows_host("example.org")


def test_scope_dict_round_trip_and_missing_defaults():
    scope = CapabilityScope(
        effects=frozenset({Effect.READ_ONLY, Effect.NET}),
        read_paths=("docs/**",),
        write_paths=(),
        net_hosts=("api.example.com",),
    )
    assert CapabilityScope.from_dict(scope.to_dict()) == scope
    assert CapabilityScope.from_dict(None) is None
    assert CapabilityScope.from_dict({}) is None
    assert CapabilityScope.from_dict({"effects": ["exec"]}).allows_effect(Effect.EXEC)
    with pytest.raises(ValueError):
        CapabilityScope.from_dict({"effects": ["teleport"]})


# --------------------------------------------------------------------------- #
# BudgetEscrow + EscrowLedger
# --------------------------------------------------------------------------- #


def test_escrow_share_and_depth():
    parent = BudgetEscrow(tokens=2000, tool_calls=10, budget_share=0.5, max_depth=2)
    child, tokens, calls = parent.spawn()
    assert (tokens, calls) == (1000, 5)
    assert child.depth == 1 and child.max_depth == 2
    grandchild, grant, _ = child.spawn()
    assert grant == 500 and grandchild.depth == 2
    with pytest.raises(BudgetExhausted):
        grandchild.spawn()


def test_escrow_refuses_below_min_tokens():
    parent = BudgetEscrow(tokens=100, budget_share=0.5, min_tokens=256)
    with pytest.raises(BudgetExhausted):
        parent.spawn()


def test_escrow_reclaim_clamps_overuse():
    reclaim = BudgetEscrow.reclaim(100, 2, used_tokens=500, used_calls=99)
    assert reclaim.tokens == 0 and reclaim.tool_calls == 0
    reclaim = BudgetEscrow.reclaim(100, 2, used_tokens=40, used_calls=1)
    assert reclaim.tokens == 60 and reclaim.tool_calls == 1


def test_ledger_settle_and_release_credit_the_parent():
    ledger = EscrowLedger(BudgetEscrow(tokens=1000, tool_calls=10))
    grant = ledger.open()
    assert grant.escrow.tokens == 500
    assert ledger.available_tokens == 500

    ledger.settle(grant.grant_id, tokens_used=100, calls_used=2)
    assert ledger.available_tokens == 900
    assert ledger.available_calls == 8
    assert ledger.summary()["open_grants"] == 0

    second = ledger.open()
    ledger.release(second.grant_id)
    assert ledger.available_tokens == 900
    assert ledger.get(second.grant_id).settled


def test_ledger_is_idempotent_and_rejects_unknown_grants():
    ledger = EscrowLedger(BudgetEscrow(tokens=1000, tool_calls=10))
    grant = ledger.open()
    first = ledger.settle(grant.grant_id, tokens_used=10)
    assert first.tokens == 490
    assert ledger.settle(grant.grant_id, tokens_used=10).tokens == 0
    with pytest.raises(KeyError):
        ledger.get("nope")


def test_ledger_depth_limit_and_settled_parent():
    ledger = EscrowLedger(BudgetEscrow(tokens=1000, tool_calls=10, max_depth=1))
    child = ledger.open()
    with pytest.raises(BudgetExhausted):
        ledger.open(child.grant_id)

    ledger.settle(child.grant_id)
    with pytest.raises(BudgetExhausted):
        ledger.open(child.grant_id)


def test_usage_tokens_sums_provider_reports():
    assert usage_tokens(None) == 0
    assert usage_tokens([{"prompt_tokens": 3, "completion_tokens": 4}]) == 7
    assert usage_tokens([{"total_tokens": 10}, {"prompt_tokens": 1}]) == 11


# --------------------------------------------------------------------------- #
# Trust ladder + registry
# --------------------------------------------------------------------------- #


def test_trust_promotes_one_rung_at_a_time():
    clean = TrustEvidence(sandbox_passed=True, effects_verified=True, parity_passed=True, trials=3)
    assert evaluate_promotion(TrustState.QUARANTINED, clean) is TrustState.PROBATION
    probation = evaluate_promotion(TrustState.QUARANTINED, clean)
    assert evaluate_promotion(probation, clean) is TrustState.TRUSTED
    assert routing_weight(TrustState.QUARANTINED) == 0.0
    assert routing_weight(TrustState.PROBATION) == 0.5


def test_trust_stays_put_without_clean_evidence_or_on_failure():
    dirty = TrustEvidence(sandbox_passed=True, effects_verified=False, trials=5)
    assert evaluate_promotion(TrustState.QUARANTINED, dirty) is TrustState.QUARANTINED

    failed = TrustEvidence(
        sandbox_passed=True, effects_verified=True, parity_passed=True, trials=5, failures=1
    )
    assert evaluate_promotion(TrustState.TRUSTED, failed) is TrustState.QUARANTINED


def test_registry_keeps_earned_trust_on_reload_and_promotes():
    registry = InMemoryPluginRegistry()
    record = PluginRecord(
        plugin_id="tool:demo",
        name="demo",
        kind=PluginKind.TOOL,
        tool_ids=("demo_tool",),
    )
    registry.register(record)
    assert registry.get("tool:demo").routing_weight == 0.0

    registry.set_trust("tool:demo", TrustState.PROBATION)
    registry.register(record)
    assert registry.get("tool:demo").trust is TrustState.PROBATION

    promoted = registry.apply_evidence(
        "tool:demo",
        TrustEvidence(sandbox_passed=True, effects_verified=True, parity_passed=True, trials=3),
    )
    assert promoted.trust is TrustState.TRUSTED
    assert [r.plugin_id for r in registry.list_all(routable_only=True)] == ["tool:demo"]
    registry.quarantine("tool:demo", reason="regression")
    assert registry.list_all(routable_only=True) == []
    with pytest.raises(KeyError):
        registry.set_trust("tool:missing", TrustState.TRUSTED)


def test_plugin_capability_parsing_fails_closed():
    assert _parse_capability(None) is None
    scope = _parse_capability({"effects": ["read_only"], "read_paths": ["docs/**"]})
    assert scope is not None and scope.effects == frozenset({Effect.READ_ONLY})
    assert _parse_capability(["net"]).effects == frozenset({Effect.NET})
    assert _parse_capability({"effects": ["nonsense"]}) == CapabilityScope.none()


# --------------------------------------------------------------------------- #
# Capability gate + scoped registry
# --------------------------------------------------------------------------- #


def test_catalog_classifies_shipped_tools_and_fails_closed():
    assert Effect.EXEC in classify_tool("run_shell")
    assert Effect.FS_WRITE in classify_tool("write_file")
    assert Effect.NET in classify_tool("web_fetch")
    assert classify_tool("read_file") == frozenset({Effect.READ_ONLY})
    assert classify_tool("brand_new_tool") == frozenset({Effect.EXEC})


async def test_read_only_scope_hides_write_and_exec_tools():
    inner = FakeToolRegistry()
    _tool(inner, "read_file")
    _tool(inner, "write_file")
    _tool(inner, "run_shell")
    view = ScopedToolRegistry(inner, CapabilityGate(), scope=CapabilityScope.read_only())

    visible = {tool.id for tool in await view.list_all()}
    assert visible == {"read_file"}
    assert await view.get("write_file") is None
    assert (await view.get("read_file")).id == "read_file"
    assert [tool.id for tool in await view.search("anything")] == ["read_file"]


async def test_allowlist_and_quarantined_plugins_are_hidden_then_revealed():
    inner = FakeToolRegistry()
    _tool(inner, "read_file")
    _tool(inner, "demo_tool")
    registry = InMemoryPluginRegistry(
        [
            PluginRecord(
                plugin_id="tool:demo",
                name="demo",
                capability=CapabilityScope.read_only(),
                tool_ids=("demo_tool",),
            )
        ]
    )
    view = scoped_view(
        inner,
        scope=CapabilityScope.unrestricted(),
        allowlist=None,
        plugin_records=registry.list_all(),
    )
    assert {tool.id for tool in await view.list_all()} == {"read_file"}

    registry.set_trust("tool:demo", TrustState.PROBATION)
    revealed = scoped_view(
        inner,
        scope=CapabilityScope.unrestricted(),
        allowlist=None,
        plugin_records=registry.list_all(),
    )
    assert {tool.id for tool in await revealed.list_all()} == {"read_file", "demo_tool"}


async def test_scoped_view_delegates_writes_to_the_inner_registry():
    inner = FakeToolRegistry()
    view = ScopedToolRegistry(inner, CapabilityGate(), scope=CapabilityScope.read_only())
    tool = _tool(inner, "write_file")
    tool.description = "updated"
    await view.update(tool)
    assert inner.tools["write_file"].description == "updated"
    await view.register(_tool(inner, "read_file"))
    assert "read_file" in inner.tools


# --------------------------------------------------------------------------- #
# Wiring: agent, API, redis, executor
# --------------------------------------------------------------------------- #


async def test_register_agent_use_case_stores_capability():
    repo = InMemoryAgentRepository()
    use_case = RegisterAgentUseCase(repo)
    agent = await use_case.execute(
        name="reader",
        tenant_id="t1",
        owner_id="u1",
        system_prompt="read only",
        capability=CapabilityScope.read_only(),
    )
    assert agent.capability is not None
    assert not agent.capability.allows_write("src/x.py")
    stored = await repo.get(agent.id, tenant_id="t1")
    assert stored is not None and stored.capability == agent.capability


def test_redis_agent_dict_round_trip_includes_capability():
    payload = {
        "id": "a1",
        "name": "n",
        "tenant_id": "t1",
        "owner_id": "u1",
        "system_prompt": "p",
        "role": "worker",
        "tools": ["read_file"],
        "capability": {
            "effects": ["read_only"],
            "read_paths": ["docs/**"],
            "write_paths": [],
            "net_hosts": [],
        },
        "status": "active",
        "created_at": "2024-01-01T00:00:00+00:00",
        "updated_at": "2024-01-01T00:00:00+00:00",
        "metadata": {},
    }
    agent = _agent_from_dict(payload)
    assert agent.capability is not None
    assert agent.capability.allows_read("docs/a.md")
    assert agent.capability.to_dict()["effects"] == ["read_only"]

    payload.pop("capability")
    assert _agent_from_dict(payload).capability is None


def test_swarm_api_round_trips_capability():
    app = create_app()
    client = TestClient(app)
    fake = FakeContainer()
    app.state.container = fake
    client.app.state.container = fake

    created = client.post(
        "/v1/agents",
        headers=AUTH,
        json={
            "name": "reader",
            "system_prompt": "read only",
            "tools": ["read_file"],
            "capability": {"effects": ["read_only"], "read_paths": ["docs/**"]},
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["capability"]["effects"] == ["read_only"]
    assert body["capability"]["read_paths"] == ["docs/**"]

    listed = client.get("/v1/agents", headers=AUTH)
    assert listed.status_code == 200
    assert listed.json()[0]["capability"]["effects"] == ["read_only"]


async def test_executor_hides_tools_outside_the_agent_scope():
    fake = FakeContainer()
    _tool(fake.tool_registry, "read_file")
    _tool(fake.tool_registry, "run_shell")

    class Scripted:
        def __init__(self) -> None:
            self.responses = [
                'TOOL_CALL: {"tool_id": "run_shell", "params": {}}',
                "FINAL ANSWER: computed",
            ]

        async def complete(self, messages, temperature=0.7, max_tokens=4096, tools=None):
            return self.responses.pop(0) if self.responses else "FINAL ANSWER: done"

        async def extract_structured(self, content, schema, instructions=""):
            return {}

    fake.process_message._llm = Scripted()
    agent = Agent(
        name="reader",
        tenant_id="t1",
        owner_id="u1",
        system_prompt="read only",
        capability=CapabilityScope.read_only(),
    )
    executor = SwarmAgentExecutor(fake.process_message, fake.tool_registry)
    out = await executor.run_agent(agent, "run the shell", "t1")

    assert out == "computed"
    assert "run_shell" not in fake.executor.executed


async def test_executor_refuses_when_escrow_cannot_spawn():
    chat = _RecordingChat(_result())
    executor = SwarmAgentExecutor(
        chat,
        FakeToolRegistry(),
        budget=BudgetEscrow(tokens=1000, tool_calls=10, max_depth=0),
    )
    agent = Agent(name="a", tenant_id="t1", owner_id="u1", system_prompt="p")

    with pytest.raises(BudgetExhausted):
        await executor.run_agent(agent, "task", "t1")
    assert chat.calls == []


async def test_executor_settles_usage_and_releases_on_failure():
    chat = _RecordingChat(_result(usage_tokens_value=120, tools_used=["read_file"]))
    executor = SwarmAgentExecutor(
        chat,
        FakeToolRegistry(),
        budget=BudgetEscrow(tokens=1000, tool_calls=10),
    )
    agent = Agent(name="a", tenant_id="t1", owner_id="u1", system_prompt="p")

    assert await executor.run_agent(agent, "task", "t1") == "done"
    summary = executor.budget_summary
    assert summary["available_tokens"] == 1000 - 120
    assert summary["open_grants"] == 0

    failing = SwarmAgentExecutor(
        _RecordingChat(error=RuntimeError("provider down")),
        FakeToolRegistry(),
        budget=BudgetEscrow(tokens=1000, tool_calls=10),
    )
    with pytest.raises(RuntimeError):
        await failing.run_agent(agent, "task", "t1")
    assert failing.budget_summary["available_tokens"] == 1000
    assert failing.budget_summary["open_grants"] == 0
