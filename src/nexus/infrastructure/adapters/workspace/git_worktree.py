"""Git-worktree sandbox adapter - disposable checkouts for agent commands."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from nexus.domain.ports.workspace import (
    CommandResult,
    WorkspaceError,
    WorkspaceLease,
    WorkspaceSandbox,
    WorkspaceSpec,
)

_DEFAULT_CAPTURE_BYTES = 200_000
_TIMEOUT_GRACE_S = 5.0


def _slug(value: str) -> str:
    cleaned = "".join(ch if (ch.isalnum() or ch in "-_") else "-" for ch in value.strip())
    cleaned = "-".join(part for part in cleaned.split("-") if part)
    return (cleaned or "task")[:40]


def _capture(data: bytes, limit: int) -> str:
    """Decode bounded output, keeping the head and tail of oversized streams."""
    if limit <= 0 or len(data) <= limit:
        return data.decode("utf-8", errors="replace")
    half = max(1, limit // 2)
    head = data[:half].decode("utf-8", errors="replace")
    tail = data[-half:].decode("utf-8", errors="replace")
    return f"{head}\n... [{len(data) - 2 * half} bytes truncated] ...\n{tail}"


class GitWorktreeSandbox(WorkspaceSandbox):
    """Provisions ``git worktree`` checkouts and runs commands inside them.

    Commands are executed without a shell: every element of ``command`` is a
    literal argv entry, so metacharacters carry no meaning. A command that
    outlives its timeout has its process tree killed and is reported as
    ``timed_out`` rather than blocking the caller.
    """

    def __init__(
        self,
        root_dir: str | Path,
        *,
        git_bin: str = "git",
        max_output_bytes: int = _DEFAULT_CAPTURE_BYTES,
        git_timeout_s: float = 120.0,
    ) -> None:
        if max_output_bytes < 0:
            raise ValueError("max_output_bytes must not be negative")
        if git_timeout_s <= 0:
            raise ValueError("git_timeout_s must be positive")
        self._root = Path(root_dir).expanduser()
        self._git_bin = git_bin
        self._max_output_bytes = int(max_output_bytes)
        self._git_timeout_s = float(git_timeout_s)

    @property
    def root_dir(self) -> Path:
        return self._root

    # ---- WorkspaceSandbox ---------------------------------------------- #

    async def provision(self, spec: WorkspaceSpec) -> WorkspaceLease:
        repo = Path(spec.repo).expanduser().resolve()
        if not (repo / ".git").exists():
            raise WorkspaceError(f"{repo} is not a git repository")
        self._root.mkdir(parents=True, exist_ok=True)
        name = f"{_slug(spec.label)}-{uuid.uuid4().hex[:8]}"
        path = self._root / name
        result = await self._exec(
            repo,
            [self._git_bin, "worktree", "add", "--detach", str(path), spec.ref],
            timeout_s=self._git_timeout_s,
        )
        if not result.ok:
            shutil.rmtree(path, ignore_errors=True)
            detail = result.stderr.strip() or result.stdout.strip() or "unknown git error"
            raise WorkspaceError(f"could not provision a worktree at {spec.ref}: {detail}")
        return WorkspaceLease(
            lease_id=name,
            spec=spec,
            path=path,
            created_at=datetime.now(UTC),
        )

    async def run(
        self,
        lease: WorkspaceLease,
        command: Sequence[str],
        *,
        timeout_s: float = 120.0,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        argv = [str(part) for part in command]
        if not argv:
            raise ValueError("command must not be empty")
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        workdir = lease.path / cwd if cwd else lease.path
        if not workdir.is_dir():
            raise WorkspaceError(f"{workdir} is not a directory in lease {lease.lease_id}")
        merged_env = dict(os.environ)
        if env:
            merged_env.update({str(key): str(value) for key, value in env.items()})
        return await self._exec(workdir, argv, timeout_s=timeout_s, env=merged_env)

    async def release(self, lease: WorkspaceLease) -> None:
        repo = Path(lease.spec.repo).expanduser().resolve()
        if (repo / ".git").exists() and lease.path.exists():
            removed = await self._exec(
                repo,
                [self._git_bin, "worktree", "remove", "--force", str(lease.path)],
                timeout_s=self._git_timeout_s,
            )
            if not removed.ok or lease.path.exists():
                shutil.rmtree(lease.path, ignore_errors=True)
        elif lease.path.exists():
            shutil.rmtree(lease.path, ignore_errors=True)
        if (repo / ".git").exists():
            # Prune bookkeeping for worktrees we removed by hand.
            await self._exec(
                repo,
                [self._git_bin, "worktree", "prune"],
                timeout_s=self._git_timeout_s,
            )

    # ---- process plumbing ---------------------------------------------- #

    async def _exec(
        self,
        cwd: Path,
        argv: Sequence[str],
        *,
        timeout_s: float,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        started = time.monotonic()
        kwargs: dict[str, object] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        try:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                cwd=str(cwd),
                env=dict(env) if env is not None else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                **kwargs,  # type: ignore[arg-type]
            )
        except (OSError, ValueError) as exc:
            raise WorkspaceError(f"could not start {argv[0]}: {exc}") from exc

        communicate = asyncio.ensure_future(proc.communicate())
        timed_out = False
        try:
            done, _ = await asyncio.wait({communicate}, timeout=timeout_s)
        except asyncio.CancelledError:
            await self._terminate(proc, communicate)
            raise
        if done:
            stdout, stderr = communicate.result()
        else:
            timed_out = True
            await self._terminate(proc, communicate)
            try:
                stdout, stderr = await asyncio.wait_for(asyncio.shield(communicate), timeout=_TIMEOUT_GRACE_S)
            except (TimeoutError, asyncio.CancelledError):
                communicate.cancel()
                stdout, stderr = b"", b""

        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        return CommandResult(
            command=tuple(argv),
            exit_code=-1 if proc.returncode is None else int(proc.returncode),
            stdout=_capture(stdout, self._max_output_bytes),
            stderr=_capture(stderr, self._max_output_bytes),
            duration_ms=duration_ms,
            timed_out=timed_out,
        )

    async def _terminate(
        self, proc: asyncio.subprocess.Process, communicate: "asyncio.Future[tuple[bytes, bytes]]"
    ) -> None:
        if proc.returncode is not None:
            return
        if sys.platform == "win32":
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/F",
                "/T",
                "/PID",
                str(proc.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await killer.wait()
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
        try:
            await asyncio.wait_for(proc.wait(), timeout=_TIMEOUT_GRACE_S)
        except TimeoutError:
            proc.kill()
            try:
                await asyncio.wait_for(proc.wait(), timeout=_TIMEOUT_GRACE_S)
            except TimeoutError:
                communicate.cancel()
