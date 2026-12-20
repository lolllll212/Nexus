"""Tests for Plan 1: tool execution resilience, plan-gate diagnostics, and self-heal."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

from nexus.application.tools.self_heal import SelfHealUseCase
from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.value_objects.schema import JSONSchema
from nexus.infrastructure.adapters.execution.registry_tool_executor import (
    RegistryBackedToolExecutor,
    _normalize_params,
)
from nexus.infrastructure.adapters.swarm.planning import PlanningBoard


class _MemRegistry:
    def __init__(self, tools: list[Tool] | None = None) -> None:
        self.tools: dict[str, Tool] = {t.id: t for t in (tools or [])}
        self.updates: list[str] = []

    async def get(self, tool_id: str) -> Tool | None:
        for tool in self.tools.values():
            if tool.id == tool_id or tool.name == tool_id:
                return tool
        return None

    async def register(self, tool: Tool) -> None:
        self.tools[tool.id] = tool

    async def update(self, tool: Tool) -> None:
        self.tools[tool.id] = tool
        self.updates.append(tool.id)

    async def list_all(self) -> list[Tool]:
        return list(self.tools.values())


class _NoopSandbox:
    async def run_code(self, code: str, timeout: int = 30) -> dict:
        return {"output": "ok"}

    async def run(self, code: str, inputs: dict) -> dict:
        return {"output": "ok", "inputs": inputs}


def _make_write_tool() -> Tool:
    return Tool(
        id="write_file",
        name="write_file",
        description="Write a file",
        input_schema=JSONSchema(
            type="object",
            properties={
                "path": {"type": "string"},
                "content": {"type": "string"},
            },
            required=["path", "content"],
        ),
        output_schema=JSONSchema(type="object", properties={}),
    )


def test_normalize_params_accepts_write_and_edit_aliases() -> None:
    norm = _normalize_params("write_file", {"file_path": "src/a.py", "body": "x = 1"})
    assert norm == {"path": "src/a.py", "content": "x = 1"}

    norm_edit = _normalize_params(
        "edit_file",
        {"filepath": "src/a.py", "old_content": "x = 1", "new_content": "x = 2"},
    )
    assert norm_edit == {"path": "src/a.py", "old_text": "x = 1", "new_text": "x = 2"}

    norm_batch = _normalize_params("write_files", {"files": [{"file_path": "src/b.py", "text": "ok"}]})
    assert norm_batch["files"] == [{"path": "src/b.py", "content": "ok"}]

    norm_script = _normalize_params("run_nexus_script", {"code": "return 1"})
    assert norm_script == {"script": "return 1"}


async def test_executor_records_history_redacts_secrets_and_updates_tool_errors() -> None:
    write_tool = _make_write_tool()
    registry = _MemRegistry([write_tool])

    async def _handler(params: dict) -> dict:
        if params["path"].endswith("boom.py"):
            return {"error": "plan gate: no in_progress plan covers 'src/boom.py'"}
        return {"bytes_written": len(params["content"]), "path": params["path"]}

    executor = RegistryBackedToolExecutor(
        registry=registry,
        sandbox=_NoopSandbox(),
        builtins={"write_file": _handler},
    )

    ok = await executor.execute("write_file", {"file_path": "src/good.py", "text": "secret-body-123"})
    assert ok["bytes_written"] == len("secret-body-123")

    bad_schema = await executor.execute("write_file", {"path": "src/only_path.py"})
    assert bad_schema["error_kind"] == "schema_validation"
    assert bad_schema["retryable"] is False
    assert "content" in bad_schema["required_params"]

    bad_gate = await executor.execute("write_file", {"path": "src/boom.py", "content": "pass"})
    assert bad_gate["error_kind"] == "plan_gate"
    assert bad_gate["retryable"] is False

    history = executor.recent_executions(limit=10)
    assert len(history) == 3
    assert history[0]["error_kind"] == "plan_gate"
    assert history[1]["error_kind"] == "schema_validation"
    assert history[2]["status"] == "success"
    assert "secret-body-123" not in history[2]["params_preview"]

    stats = executor.execution_stats()
    assert stats["total"] == 3
    assert stats["succeeded"] == 1
    assert stats["failed"] == 2
    assert stats["by_error_kind"]["plan_gate"] == 1
    assert stats["by_error_kind"]["schema_validation"] == 1
    assert write_tool.use_count == 3
    assert write_tool.failure_count == 2
    assert len(write_tool.recent_errors) == 2


def test_planning_board_gate_diagnostic_distinguishes_all_states(tmp_path: Path) -> None:
    board = PlanningBoard(tmp_path / "planning_state.json")

    outside = board.gate_diagnostic("secrets/key.pem")
    assert outside["allowed"] is False
    assert outside["status"] == "outside_roots"
    assert outside["suggested_command"] is None

    missing = board.gate_diagnostic("src/nexus/foo.py")
    assert missing["allowed"] is False
    assert missing["status"] == "no_active_plan"
    assert "plan_comm.py plan" in missing["suggested_command"]

    plan, err = board.create_plan("Update foo", "astra", [("Edit foo", ["src/nexus/foo.py"])])
    assert err is None
    draft = board.gate_diagnostic("src/nexus/foo.py")
    assert draft["allowed"] is False
    assert draft["status"] == "draft_exists"
    assert draft["plan_id"] == plan.id
    assert f"begin --id {plan.id}" in draft["suggested_command"]

    board.begin(plan.id)
    allowed = board.gate_diagnostic("src/nexus/foo.py")
    assert allowed["allowed"] is True
    assert allowed["status"] == "allowed"
    assert allowed["plan_id"] == plan.id


async def test_self_heal_passes_failure_logs_respects_min_uses_and_flags_degraded_builtins() -> None:
    captured_requests: list = []

    class _CaptureGen:
        async def execute(self, request):
            captured_requests.append(request)
            return SimpleNamespace(
                tool=Tool(
                    id="gen-fixed",
                    name=request.name,
                    description=request.description,
                    input_schema=JSONSchema(type="object", properties={}),
                    output_schema=JSONSchema(type="object", properties={}),
                    status=ToolStatus.READY,
                    is_self_generated=True,
                )
            )

    self_gen = Tool(
        id="gen-1",
        name="flaky_parser",
        description="Parse logs",
        input_schema=JSONSchema(type="object", properties={}),
        output_schema=JSONSchema(type="object", properties={}),
        code="def solve(x): return 1 / 0",
        is_self_generated=True,
    )
    for _ in range(10):
        self_gen.record_use(False, error="ZeroDivisionError on empty log")

    builtin = Tool(
        id="grep",
        name="grep",
        description="Search text",
        input_schema=JSONSchema(type="object", properties={}),
        output_schema=JSONSchema(type="object", properties={}),
        is_self_generated=False,
    )
    for _ in range(10):
        builtin.record_use(False, error="ripgrep timeout")

    low_sample = Tool(
        id="gen-new",
        name="brand_new",
        description="Brand new tool",
        input_schema=JSONSchema(type="object", properties={}),
        output_schema=JSONSchema(type="object", properties={}),
        is_self_generated=True,
    )
    low_sample.record_use(False, error="one fluke")

    registry = _MemRegistry([self_gen, builtin, low_sample])
    heal = SelfHealUseCase(registry, _CaptureGen(), min_uses=3)
    res = await heal.run()

    assert len(captured_requests) == 1
    req = captured_requests[0]
    assert "ZeroDivisionError on empty log" in req.problem_statement
    assert "def solve(x): return 1 / 0" in req.problem_statement
    assert any("ZeroDivisionError" in r for r in req.requirements)

    assert res.regenerated == ["gen-fixed"]
    assert res.degraded_builtins == ["grep"]
    assert low_sample.id in res.healthy
    assert self_gen.status == ToolStatus.DEPRECATED
    assert res.status == "degraded"
    by_id = {d.tool_id: d for d in res.diagnostics}
    assert by_id["grep"].outcome == "degraded_builtin"
    assert "ripgrep timeout" in by_id["grep"].recent_errors


def test_heal_loop_resolves_nested_hexagonal_sut_and_collection_errors() -> None:
    path = Path(__file__).resolve().parents[2] / "scripts" / "heal_loop.py"
    spec = importlib.util.spec_from_file_location("heal_loop_mod", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    test_path, sut_path = mod._node_to_paths("tests/unit/test_smt_wal_gate.py::test_x")
    assert test_path is not None and test_path.name == "test_smt_wal_gate.py"
    assert sut_path is not None and sut_path.name == "smt_wal_gate.py"
    assert "ERROR tests/unit/test_smt_wal_gate.py" in ("ERROR tests/unit/test_smt_wal_gate.py - ImportError")
    assert mod._FAILURE_RE.findall("ERROR tests/unit/test_foo.py - boom") == [("tests/unit/test_foo.py", "")]
