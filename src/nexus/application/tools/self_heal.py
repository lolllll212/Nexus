"""
SelfHealUseCase - monitor tool health and regenerate failing tools.

A self-generated tool that keeps failing gets sent back to the
generation pipeline with its failure logs as extra context.

Every regeneration now passes through the AutonomyPolicy guardrail: the
per-tenant hourly budget is checked, regeneration is only performed when the
action is approved (allowlisted by default via `tool_selfheal`), and each
attempt is written to the tenant audit log.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from nexus.application.tools.generate_tool import GenerateToolUseCase, ToolSpecRequest
from nexus.domain.entities.goal import GoalEvent
from nexus.domain.entities.tool import Tool, ToolStatus
from nexus.domain.ports.autonomy import AutonomyPolicy
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.ports.tool_registry import ToolRegistry
from nexus.domain.value_objects.clock import utc_now

SELF_HEAL_ACTION = "tool_selfheal"


@dataclass
class ToolHealthDiagnostic:
    """Per-tool outcome of a self-heal pass."""

    tool_id: str
    name: str
    outcome: str  # healthy | regenerated | blocked | failed | degraded_builtin
    reason: str = ""
    success_rate: float = 1.0
    use_count: int = 0
    failure_count: int = 0
    self_generated: bool = False
    replacement_id: str | None = None
    recent_errors: list[str] = field(default_factory=list)
    recommended_action: str = ""

    def to_dict(self) -> dict:
        return {
            "tool_id": self.tool_id,
            "name": self.name,
            "outcome": self.outcome,
            "reason": self.reason,
            "success_rate": self.success_rate,
            "use_count": self.use_count,
            "failure_count": self.failure_count,
            "self_generated": self.self_generated,
            "replacement_id": self.replacement_id,
            "recent_errors": list(self.recent_errors),
            "recommended_action": self.recommended_action,
        }


@dataclass
class SelfHealResult:
    regenerated: list[str]  # tool ids
    healthy: list[str]
    blocked: list[str]  # would regenerate but policy denied it
    denied_reason: str = ""
    failed: list[str] = field(default_factory=list)  # regeneration attempts that errored
    degraded_builtins: list[str] = field(default_factory=list)
    checked: int = 0
    threshold: float = 0.4
    min_uses: int = 1
    tenant_id: str = "default"
    run_id: str = ""
    started_at: datetime | None = None
    completed_at: datetime | None = None
    diagnostics: list[ToolHealthDiagnostic] = field(default_factory=list)

    @property
    def duration_seconds(self) -> float:
        if self.started_at is None or self.completed_at is None:
            return 0.0
        return (self.completed_at - self.started_at).total_seconds()

    @property
    def status(self) -> str:
        if self.failed or self.degraded_builtins:
            return "degraded"
        if self.blocked:
            return "blocked"
        return "ok"

    def message(self) -> str:
        base = (
            f"Self-healing checked {self.checked} tool(s): "
            f"{len(self.healthy)} healthy, {len(self.regenerated)} regenerated, "
            f"{len(self.blocked)} blocked, {len(self.failed)} failed"
        )
        if self.degraded_builtins:
            base += f", {len(self.degraded_builtins)} degraded built-in"
        return base + "."

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "status": self.status,
            "checked": self.checked,
            "threshold": self.threshold,
            "min_uses": self.min_uses,
            "regenerated": list(self.regenerated),
            "healthy": list(self.healthy),
            "blocked": list(self.blocked),
            "failed": list(self.failed),
            "degraded_builtins": list(self.degraded_builtins),
            "denied_reason": self.denied_reason,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_seconds": self.duration_seconds,
            "diagnostics": [diagnostic.to_dict() for diagnostic in self.diagnostics],
            "message": self.message(),
        }


def _build_regeneration_request(tool: Tool) -> ToolSpecRequest:
    """Include observed failure logs and prior implementation context for regeneration."""
    recent_errors = list(getattr(tool, "recent_errors", None) or [])
    last_error = getattr(tool, "last_error", None)
    if last_error and last_error not in recent_errors:
        recent_errors.append(str(last_error))
    failure_count = int(getattr(tool, "failure_count", 0) or 0)

    context_lines = [tool.description]
    if recent_errors:
        context_lines.append("")
        context_lines.append("Observed failure logs to eliminate:")
        for idx, err in enumerate(recent_errors[-5:], start=1):
            context_lines.append(f"{idx}. {err}")
    prior_code = getattr(tool, "code", None)
    if prior_code:
        context_lines.append("")
        context_lines.append("Previous implementation excerpt (fix root cause, keep interface):")
        context_lines.append(str(prior_code)[:1500])

    requirements = [
        "Preserve the existing tool name and input/output schema contract.",
        f"Achieve reliable execution above {SelfHealUseCase.FAILURE_THRESHOLD:.0%} success rate.",
    ]
    if failure_count:
        requirements.append(f"Address the {failure_count} recorded failure(s) listed in failure logs.")
    for err in recent_errors[-3:]:
        requirements.append(f"Prevent recurrence of: {err[:180]}")

    return ToolSpecRequest(
        name=tool.name,
        description=tool.description,
        problem_statement="\n".join(context_lines),
        requirements=requirements,
        input_examples=[],
        expected_outputs=[],
    )


class SelfHealUseCase:
    """Continuous quality control over the tool ecosystem, budget-gated."""

    FAILURE_THRESHOLD = 0.4  # below 40% success rate -> regenerate
    DEFAULT_MIN_USES = 1
    DEFAULT_MAX_REGENERATIONS = 5

    def __init__(
        self,
        registry: ToolRegistry,
        generator: GenerateToolUseCase,
        policy: AutonomyPolicy | None = None,
        tenant_id: str = "default",
        event_bus: EventBus | None = None,
        min_uses: int | None = None,
        max_regenerations: int | None = None,
    ) -> None:
        self._registry = registry
        self._generator = generator
        self._policy = policy
        self._tenant_id = tenant_id
        self._event_bus = event_bus
        self._min_uses = max(1, int(min_uses if min_uses is not None else self.DEFAULT_MIN_USES))
        self._max_regenerations = max(
            1, int(max_regenerations if max_regenerations is not None else self.DEFAULT_MAX_REGENERATIONS)
        )

    async def run(self) -> SelfHealResult:
        started_at = utc_now()
        result = SelfHealResult(
            regenerated=[],
            healthy=[],
            blocked=[],
            degraded_builtins=[],
            checked=0,
            threshold=self.FAILURE_THRESHOLD,
            min_uses=self._min_uses,
            tenant_id=self._tenant_id,
            run_id=f"heal-{int(started_at.timestamp() * 1000)}",
            started_at=started_at,
        )
        tools: list[Tool] = await self._registry.list_all()
        result.checked = len(tools)

        def diagnose(
            tool: Tool,
            outcome: str,
            reason: str,
            replacement_id: str | None = None,
            recommended_action: str = "",
        ) -> None:
            recent = list(getattr(tool, "recent_errors", None) or [])
            result.diagnostics.append(
                ToolHealthDiagnostic(
                    tool_id=tool.id,
                    name=tool.name,
                    outcome=outcome,
                    reason=reason,
                    success_rate=float(tool.success_rate),
                    use_count=int(tool.use_count),
                    failure_count=int(getattr(tool, "failure_count", 0) or 0),
                    self_generated=bool(tool.is_self_generated),
                    replacement_id=replacement_id,
                    recent_errors=recent[-5:],
                    recommended_action=recommended_action,
                )
            )

        for tool in tools:
            if not tool.is_self_generated:
                if tool.use_count >= self._min_uses and tool.success_rate < self.FAILURE_THRESHOLD:
                    result.degraded_builtins.append(tool.id)
                    last_err = getattr(tool, "last_error", None) or "no error detail recorded"
                    diagnose(
                        tool,
                        "degraded_builtin",
                        (
                            f"built-in tool success rate {tool.success_rate:.0%} below "
                            f"{self.FAILURE_THRESHOLD:.0%} ({last_err})"
                        ),
                        recommended_action=(
                            "Inspect recent errors in Tool Execution view; built-ins are not "
                            "auto-regenerated."
                        ),
                    )
                else:
                    result.healthy.append(tool.id)
                    diagnose(tool, "healthy", "built-in tool")
                continue

            if tool.use_count < self._min_uses:
                result.healthy.append(tool.id)
                diagnose(
                    tool,
                    "healthy",
                    (
                        "self-generated tool has not been used yet"
                        if tool.use_count == 0
                        else f"sample count {tool.use_count} below min_uses {self._min_uses}"
                    ),
                )
                continue

            if tool.success_rate >= self.FAILURE_THRESHOLD:
                result.healthy.append(tool.id)
                diagnose(
                    tool,
                    "healthy",
                    f"success rate {tool.success_rate:.0%} meets {self.FAILURE_THRESHOLD:.0%} threshold",
                )
                continue

            if len(result.regenerated) >= self._max_regenerations:
                result.blocked.append(tool.id)
                result.denied_reason = f"per-pass regeneration cap ({self._max_regenerations}) reached"
                diagnose(
                    tool,
                    "blocked",
                    result.denied_reason,
                    recommended_action="Re-run self-heal on the next cycle.",
                )
                continue

            if self._policy is not None:
                decision = await self._policy.authorize_action(self._tenant_id)
                approved = await self._policy.require_approval(SELF_HEAL_ACTION, "system", self._tenant_id)
                if decision.denied or not approved:
                    reason = decision.reason if decision.denied else "approval not granted"
                    result.blocked.append(tool.id)
                    result.denied_reason = reason
                    diagnose(
                        tool,
                        "blocked",
                        reason,
                        recommended_action=f"Grant '{SELF_HEAL_ACTION}' approval or increase action budget.",
                    )
                    await self._policy.audit(
                        GoalEvent(
                            kind="regenerated_tool",
                            detail=f"blocked regeneration of {tool.id}: {result.denied_reason}",
                            actor="system",
                        ),
                        self._tenant_id,
                    )
                    continue

            try:
                spec = _build_regeneration_request(tool)
                new_tool = await self._generator.execute(spec)
                candidate = getattr(new_tool, "tool", None)
                if candidate is None or getattr(candidate, "status", None) == ToolStatus.FAILED:
                    raise RuntimeError("replacement tool failed validation")
                replacement_id = candidate.id
                result.regenerated.append(replacement_id)
                tool.status = ToolStatus.DEPRECATED
                await self._registry.update(tool)
                diagnose(
                    tool,
                    "regenerated",
                    f"replaced {tool.id} with {replacement_id}",
                    replacement_id=replacement_id,
                )
                if self._policy is not None:
                    await self._policy.audit(
                        GoalEvent(
                            kind="regenerated_tool",
                            detail=f"regenerated {tool.id} as {replacement_id}",
                            actor="system",
                        ),
                        self._tenant_id,
                    )
            except Exception as exc:
                result.failed.append(tool.id)
                diagnose(
                    tool,
                    "failed",
                    f"regeneration failed: {exc}",
                    recommended_action="Check failure logs and regenerate manually with concrete examples.",
                )
                if self._policy is not None:
                    await self._policy.audit(
                        GoalEvent(
                            kind="regenerated_tool",
                            detail=f"failed regeneration of {tool.id}: {exc}",
                            actor="system",
                        ),
                        self._tenant_id,
                    )
                continue

        result.completed_at = utc_now()
        if self._event_bus is not None:
            try:
                await self._event_bus.publish(
                    Event(topic=EventTopic.HEAL_ITERATION, payload=result.to_dict())
                )
            except Exception:
                pass
        return result
