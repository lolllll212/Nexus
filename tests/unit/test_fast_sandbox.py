"""FastSandbox: warm-worker Rust daemon protocol, limits, and fallback."""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from pathlib import Path

import pytest

from nexus.infrastructure.adapters.sandbox.fast_sandbox import (
    FastSandbox,
    default_binary_path,
)
from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import SubprocessSandbox

requires_binary = pytest.mark.skipif(
    not FastSandbox.available(), reason="native nexus-fast-exec binary not built"
)


@pytest.fixture(autouse=True)
def _clean_fast_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "NEXUS_TOOL_EXEC_UNLIMITED",
        "NEXUS_FAST_EXEC_BIN",
        "NEXUS_FAST_EXEC_WORKERS",
        "NEXUS_FAST_EXEC_TIMEOUT",
        "NEXUS_FAST_EXEC_START_TIMEOUT",
    ):
        monkeypatch.delenv(key, raising=False)


def test_binary_is_absent_when_override_points_nowhere(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NEXUS_FAST_EXEC_BIN", str(tmp_path / "missing-nexus-fast-exec"))
    assert FastSandbox.available() is False


def test_default_binary_path_uses_the_native_build_directory() -> None:
    path = default_binary_path()
    assert path.parent.name == "bin"
    assert "native" in path.parts


def test_container_selects_fast_sandbox_when_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if not FastSandbox.available():
        pytest.skip("native nexus-fast-exec binary not built")
    from nexus.infrastructure.di.container import Config, Container

    monkeypatch.setenv("NEXUS_SANDBOX_BACKEND", "fast")
    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "memory")
    container = Container(Config())
    assert isinstance(container.sandbox, FastSandbox)


def test_container_falls_back_when_fast_binary_is_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    from nexus.infrastructure.di.container import Config, Container

    monkeypatch.setenv("NEXUS_SANDBOX_BACKEND", "fast")
    monkeypatch.setenv("NEXUS_FAST_EXEC_BIN", str(tmp_path / "missing-fast-exec"))
    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "memory")
    with caplog.at_level(logging.WARNING):
        container = Container(Config())
    assert isinstance(container.sandbox, SubprocessSandbox)
    assert any("native fast exec binary" in record.message for record in caplog.records)


async def test_missing_binary_falls_back_to_subprocess(tmp_path: Path) -> None:
    sandbox = FastSandbox(binary=tmp_path / "missing-fast-exec")
    result = await sandbox.run_code("print(6 * 7)")
    assert "error" not in result
    assert "42" in result["output"]
    assert isinstance(sandbox._subprocess_fallback(), SubprocessSandbox)


async def test_missing_worker_script_falls_back_to_subprocess(tmp_path: Path) -> None:
    sandbox = FastSandbox(worker_script=tmp_path / "missing-worker.py")
    result = await sandbox.run_code("print('fallback-ok')")
    assert "error" not in result
    assert "fallback-ok" in result["output"]


@requires_binary
async def test_run_code_reuses_warm_workers() -> None:
    sandbox = FastSandbox(workers=2)
    try:
        first = await sandbox.run_code("print(1 + 1)")
        second = await sandbox.run_code("print(2 + 2)")
    finally:
        await sandbox.aclose()
    assert first["output"].strip() == "2"
    assert second["output"].strip() == "4"
    assert "error" not in first
    assert "error" not in second


@requires_binary
async def test_run_code_executes_in_the_configured_workspace_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    (tmp_path / "marker.txt").write_text("workspace-visible", encoding="utf-8")
    sandbox = FastSandbox(workers=1)
    try:
        result = await sandbox.run_code("from pathlib import Path\nprint(Path('marker.txt').read_text())")
    finally:
        await sandbox.aclose()
    assert "error" not in result
    assert "workspace-visible" in result["output"]


@requires_binary
async def test_run_solve_returns_structured_result() -> None:
    sandbox = FastSandbox(workers=1)
    try:
        result = await sandbox.run(
            'def solve(data):\n    return {"sum": data["a"] + data["b"]}',
            {"a": 2, "b": 3},
            timeout=5,
        )
    finally:
        await sandbox.aclose()
    assert result["ok"] is True
    assert result["result"] == {"sum": 5}


@requires_binary
async def test_parallel_calls_use_the_worker_pool() -> None:
    sandbox = FastSandbox(workers=2)
    try:
        results = await asyncio.gather(*(sandbox.run_code(f"print({index})") for index in range(6)))
    finally:
        await sandbox.aclose()
    assert [item["output"].strip() for item in results] == [str(i) for i in range(6)]
    assert all("error" not in item for item in results)


@requires_binary
async def test_timeout_kills_hung_worker_and_the_pool_recovers() -> None:
    sandbox = FastSandbox(workers=1)
    try:
        started = time.monotonic()
        result = await sandbox.run_code("import time\ntime.sleep(10)\nprint('late')", timeout=1)
        elapsed = time.monotonic() - started
        assert "sandbox timeout" in result["error"]
        assert elapsed < 5
        recovered = await sandbox.run_code("print('alive')")
    finally:
        await sandbox.aclose()
    assert "error" not in recovered
    assert recovered["output"].strip() == "alive"


@requires_binary
async def test_unlimited_mode_ignores_the_wall_clock_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NEXUS_TOOL_EXEC_UNLIMITED", "1")
    sandbox = FastSandbox(workers=1, timeout=1)
    try:
        result = await sandbox.run_code("import time\ntime.sleep(1.3)\nprint('slow-ok')", timeout=1)
    finally:
        await sandbox.aclose()
    assert "error" not in result
    assert result["output"].strip() == "slow-ok"


@requires_binary
async def test_worker_crash_is_reported_and_replaced() -> None:
    sandbox = FastSandbox(workers=1)
    try:
        crashed = await sandbox.run_code("import os\nos._exit(3)")
        recovered = await sandbox.run_code("print('back')")
    finally:
        await sandbox.aclose()
    assert "worker exited unexpectedly" in crashed["error"]
    assert "error" not in recovered
    assert recovered["output"].strip() == "back"


@requires_binary
async def test_run_project_executes_the_test_command() -> None:
    sandbox = FastSandbox(workers=1)
    try:
        command = f'"{sys.executable}" -c "print(6 * 7)"'
        result = await sandbox.run_project({"hello.txt": "hi"}, test_command=command, timeout=20)
    finally:
        await sandbox.aclose()
    assert result["returncode"] == 0
    assert "42" in result["output"]
