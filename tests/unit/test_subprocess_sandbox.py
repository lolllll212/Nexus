"""The subprocess sandbox must run code where the agent's files are.

`run_python` is the tool the agent reaches for first when it wants to check
its own work. When it ran in a temporary directory, every project-relative
path was invisible: `python -m pytest data/stm-demo/test_money.py -q` reported
"no tests ran", which reads exactly like a broken test suite and sends the
agent (and the user) hunting for a bug that is not there.
"""

from __future__ import annotations

import pytest

from nexus.infrastructure.adapters.sandbox.subprocess_sandbox import SubprocessSandbox


@pytest.mark.asyncio
async def test_run_code_executes_in_the_workspace_root(tmp_path, monkeypatch):
    """A file next to the project is visible to the executed code."""
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    (tmp_path / "marker.txt").write_text("workspace-visible", encoding="utf-8")

    sandbox = SubprocessSandbox()
    result = await sandbox.run_code("from pathlib import Path\nprint(Path('marker.txt').read_text())\n")

    assert "workspace-visible" in str(result.get("output", ""))


@pytest.mark.asyncio
async def test_run_code_runs_the_project_tests_from_the_workspace(tmp_path, monkeypatch):
    """The point of the fix: the project's own test command works."""
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path))
    (tmp_path / "test_sample.py").write_text("def test_ok():\n    assert 1 + 1 == 2\n", encoding="utf-8")

    sandbox = SubprocessSandbox()
    result = await sandbox.run_code(
        "import subprocess, sys\n"
        "proc = subprocess.run([sys.executable, '-m', 'pytest', 'test_sample.py', '-q'], "
        "capture_output=True, text=True)\n"
        "print(proc.stdout)\n"
    )

    assert "1 passed" in str(result.get("output", ""))


@pytest.mark.asyncio
async def test_run_code_falls_back_to_the_temp_dir_when_the_root_is_missing(tmp_path, monkeypatch):
    """A stale NEXUS_WORKSPACE_ROOT must not break the tool."""
    monkeypatch.setenv("NEXUS_WORKSPACE_ROOT", str(tmp_path / "does-not-exist"))

    sandbox = SubprocessSandbox()
    result = await sandbox.run_code("print('still runs')\n")

    assert "still runs" in str(result.get("output", ""))
