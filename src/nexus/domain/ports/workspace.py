"""Workspace port - isolated, reusable working copies for code execution.

The sandbox port in ``sandbox.py`` runs generated code in a throwaway process.
This port is narrower and repository-shaped: it hands out a working copy of a
git ref, runs explicit commands inside it, and takes it back so a pool can
reuse it. Test runs and code edits then happen off to the side of the
operator's checkout instead of in it.

Implementations live in infrastructure (git worktrees today; containers or
remote runners later).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class WorkspaceSpec:
    """What a working copy is cut from."""

    repo: Path | str
    ref: str = "HEAD"
    label: str = "task"

    def __post_init__(self) -> None:
        object.__setattr__(self, "repo", Path(self.repo))
        if not str(self.ref).strip():
            raise ValueError("ref must not be empty")
        if not str(self.label).strip():
            raise ValueError("label must not be empty")


@dataclass(frozen=True, slots=True)
class WorkspaceLease:
    """A checked-out working copy that must be released back to its owner."""

    lease_id: str
    spec: WorkspaceSpec
    path: Path
    created_at: datetime

    @property
    def label(self) -> str:
        return self.spec.label


@dataclass(frozen=True, slots=True)
class CommandResult:
    """Bounded capture of one command run inside a lease."""

    command: tuple[str, ...]
    exit_code: int
    stdout: str
    stderr: str
    duration_ms: int
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return not self.timed_out and self.exit_code == 0


class WorkspaceError(RuntimeError):
    """The workspace could not be provisioned, used, or released."""


class WorkspaceSandbox(ABC):
    """Provisions isolated working copies and runs commands inside them."""

    @abstractmethod
    async def provision(self, spec: WorkspaceSpec) -> WorkspaceLease:
        """Materialise a fresh working copy of ``spec.ref``."""

    @abstractmethod
    async def run(
        self,
        lease: WorkspaceLease,
        command: Sequence[str],
        *,
        timeout_s: float = 120.0,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        """Run ``command`` inside ``lease`` without a shell.

        ``cwd`` is interpreted relative to the lease root. The process is
        killed when ``timeout_s`` expires and ``timed_out`` is set.
        """

    @abstractmethod
    async def release(self, lease: WorkspaceLease) -> None:
        """Destroy the working copy. Safe to call more than once."""
