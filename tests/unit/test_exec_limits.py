"""Opt-in unlimited tool execution: defaults stay bounded, opt-in lifts caps."""

from __future__ import annotations

from typing import Any

import pytest

from nexus.domain.ports.sandbox import Sandbox
from nexus.infrastructure.adapters.execution.builtin_tools import core_builtin_tools
from nexus.infrastructure.adapters.execution.registry_tool_executor import (
    RegistryBackedToolExecutor,
)
from nexus.infrastructure.adapters.sandbox.docker_sandbox import DockerSandbox
from nexus.infrastructure.adapters.sandbox.limits import (
    byte_limit,
    output_char_limit,
    script_timeout,
    sub_call_limit,
    tool_timeout,
    unlimited_enabled,
    wait_timeout,
)
from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import SubprocessSandbox
from tests.fakes import FakeToolRegistry


@pytest.fixture(autouse=True)
def _unlimited_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NEXUS_TOOL_EXEC_UNLIMITED", raising=False)


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on", "unlimited", " enabled "])
def test_truthy_values_enable_unlimited(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", value)
    assert unlimited_enabled() is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "nope"])
def test_falsy_values_leave_limits_on(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", value)
    assert unlimited_enabled() is False


def test_defaults_keep_every_limit_in_place() -> None:
    assert unlimited_enabled() is False
    assert tool_timeout(None) == 30
    assert tool_timeout(7) == 7
    assert tool_timeout(0) == 0
    assert tool_timeout("bad") == 30
    assert script_timeout(999, 30, 30) == 30
    assert script_timeout(None, 30, 30) == 30
    assert script_timeout(0, 30, 30) == 1
    assert sub_call_limit(20) == 20
    assert output_char_limit(6000) == 6000
    assert byte_limit(4_000_000) == 4_000_000
    assert wait_timeout(30) == 30


def test_unlimited_mode_returns_unbounded_sentinels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    assert tool_timeout(None) == 0
    assert tool_timeout(5) == 0
    assert script_timeout(999, 30, 30) is None
    assert script_timeout(None, 30, 30) is None
    assert sub_call_limit(20) == 2**31 - 1
    assert output_char_limit(6000) is None
    assert byte_limit(4_000_000) is None
    assert wait_timeout(30) is None


def test_docker_base_args_keep_resource_caps_by_default() -> None:
    args = DockerSandbox()._docker_base_args()
    assert "--memory" in args
    assert "--cpus" in args
    assert "--pids-limit" in args
    assert "--network" in args
    assert "--read-only" in args


def test_docker_unlimited_removes_resource_caps_but_not_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    args = DockerSandbox()._docker_base_args()
    assert "--memory" not in args
    assert "--cpus" not in args
    assert "--pids-limit" not in args
    # Security isolation is not part of the opt-in speed switch.
    assert "--network" in args
    assert "--read-only" in args
    assert "--cap-drop" in args
    assert "--security-opt" in args
    assert "--user" in args


async def test_subprocess_sandbox_honours_unlimited_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    sandbox = SubprocessSandbox()
    result = await sandbox.run_code("import time\ntime.sleep(1.1)\nprint('slow-ok')", timeout=1)
    assert "error" not in result
    assert "slow-ok" in result["output"]


class RecordingSandbox(Sandbox):
    def __init__(self) -> None:
        self.timeouts: list[int] = []

    async def run(self, code: str, inputs: dict[str, Any] | None = None, timeout: int = 30) -> dict[str, Any]:
        self.timeouts.append(timeout)
        return {"output": "ok", "duration_ms": 1}

    async def run_code(self, code: str, timeout: int = 30) -> dict[str, Any]:
        self.timeouts.append(timeout)
        return {"output": "ok", "duration_ms": 1}

    async def run_project(
        self,
        files: dict[str, str],
        test_command: str = "python -m pytest -q",
        timeout: int = 120,
    ) -> dict[str, Any]:
        self.timeouts.append(timeout)
        return {"output": "", "duration_ms": 1}


async def _execute_run_python(params: dict[str, Any]) -> list[int]:
    registry = FakeToolRegistry()
    for tool in core_builtin_tools():
        await registry.register(tool)
    sandbox = RecordingSandbox()
    executor = RegistryBackedToolExecutor(registry, sandbox, {})
    await executor.execute("run_python", params)
    return sandbox.timeouts


async def test_executor_forwards_run_python_timeout_by_default() -> None:
    assert await _execute_run_python({"code": "print(1)"}) == [30]
    assert await _execute_run_python({"code": "print(1)", "timeout": 7}) == [7]
    assert await _execute_run_python({"code": "print(1)", "timeout": 0}) == [0]


async def test_executor_passes_unlimited_marker_in_unlimited_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    assert await _execute_run_python({"code": "print(1)", "timeout": 7}) == [0]
    assert await _execute_run_python({"code": "print(1)"}) == [0]
