"""
SubconsciousCoordinator - the bridge between the two loops.

Wires the subcortex to the event bus. When the cortex publishes a
USER_MESSAGE event, the coordinator asynchronously dispatches synthesis
work to the background. It also owns the dreaming schedule and the
autonomous goal formation cycle with budget share enforcement.

This is the application-level orchestration that keeps the conscious loop
zero-blocking: everything here runs on the subcortex side.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from nexus.application.autonomy.goal_generator import AutonomousGoalCycleUseCase
from nexus.application.subcortex.amygdala import AmygdalaUseCase
from nexus.application.subcortex.basal_ganglia import BasalGangliaUseCase
from nexus.application.subcortex.dreaming.dream_session import DreamSessionUseCase
from nexus.application.subcortex.pattern_detection import PatternDetectionUseCase
from nexus.application.subcortex.synthesis import EntitySynthesisUseCase
from nexus.application.subcortex.thalamus import ThalamicGatingUseCase
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.entities.goal import CycleRecord, GoalOrigin
from nexus.domain.ports.goal_repository import GoalRepository
from nexus.domain.value_objects.clock import utc_now


@dataclass
class CycleState:
    """Tracks autonomous cycle execution state."""

    last_pattern_cycle: float = 0.0
    last_dream_cycle: float = 0.0
    last_synthesis_cycle: float = 0.0
    cycles_run: int = 0
    goals_created: int = 0
    goals_rejected: int = 0


class SubconsciousCoordinator:
    """Subscribes to cortex events and schedules subcortex work."""

    def __init__(
        self,
        event_bus: EventBus,
        entity_synthesis: EntitySynthesisUseCase,
        pattern_detection: PatternDetectionUseCase,
        dream_session: DreamSessionUseCase,
        autonomous_goal_cycle: AutonomousGoalCycleUseCase | None = None,
        goal_repo: GoalRepository | None = None,
        autonomy_budget_share_pct: int = 10,
        dream_hour: int = 3,
        pattern_interval_seconds: int = 1800,
        thalamus: ThalamicGatingUseCase | None = None,
        basal_ganglia: BasalGangliaUseCase | None = None,
        amygdala: AmygdalaUseCase | None = None,
        cycle_store=None,  # Persistent store for cycle records (idempotency)
    ) -> None:
        self._event_bus = event_bus
        self._synthesis = entity_synthesis
        self._patterns = pattern_detection
        self._dream = dream_session
        self._autonomous_goals = autonomous_goal_cycle
        self._goal_repo = goal_repo
        self._autonomy_budget_share_pct = autonomy_budget_share_pct
        self._dream_hour = dream_hour
        self._pattern_interval = pattern_interval_seconds
        self._thalamus = thalamus
        self._basal_ganglia = basal_ganglia
        self._amygdala = amygdala
        self._cycle_store = cycle_store
        self._running = False
        self._background_tasks: list = []
        self._pending: set[asyncio.Task] = set()
        self._drain_timeout = 5.0
        self._cycle_state = CycleState()

    async def start(self) -> None:
        """Register event handlers and start the background scheduler.
        Also runs missed-cycle catch-up for autonomous goals.
        """
        self._running = True
        await self._event_bus.subscribe(EventTopic.USER_MESSAGE, self._on_user_message)
        if self._thalamus is not None:
            await self._event_bus.subscribe(EventTopic.USER_MESSAGE, self._on_thalamic_gate)
        if self._amygdala is not None:
            await self._event_bus.subscribe(EventTopic.MEMORY_STORED, self._on_valence_tag)
        if self._basal_ganglia is not None:
            await self._event_bus.subscribe(EventTopic.TOOL_USED, self._on_reward)

        # Missed-cycle catch-up: reconcile autonomous cycles on boot
        if self._autonomous_goals is not None and self._goal_repo is not None:
            await self._reconcile_missed_cycles()

        self._background_tasks.append(asyncio.create_task(self._pattern_loop()))
        self._background_tasks.append(asyncio.create_task(self._dream_loop()))

    async def stop(self, drain_timeout: float | None = None) -> None:
        """Graceful shutdown: stop the loops, then drain in-flight work.

        Fire-and-forget synthesis tasks get `drain_timeout` seconds to finish
        before being cancelled, so a SIGTERM doesn't orphan background work.
        """
        self._running = False
        for task in self._background_tasks:
            task.cancel()
        await asyncio.gather(*self._background_tasks, return_exceptions=True)
        self._background_tasks.clear()

        timeout = self._drain_timeout if drain_timeout is None else drain_timeout
        if self._pending:
            _, still_pending = await asyncio.wait(self._pending, timeout=timeout)
            for task in still_pending:
                task.cancel()
            if still_pending:
                await asyncio.gather(*still_pending, return_exceptions=True)
            self._pending.clear()

    # ------------------------------------------------------------------ #

    async def _on_user_message(self, event: Event) -> None:
        """A new message from the cortex - start background analysis. Never blocks."""
        if not self._running:
            return
        # Fire and forget - the cortex must not wait for us - but track the
        # task so stop() can drain it instead of orphaning it mid-flight.
        task = asyncio.create_task(self._synthesis.synthesize(event.payload))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def _on_thalamic_gate(self, event: Event) -> None:
        if not self._running or self._thalamus is None:
            return
        payload = event.payload
        await self._thalamus.gate(
            message=payload.get("message", ""),
            priority=float(payload.get("priority", 0.0)),
            emotional_arousal=float(payload.get("emotional_state", {}).get("arousal", 0.0)),
        )

    async def _on_valence_tag(self, event: Event) -> None:
        if not self._running or self._amygdala is None:
            return
        payload = event.payload
        pattern = payload.get("content") or str(payload.get("memory_id", ""))
        await self._amygdala.tag(pattern)

    async def _on_reward(self, event: Event) -> None:
        if not self._running or self._basal_ganglia is None:
            return
        await self._basal_ganglia.update_from_event(event)

    async def _pattern_loop(self) -> None:
        """Periodically mine patterns from accumulated memory, then spawn autonomous goals."""
        while self._running:
            try:
                await self._patterns.run(limit=100)
                # After pattern detection, run autonomous goal generation cycle
                if self._autonomous_goals is not None:
                    await self._run_autonomous_cycle("pattern", "default")
            except Exception:
                pass
            await asyncio.sleep(self._pattern_interval)

    async def _dream_loop(self) -> None:
        """Sleep until the dream hour, then run the full dreaming cycle and spawn autonomous goals."""
        while self._running:
            now = utc_now()
            next_dream = DreamSessionUseCase.next_dream_time(now)
            wait = (next_dream - now).total_seconds()
            try:
                await asyncio.wait_for(self._sleep_tick(), timeout=min(wait, 3600))
            except TimeoutError:
                pass

            now = utc_now()
            if now.hour == self._dream_hour and now.minute == 0:
                try:
                    await self._dream.run()
                    # After dreaming, run autonomous goal generation cycle
                    if self._autonomous_goals is not None:
                        await self._run_autonomous_cycle("dream", "default")
                except Exception:
                    pass
                await asyncio.sleep(120)  # avoid re-trigger within the hour

    async def _sleep_tick(self) -> None:
        await asyncio.sleep(3600)

    async def _run_autonomous_cycle(self, source: str, tenant_id: str) -> None:
        """
        Run autonomous goal cycle with budget share enforcement.

        Budget share: autonomous goals may not exceed N% of total compute budget.
        This is tracked by counting autonomous goal budget units vs total.
        """
        if self._autonomous_goals is None or self._goal_repo is None:
            return

        # Check budget share: count active autonomous goal budget vs total
        if self._autonomy_budget_share_pct > 0 and self._goal_repo:
            try:
                all_goals = await self._goal_repo.list_all(tenant_id=tenant_id, limit=200)
                autonomous_goals = [g for g in all_goals if g.origin != GoalOrigin.HUMAN]
                total_budget = sum(g.budget_units for g in all_goals)
                autonomous_budget = sum(g.budget_units for g in autonomous_goals)

                if total_budget > 0:
                    share_pct = (autonomous_budget / total_budget) * 100
                    if share_pct >= self._autonomy_budget_share_pct:
                        # Budget share exceeded - skip this cycle
                        return
            except Exception:
                pass  # Fail open on budget check errors

        # Run the cycle
        try:
            result = await self._autonomous_goals.run_cycle(tenant_id=tenant_id)
            self._cycle_state.cycles_run += 1
            self._cycle_state.goals_created += result.total_generated
            if source == "pattern":
                self._cycle_state.last_pattern_cycle = time.time()
            elif source == "dream":
                self._cycle_state.last_dream_cycle = time.time()
        except Exception:
            pass

    def get_cycle_stats(self) -> dict:
        """Get autonomous cycle statistics for monitoring."""
        return {
            "cycles_run": self._cycle_state.cycles_run,
            "goals_created": self._cycle_state.goals_created,
            "last_pattern_cycle": self._cycle_state.last_pattern_cycle,
            "last_dream_cycle": self._cycle_state.last_dream_cycle,
            "last_synthesis_cycle": self._cycle_state.last_synthesis_cycle,
            "autonomy_budget_share_pct": self._autonomy_budget_share_pct,
        }

    async def _reconcile_missed_cycles(self) -> None:
        """
        Reconcile missed autonomous cycles on startup.

        For each source (pattern, dream, synthesis), check if a cycle
        should have run while the process was down. If so, run it now.
        """
        if self._cycle_store is None:
            return

        now = time.time()
        sources = {
            "pattern": self._pattern_interval,
            "dream": 86400,  # 24 hours
            "synthesis": 3600,  # 1 hour default
        }

        for source, interval in sources.items():
            last_completed = await self._cycle_store.get_last_completed(source)
            if last_completed is None:
                # First run - no history
                continue

            # Check if we missed a cycle
            expected_next = last_completed + interval
            if now >= expected_next:
                # We missed at least one cycle - run catch-up
                tenant_id = "default"
                try:
                    result = await self._autonomous_goals.run_cycle(tenant_id=tenant_id)
                    self._cycle_state.cycles_run += 1
                    self._cycle_state.goals_created += result.total_generated
                    if source == "pattern":
                        self._cycle_state.last_pattern_cycle = now
                    elif source == "dream":
                        self._cycle_state.last_dream_cycle = now
                    elif source == "synthesis":
                        self._cycle_state.last_synthesis_cycle = now
                except Exception:
                    pass

    async def _run_autonomous_cycle(self, source: str, tenant_id: str) -> None:
        """
        Run autonomous goal cycle with budget share enforcement and idempotency.

        Budget share: autonomous goals may not exceed N% of total compute budget.
        Idempotency: uses cycle_store to prevent duplicate cycles.
        """
        if self._autonomous_goals is None or self._goal_repo is None:
            return

        # Generate idempotency key for this cycle
        import hashlib
        period_start = int(time.time() / self._pattern_interval) * self._pattern_interval
        if source == "dream":
            period_start = int(time.time() / 86400) * 86400
        idempotency_key = hashlib.sha256(f"{source}:{tenant_id}:{period_start}".encode()).hexdigest()[:16]

        # Check idempotency
        if self._cycle_store is not None:
            if await self._cycle_store.exists(idempotency_key):
                return  # Already ran this cycle

        # Check budget share: count active autonomous goal budget vs total
        if self._autonomy_budget_share_pct > 0 and self._goal_repo:
            try:
                all_goals = await self._goal_repo.list_all(tenant_id=tenant_id, limit=200)
                autonomous_goals = [g for g in all_goals if g.origin != GoalOrigin.HUMAN]
                total_budget = sum(g.budget_units for g in all_goals)
                autonomous_budget = sum(g.budget_units for g in autonomous_goals)

                if total_budget > 0:
                    share_pct = (autonomous_budget / total_budget) * 100
                    if share_pct >= self._autonomy_budget_share_pct:
                        # Budget share exceeded - skip this cycle
                        return
            except Exception:
                pass  # Fail open on budget check errors

        # Run the cycle
        try:
            result = await self._autonomous_goals.run_cycle(tenant_id=tenant_id)
            self._cycle_state.cycles_run += 1
            self._cycle_state.goals_created += result.total_generated
            now = time.time()
            if source == "pattern":
                self._cycle_state.last_pattern_cycle = now
            elif source == "dream":
                self._cycle_state.last_dream_cycle = now
            elif source == "synthesis":
                self._cycle_state.last_synthesis_cycle = now

            # Record successful cycle for idempotency
            if self._cycle_store is not None:
                await self._cycle_store.record(CycleRecord(
                    source=source,
                    period_start=period_start,
                    period_end=time.time(),
                    goals_created=result.total_generated,
                    idempotency_key=idempotency_key,
                ))
        except Exception:
            pass
