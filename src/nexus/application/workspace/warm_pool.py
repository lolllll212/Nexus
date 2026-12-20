"""Bounded warm pool of workspace leases.

Provisioning a git worktree costs real time (checkout, hooks, index write).
A command-per-lease policy pays that cost on every test run; an unbounded
cache of leases pays it once but leaks disk and surprises operators with
leftover worktrees. This pool sits between the two:

* at most ``max_workers`` leases exist at any moment (idle + in use);
* a released lease goes back to an idle deque and is handed to the next
  caller (newest first, so the hottest checkout wins);
* an idle lease older than ``idle_ttl_s`` is destroyed on the next acquire
  instead of being reused;
* once the ceiling is reached, acquisition waits for a release rather than
  provisioning a new copy.

The pool only depends on the domain port, so the same logic will run over
container or remote sandboxes without change.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass

from nexus.domain.ports.workspace import WorkspaceLease, WorkspaceSandbox, WorkspaceSpec


@dataclass(frozen=True, slots=True)
class PoolSnapshot:
    """Point-in-time counters, safe to log or expose as metrics."""

    max_workers: int
    idle: int
    in_use: int
    total: int
    hits: int
    misses: int
    expired: int
    waits: int
    created: int
    closed: bool


class WarmWorkerPool:
    """Bounded, temperature-aware cache of workspace leases."""

    def __init__(
        self,
        sandbox: WorkspaceSandbox,
        spec: WorkspaceSpec,
        *,
        max_workers: int = 2,
        idle_ttl_s: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_workers <= 0:
            raise ValueError("max_workers must be positive")
        if idle_ttl_s < 0:
            raise ValueError("idle_ttl_s must not be negative")
        self._sandbox = sandbox
        self._spec = spec
        self._max_workers = int(max_workers)
        # 0 means "idle leases never expire".
        self._idle_ttl_s = float(idle_ttl_s)
        self._clock = clock

        self._idle: deque[tuple[WorkspaceLease, float]] = deque()
        self._total = 0
        self._in_use = 0
        self._closed = False

        self._hits = 0
        self._misses = 0
        self._expired = 0
        self._waits = 0
        self._created = 0

        self._lock = asyncio.Lock()
        self._available = asyncio.Condition(self._lock)

    # ---- introspection ------------------------------------------------- #

    @property
    def spec(self) -> WorkspaceSpec:
        return self._spec

    @property
    def snapshot(self) -> PoolSnapshot:
        return PoolSnapshot(
            max_workers=self._max_workers,
            idle=len(self._idle),
            in_use=self._in_use,
            total=self._total,
            hits=self._hits,
            misses=self._misses,
            expired=self._expired,
            waits=self._waits,
            created=self._created,
            closed=self._closed,
        )

    # ---- acquisition --------------------------------------------------- #

    async def acquire(self) -> WorkspaceLease:
        """Borrow a lease, provisioning one only when nothing warm is free."""
        while True:
            expired: list[WorkspaceLease] = []
            provision = False
            async with self._available:
                if self._closed:
                    raise RuntimeError("warm pool is closed")
                lease = self._take_idle(expired)
                if lease is None:
                    if self._total < self._max_workers:
                        self._total += 1
                        self._in_use += 1
                        self._misses += 1
                        provision = True
                    else:
                        self._waits += 1

            for stale in expired:
                await self._sandbox.release(stale)

            if lease is not None:
                return lease
            if not provision:
                async with self._available:
                    if self._closed:
                        raise RuntimeError("warm pool is closed")
                    await self._available.wait()
                continue

            try:
                lease = await self._sandbox.provision(self._spec)
            except BaseException:
                async with self._available:
                    self._total -= 1
                    self._in_use -= 1
                    self._available.notify()
                raise
            async with self._available:
                self._created += 1
            return lease

    def _take_idle(self, expired: list[WorkspaceLease]) -> WorkspaceLease | None:
        """Pop the newest live idle lease, discarding expired ones.

        Caller holds the condition lock; releases happen outside it, so the
        expired leases are parked on ``expired`` for the caller to destroy.
        """
        now = self._clock()
        while self._idle:
            lease, released_at = self._idle.pop()
            if self._idle_ttl_s and now - released_at > self._idle_ttl_s:
                expired.append(lease)
                self._total -= 1
                self._expired += 1
                continue
            self._in_use += 1
            self._hits += 1
            return lease
        return None

    # ---- return -------------------------------------------------------- #

    async def release(self, lease: WorkspaceLease) -> None:
        """Return a lease; a closed pool destroys it instead of caching it."""
        destroy = False
        async with self._available:
            self._in_use = max(0, self._in_use - 1)
            if self._closed:
                self._total -= 1
                destroy = True
            else:
                self._idle.append((lease, self._clock()))
            self._available.notify()
        if destroy:
            await self._sandbox.release(lease)

    @asynccontextmanager
    async def lease(self) -> AsyncIterator[WorkspaceLease]:
        """Borrow a lease for the duration of a ``with`` block."""
        worker = await self.acquire()
        try:
            yield worker
        finally:
            await self.release(worker)

    # ---- lifecycle ----------------------------------------------------- #

    async def close(self) -> None:
        """Stop handing out leases and destroy every idle one."""
        async with self._available:
            self._closed = True
            idle = [lease for lease, _ in self._idle]
            self._idle.clear()
            self._total -= len(idle)
            self._available.notify_all()
        for lease in idle:
            await self._sandbox.release(lease)
