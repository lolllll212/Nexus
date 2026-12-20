"""The gate between an agent and the desktop.

Two rules, in this order, every single time:

1. **Kill switch.** If the brake is engaged, the action is refused. No
   approval is requested, no work is queued, nothing is retried.
2. **Approval.** If the policy says the action needs a human decision, the
   gate raises an :class:`ApprovalRequest`, publishes it, and waits for a
   decision until the timeout expires.

Only when both rules are satisfied does the action reach the desktop. The
kill switch is checked *again* immediately before dispatch, because the whole
point of a brake is that pulling it stops the next action, not the one after
it.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Callable

from nexus.domain.ports.desktop_controller import DesktopController
from nexus.domain.value_objects.computer_use import (
    ApprovalDecision,
    ApprovalRequest,
    ComputerAction,
    ComputerUsePolicy,
    KillSwitch,
)

logger = logging.getLogger("nexus.computer_use")

#: Called with every new approval request, so the UI can show it.
ApprovalPublisher = Callable[[ApprovalRequest], None]


class ComputerUseDenied(RuntimeError):
    """Raised when an action was refused (kill switch, denial, timeout)."""


class ComputerUseService:
    """Enforces the approval gate and the kill switch."""

    def __init__(
        self,
        controller: DesktopController,
        policy: ComputerUsePolicy,
        *,
        publisher: ApprovalPublisher | None = None,
    ) -> None:
        self._controller = controller
        self._policy = policy
        self._publisher = publisher
        self._kill_switch = KillSwitch()
        self._pending: dict[str, ApprovalRequest] = {}
        self._decisions: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future[ApprovalDecision]]] = {}

    # ------------------------------------------------------------------ #
    #  State
    # ------------------------------------------------------------------ #

    @property
    def policy(self) -> ComputerUsePolicy:
        return self._policy

    @property
    def kill_switch(self) -> KillSwitch:
        return self._kill_switch

    def state(self) -> dict[str, Any]:
        """The operator's view of the gate."""
        return {
            "enabled": self._policy.enabled,
            "policy": self._policy.to_dict(),
            "kill_switch": self._kill_switch.to_dict(),
            "pending": [request.to_dict() for request in self._pending.values()],
        }

    def pending_approvals(self) -> list[dict[str, Any]]:
        return [request.to_dict() for request in self._pending.values()]

    # ------------------------------------------------------------------ #
    #  The brake
    # ------------------------------------------------------------------ #

    def engage_kill_switch(self, reason: str = "", by: str = "operator") -> dict[str, Any]:
        """Pull the brake. Every action is refused from here on."""
        self._kill_switch = KillSwitch.engage(reason=reason, by=by)
        # Pending approvals die with the brake: an approval that was asked for
        # before the brake must not be honoured after it.
        for request_id, (loop, future) in list(self._decisions.items()):
            self._resolve_future(loop, future, ApprovalDecision.DENIED)
            self._decisions.pop(request_id, None)
        for request in self._pending.values():
            if request.decision is None:
                request.decision = ApprovalDecision.DENIED
                request.note = "kill switch engaged"
        logger.warning("computer-use kill switch engaged by %s: %s", by, reason)
        return self._kill_switch.to_dict()

    def release_kill_switch(self) -> dict[str, Any]:
        """Release the brake. This is an explicit operator action."""
        self._kill_switch = KillSwitch()
        logger.info("computer-use kill switch released")
        return self._kill_switch.to_dict()

    # ------------------------------------------------------------------ #
    #  Approval
    # ------------------------------------------------------------------ #

    def decide(self, request_id: str, decision: ApprovalDecision, by: str = "operator") -> dict[str, Any]:
        """Record a human decision about a pending request."""
        request = self._pending.get(request_id)
        if request is None:
            raise KeyError(f"unknown approval request: {request_id}")
        if request.decision is not None:
            return request.to_dict()
        request.decision = decision
        request.decided_by = by
        entry = self._decisions.pop(request_id, None)
        if entry is not None:
            loop, future = entry
            self._resolve_future(loop, future, decision)
        return request.to_dict()

    @staticmethod
    def _resolve_future(
        loop: asyncio.AbstractEventLoop,
        future: "asyncio.Future[ApprovalDecision]",
        decision: ApprovalDecision,
    ) -> None:
        """Resolve a pending decision, from this loop or from another one.

        The API route may run on a different event loop than the tool call
        that is waiting for the answer, so the resolution is handed over
        through the owning loop instead of touching the future directly.
        """
        if future.done():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            future.set_result(decision)
        else:
            loop.call_soon_threadsafe(future.set_result, decision)

    async def _await_decision(self, request: ApprovalRequest) -> ApprovalDecision:
        loop = asyncio.get_running_loop()
        future: asyncio.Future[ApprovalDecision] = loop.create_future()
        self._decisions[request.request_id] = (loop, future)
        try:
            return await asyncio.wait_for(future, timeout=self._policy.approval_timeout_seconds)
        except asyncio.TimeoutError:
            request.decision = ApprovalDecision.EXPIRED
            request.note = "approval timed out"
            return ApprovalDecision.EXPIRED
        finally:
            self._decisions.pop(request.request_id, None)
            self._pending.pop(request.request_id, None)

    # ------------------------------------------------------------------ #
    #  The gate
    # ------------------------------------------------------------------ #

    async def perform(self, action: ComputerAction) -> dict[str, Any]:
        """Run one action if and only if the rules allow it."""
        self._assert_not_killed("before the action was considered")

        if not self._policy.enabled:
            raise ComputerUseDenied("computer use is disabled; enable NEXUS_COMPUTER_USE_ENABLED to allow it")

        if self._policy.needs_approval(action):
            decision = await self._request_approval(action)
            if decision is not ApprovalDecision.APPROVED:
                raise ComputerUseDenied(
                    f"computer action was not approved ({decision.value}): {action.summary()}"
                )

        # The brake is checked again right before dispatch: pulling it while
        # an approval was pending must stop the action.
        self._assert_not_killed("immediately before the action ran")

        try:
            result = await asyncio.to_thread(self._controller.perform, action)
        except Exception as exc:
            logger.warning("computer action failed: %s", exc)
            return {"ok": False, "error": str(exc), "action": action.to_dict()}
        return {"ok": True, "action": action.to_dict(), **(result or {})}

    async def _request_approval(self, action: ComputerAction) -> ApprovalDecision:
        request = ApprovalRequest(
            request_id=uuid.uuid4().hex[:16],
            action=action,
            created_at=time.time(),
            expires_at=time.time() + self._policy.approval_timeout_seconds,
        )
        self._pending[request.request_id] = request
        if self._publisher is not None:
            try:
                self._publisher(request)
            except Exception:
                logger.warning("could not publish the approval request", exc_info=True)
        logger.info("computer-use approval requested: %s", action.summary())
        return await self._await_decision(request)

    def _assert_not_killed(self, when: str) -> None:
        if self._kill_switch.engaged:
            reason = self._kill_switch.reason or "no reason given"
            raise ComputerUseDenied(f"computer use is stopped by the kill switch ({reason}) {when}")

    # ------------------------------------------------------------------ #
    #  Convenience
    # ------------------------------------------------------------------ #

    def screenshot(self) -> dict[str, Any]:
        """Capture the screen (an observation - it still needs the gate on)."""
        return self._controller.capture_screen()

    def windows(self) -> list[dict[str, Any]]:
        return self._controller.list_windows()
