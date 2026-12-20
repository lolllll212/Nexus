"""Warm workspace pool and git-worktree sandbox tests.

The pool tests use a fake sandbox so reuse, bounds and TTL are deterministic
and instant. The adapter tests build a real temporary git repository, so they
exercise the actual ``git worktree`` plumbing that production uses.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from nexus.application.workspace.warm_pool import WarmWorkerPool
from nexus.domain.ports.workspace import (
    CommandResult,
    WorkspaceError,
    WorkspaceLease,
    WorkspaceSandbox,
    WorkspaceSpec,
)
from nexus.infrastructure.adapters.workspace.git_worktree import GitWorktreeSandbox

SAFE_LABEL = "task"


class FakeSandbox(WorkspaceSandbox):
    """In-memory sandbox with per-call bookkeeping and optional failures."""

    def __init__(self) -> None:
        self.provisioned = 0
        self.released: list[str] = []
        self.runs: list[tuple[str, tuple[str, ...]]] = []
        self.fail_next_provision = False
        self._live: set[str] = set()

    async def provision(self, spec: WorkspaceSpec) -> WorkspaceLease:
        if self.fail_next_provision:
            self.fail_next_provision = False
            raise WorkspaceError("provision failed")
        self.provisioned += 1
        lease_id = f"lease-{self.provisioned}"
        self._live.add(lease_id)
        return WorkspaceLease(
            lease_id=lease_id,
            spec=spec,
            path=Path("/fake") / lease_id,
            created_at=datetime.now(UTC),
        )

    async def run(
        self,
        lease: WorkspaceLease,
        command,
        *,
        timeout_s: float = 120.0,
        cwd: str | None = None,
        env=None,
    ) -> CommandResult:
        argv = tuple(str(part) for part in command)
        self.runs.append((lease.lease_id, argv))
        return CommandResult(command=argv, exit_code=0, stdout="", stderr="", duration_ms=0)

    async def release(self, lease: WorkspaceLease) -> None:
        if lease.lease_id in self._live:
            self._live.discard(lease.lease_id)
        self.released.append(lease.lease_id)


def _spec() -> WorkspaceSpec:
    return WorkspaceSpec(repo=Path("/fake/repo"), ref="HEAD", label=SAFE_LABEL)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


# ---- pool -------------------------------------------------------------- #


async def test_pool_reuses_a_released_lease():
    sandbox = FakeSandbox()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=2)

    first = await pool.acquire()
    await pool.release(first)
    second = await pool.acquire()

    assert second.lease_id == first.lease_id
    assert sandbox.provisioned == 1
    assert sandbox.released == []
    snapshot = pool.snapshot
    assert (snapshot.hits, snapshot.misses, snapshot.created) == (1, 1, 1)
    await pool.close()


async def test_pool_caps_leases_and_waits_for_a_release():
    sandbox = FakeSandbox()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=1)

    held = await pool.acquire()
    waiter = asyncio.create_task(pool.acquire())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert not waiter.done()

    await pool.release(held)
    second = await asyncio.wait_for(waiter, timeout=2)

    assert second.lease_id == held.lease_id
    assert sandbox.provisioned == 1
    assert pool.snapshot.waits >= 1
    await pool.close()


async def test_expired_idle_lease_is_destroyed_not_reused():
    sandbox = FakeSandbox()
    clock = Clock()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=1, idle_ttl_s=10, clock=clock)

    first = await pool.acquire()
    await pool.release(first)
    clock.advance(11)

    second = await pool.acquire()

    assert second.lease_id != first.lease_id
    assert sandbox.provisioned == 2
    assert sandbox.released == [first.lease_id]
    assert pool.snapshot.expired == 1
    await pool.close()


async def test_lease_context_manager_returns_the_worker():
    sandbox = FakeSandbox()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=1)

    async with pool.lease() as lease:
        assert pool.snapshot.in_use == 1
        assert lease.label == SAFE_LABEL

    snapshot = pool.snapshot
    assert snapshot.in_use == 0
    assert snapshot.idle == 1
    await pool.close()


async def test_close_destroys_idle_leases_and_refuses_new_work():
    sandbox = FakeSandbox()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=1)

    lease = await pool.acquire()
    await pool.release(lease)
    await pool.close()

    assert sandbox.released == [lease.lease_id]
    assert pool.snapshot.closed
    with pytest.raises(RuntimeError):
        await pool.acquire()


async def test_provision_failure_frees_the_reserved_slot():
    sandbox = FakeSandbox()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=1)

    sandbox.fail_next_provision = True
    with pytest.raises(WorkspaceError):
        await pool.acquire()
    assert pool.snapshot.total == 0
    assert pool.snapshot.in_use == 0

    lease = await pool.acquire()
    assert lease.lease_id == "lease-1"
    await pool.release(lease)
    await pool.close()


async def test_parallel_borrowers_never_exceed_the_ceiling():
    sandbox = FakeSandbox()
    pool = WarmWorkerPool(sandbox, _spec(), max_workers=2)

    async def job() -> None:
        async with pool.lease():
            await asyncio.sleep(0.01)

    await asyncio.gather(*(job() for _ in range(4)))

    assert sandbox.provisioned <= 2
    assert pool.snapshot.in_use == 0
    await pool.close()


def test_constructor_rejects_impossible_limits():
    sandbox = FakeSandbox()
    with pytest.raises(ValueError):
        WarmWorkerPool(sandbox, _spec(), max_workers=0)
    with pytest.raises(ValueError):
        WarmWorkerPool(sandbox, _spec(), idle_ttl_s=-1)


# ---- git worktree adapter ---------------------------------------------- #

GIT = shutil.which("git")
requires_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "tests@nexus.local")
    _git(path, "config", "user.name", "Nexus Tests")
    (path / "hello.txt").write_text("hello", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "initial")
    return path


@requires_git
async def test_worktree_checkout_is_isolated_from_the_repo(repo: Path, tmp_path: Path):
    sandbox = GitWorktreeSandbox(tmp_path / "worktrees")
    lease = await sandbox.provision(WorkspaceSpec(repo=repo, label=SAFE_LABEL))

    assert lease.path.is_dir()
    assert (lease.path / "hello.txt").read_text(encoding="utf-8") == "hello"

    (lease.path / "scratch.txt").write_text("only here", encoding="utf-8")
    assert not (repo / "scratch.txt").exists()

    await sandbox.release(lease)
    assert not lease.path.exists()


@requires_git
async def test_worktree_run_reports_exit_code_and_streams(repo: Path, tmp_path: Path):
    sandbox = GitWorktreeSandbox(tmp_path / "worktrees")
    lease = await sandbox.provision(WorkspaceSpec(repo=repo, label=SAFE_LABEL))

    ok = await sandbox.run(lease, ["git", "rev-parse", "--short", "HEAD"], timeout_s=30)
    assert ok.ok
    assert ok.stdout.strip()
    assert ok.duration_ms >= 0

    failed = await sandbox.run(lease, [sys.executable, "-c", "import sys; sys.exit(3)"])
    assert not failed.ok
    assert failed.exit_code == 3
    assert not failed.timed_out

    await sandbox.release(lease)


@requires_git
async def test_worktree_run_kills_a_command_that_overruns(repo: Path, tmp_path: Path):
    sandbox = GitWorktreeSandbox(tmp_path / "worktrees")
    lease = await sandbox.provision(WorkspaceSpec(repo=repo, label=SAFE_LABEL))

    result = await sandbox.run(
        lease,
        [sys.executable, "-c", "import time; time.sleep(30)"],
        timeout_s=1,
    )
    assert result.timed_out
    assert result.duration_ms < 30_000

    await sandbox.release(lease)


@requires_git
async def test_worktree_release_prunes_git_bookkeeping(repo: Path, tmp_path: Path):
    sandbox = GitWorktreeSandbox(tmp_path / "worktrees")
    lease = await sandbox.provision(WorkspaceSpec(repo=repo, label=SAFE_LABEL))

    await sandbox.release(lease)
    await sandbox.release(lease)  # idempotent

    listed = [line for line in _git(repo, "worktree", "list").splitlines() if line.strip()]
    assert len(listed) == 1


@requires_git
async def test_worktree_provision_rejects_a_non_repository(tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    sandbox = GitWorktreeSandbox(tmp_path / "worktrees")

    with pytest.raises(WorkspaceError):
        await sandbox.provision(WorkspaceSpec(repo=plain, label=SAFE_LABEL))


@requires_git
async def test_worktree_run_rejects_an_empty_command(repo: Path, tmp_path: Path):
    sandbox = GitWorktreeSandbox(tmp_path / "worktrees")
    lease = await sandbox.provision(WorkspaceSpec(repo=repo, label=SAFE_LABEL))
    try:
        with pytest.raises(ValueError):
            await sandbox.run(lease, [])
    finally:
        await sandbox.release(lease)
