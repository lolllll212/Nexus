"""
GoalGeneratorUseCase - autonomous goal invention from patterns, dreams, and synthesis.

This is the core implementation for systems that invent their own subgoals,
evaluate progress, and pivot without human reward signals. It uses LLMs to
analyze memory, dream simulations, and pattern insights to propose new goals.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from nexus.domain.entities.goal import (
    Goal,
    GoalCheck,
    GoalEvaluation,
    GoalEvent,
    GoalOrigin,
    GoalPriority,
    GoalProposal,
    GoalStatus,
    PredictionError,
)
from nexus.domain.ports.event_bus import Event, EventBus, EventTopic
from nexus.domain.ports.goal_generator import GoalEvaluatorPort, GoalGeneratorPort
from nexus.domain.ports.memory_repository import MemoryRepository
from nexus.domain.ports.subcortex import (
    DreamSessionUseCase,
    EntitySynthesisUseCase,
    PatternDetectionUseCase,
)
from nexus.domain.value_objects.schema import JSONSchema

_GENERATE_FROM_PATTERNS_SCHEMA = JSONSchema(
    type="object",
    properties={
        "proposals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "rationale": {"type": "string"},
                    "suggested_budget": {"type": "integer", "minimum": 1, "maximum": 50},
                    "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"]},
                },
                "required": ["statement", "rationale", "suggested_budget", "priority"],
            },
        }
    },
    required=["proposals"],
)

_GENERATE_FROM_DREAMS_SCHEMA = JSONSchema(
    type="object",
    properties={
        "proposals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "rationale": {"type": "string"},
                    "suggested_budget": {"type": "integer", "minimum": 1, "maximum": 50},
                    "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"]},
                },
                "required": ["statement", "rationale", "suggested_budget", "priority"],
            },
        }
    },
    required=["proposals"],
)

_GENERATE_SUBGOALS_SCHEMA = JSONSchema(
    type="object",
    properties={
        "subgoals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "rationale": {"type": "string"},
                    "suggested_budget": {"type": "integer", "minimum": 1, "maximum": 30},
                    "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"]},
                },
                "required": ["statement", "rationale", "suggested_budget", "priority"],
            },
        }
    },
    required=["subgoals"],
)

_GENERATE_FROM_SYNTHESIS_SCHEMA = JSONSchema(
    type="object",
    properties={
        "proposals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "statement": {"type": "string"},
                    "rationale": {"type": "string"},
                    "suggested_budget": {"type": "integer", "minimum": 1, "maximum": 50},
                    "priority": {"type": "string", "enum": ["low", "normal", "high", "critical"]},
                },
                "required": ["statement", "rationale", "suggested_budget", "priority"],
            },
        }
    },
    required=["proposals"],
)

_EVALUATE_GOAL_SCHEMA = JSONSchema(
    type="object",
    properties={
        "progress_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "should_pivot": {"type": "boolean"},
        "pivot_reason": {"type": "string"},
        "suggested_subgoals": {"type": "array", "items": {"type": "string"}},
    },
    required=["progress_score", "should_pivot", "pivot_reason", "suggested_subgoals"],
)


class LLMProviderProtocol(Protocol):
    """Minimal LLM interface for structured extraction."""

    async def extract_structured(self, prompt: str, schema: JSONSchema, instructions: str = "") -> dict: ...


class GoalGeneratorUseCase(GoalGeneratorPort):
    """
    Autonomous goal generation from multiple sources.

    Sources:
    1. PatternDetectionUseCase - recurring problems/user habits
    2. DreamSessionUseCase - simulation findings from nightly dreams
    3. Subgoal decomposition - breaking parent goals into autonomous pieces
    4. EntitySynthesisUseCase - consolidated concepts that suggest new directions
    """

    def __init__(
        self,
        llm: LLMProviderProtocol,
        pattern_detection: PatternDetectionUseCase,
        dream_session: DreamSessionUseCase,
        entity_synthesis: EntitySynthesisUseCase,
        event_bus: EventBus,
        memory_repo: MemoryRepository,
    ) -> None:
        self._llm = llm
        self._pattern_detection = pattern_detection
        self._dream_session = dream_session
        self._entity_synthesis = entity_synthesis
        self._event_bus = event_bus
        self._memory_repo = memory_repo

    async def generate_from_patterns(
        self, tenant_id: str, owner_id: str, limit: int = 3
    ) -> list[GoalProposal]:
        """Generate goals from PatternDetectionUseCase insights."""
        # Run pattern detection to get fresh insights
        pattern_result = await self._pattern_detection.run(limit=100)

        if not pattern_result.insights:
            return []

        # Build prompt from patterns
        patterns_text = "\n".join(
            f"- {insight.pattern}: {insight.recommendation}" for insight in pattern_result.insights[:limit]
        )

        prompt = (
            f"Recent patterns detected in memory:\n{patterns_text}\n\n"
            "Invent autonomous goals that address these patterns. "
            "Each goal should be a concrete, achievable objective with a clear rationale. "
            "Goals must be self-contained and not require human oversight."
        )

        try:
            structured = await self._llm.extract_structured(
                prompt,
                _GENERATE_FROM_PATTERNS_SCHEMA,
                instructions="Generate up to 3 autonomous goal proposals.",
            )
        except Exception:
            return []

        proposals = []
        for p in structured.get("proposals", [])[:limit]:
            priority = GoalPriority(p.get("priority", "normal"))
            default_check = (
                GoalCheck(kind="metric", spec=f"progress:{p['statement'][:48]}", baseline=0.0, target=1.0),
            )
            proposal = GoalProposal(
                statement=p["statement"],
                origin=GoalOrigin.PATTERN_DETECTION,
                tenant_id=tenant_id,
                owner_id=owner_id,
                suggested_budget=p["suggested_budget"],
                priority=priority,
                rationale=p["rationale"],
                checks=default_check,
                metadata={"source_insight": p.get("statement", "")},
            )
            proposals.append(proposal)

        # Emit event for observability
        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_GENERATED,
                payload={
                    "count": len(proposals),
                    "origin": GoalOrigin.PATTERN_DETECTION.value,
                    "tenant_id": tenant_id,
                },
            )
        )

        return proposals

    async def generate_from_dreams(self, tenant_id: str, owner_id: str, limit: int = 3) -> list[GoalProposal]:
        """Generate goals from DreamSessionUseCase simulation findings."""
        # Get recent dream sessions from event bus or memory
        # For now, we'll query memories for dream simulation results
        memories = await self._memory_repo.retrieve("dream simulation", limit=20, tenant_id=tenant_id)

        if not memories:
            return []

        # Build prompt from dream simulation findings
        simulations_text = "\n---\n".join(m.content for m in memories[:10])

        prompt = (
            f"Dream simulation findings (autonomous problem-solving during sleep):\n{simulations_text}\n\n"
            "Invent autonomous goals that pursue promising directions from these simulations. "
            "Focus on problems that showed partial progress or revealed new angles. "
            "Each goal should be concrete and budget-bounded."
        )

        try:
            structured = await self._llm.extract_structured(
                prompt,
                _GENERATE_FROM_DREAMS_SCHEMA,
                instructions="Generate up to 3 autonomous goal proposals from dream simulations.",
            )
        except Exception:
            return []

        proposals = []
        for p in structured.get("proposals", [])[:limit]:
            priority = GoalPriority(p.get("priority", "normal"))
            default_check = (
                GoalCheck(kind="metric", spec=f"progress:{p['statement'][:48]}", baseline=0.0, target=1.0),
            )
            proposal = GoalProposal(
                statement=p["statement"],
                origin=GoalOrigin.DREAM_SIMULATION,
                tenant_id=tenant_id,
                owner_id=owner_id,
                suggested_budget=p["suggested_budget"],
                priority=priority,
                rationale=p["rationale"],
                checks=default_check,
                metadata={"source_simulation": p.get("statement", "")},
            )
            proposals.append(proposal)

        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_GENERATED,
                payload={
                    "count": len(proposals),
                    "origin": GoalOrigin.DREAM_SIMULATION.value,
                    "tenant_id": tenant_id,
                },
            )
        )

        return proposals

    async def generate_subgoals(
        self, parent_goal: Goal, tenant_id: str, limit: int = 5
    ) -> list[GoalProposal]:
        """Decompose a parent goal into autonomous subgoals."""
        # Build context from parent goal's plan and history
        plan_text = "\n".join(f"  - {step.description} [{step.status.value}]" for step in parent_goal.plan)
        history_text = "\n".join(f"  - {evt.kind}: {evt.detail}" for evt in parent_goal.history[-5:])

        prompt = (
            f"Parent goal: {parent_goal.statement}\n"
            f"Budget: {parent_goal.budget_spent}/{parent_goal.budget_units} spent\n"
            f"Plan:\n{plan_text}\n"
            f"Recent history:\n{history_text}\n\n"
            "Decompose this goal into smaller autonomous subgoals that can be pursued independently. "
            "Each subgoal should be a concrete step toward the parent objective. "
            "Prioritize subgoals that unblock the parent or explore promising directions."
        )

        try:
            structured = await self._llm.extract_structured(
                prompt, _GENERATE_SUBGOALS_SCHEMA, instructions="Generate up to 5 subgoal proposals."
            )
        except Exception:
            return []

        proposals = []
        for p in structured.get("subgoals", [])[:limit]:
            priority = GoalPriority(p.get("priority", "normal"))
            default_check = (
                GoalCheck(kind="metric", spec=f"progress:{p['statement'][:48]}", baseline=0.0, target=1.0),
            )
            proposal = GoalProposal(
                statement=p["statement"],
                origin=GoalOrigin.SELF_GENERATED,
                tenant_id=tenant_id,
                owner_id=parent_goal.owner_id,
                suggested_budget=p["suggested_budget"],
                priority=priority,
                rationale=p["rationale"],
                parent_goal_id=parent_goal.id,
                checks=default_check,
                metadata={"parent_goal": parent_goal.statement},
            )
            proposals.append(proposal)

        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_GENERATED,
                payload={
                    "count": len(proposals),
                    "origin": GoalOrigin.SELF_GENERATED.value,
                    "parent_goal_id": parent_goal.id,
                    "tenant_id": tenant_id,
                },
            )
        )

        return proposals

    async def generate_from_synthesis(
        self, tenant_id: str, owner_id: str, limit: int = 3
    ) -> list[GoalProposal]:
        """Generate goals from EntitySynthesisUseCase consolidated concepts."""
        # Run entity synthesis to get fresh consolidated concepts
        concepts = await self._entity_synthesis.run(tenant_id=tenant_id)

        if not concepts:
            return []

        # Build prompt from new entities
        entities_text = "\n".join(
            f"- {c.label}: {str(c.properties.get('description', ''))[:200] if isinstance(c.properties, dict) else ''}"
            for c in concepts[:10]
        )

        prompt = (
            f"Newly consolidated concepts from memory synthesis:\n{entities_text}\n\n"
            "Invent autonomous goals that explore or exploit these new concepts. "
            "Goals could be: building tools for these concepts, testing hypotheses, "
            "integrating with existing knowledge, or creating demonstrations. "
            "Each goal should be concrete and budget-bounded."
        )

        try:
            structured = await self._llm.extract_structured(
                prompt,
                _GENERATE_FROM_SYNTHESIS_SCHEMA,
                instructions="Generate up to 3 autonomous goal proposals from synthesis.",
            )
        except Exception:
            return []

        proposals = []
        for p in structured.get("proposals", [])[:limit]:
            priority = GoalPriority(p.get("priority", "normal"))
            default_check = (
                GoalCheck(kind="metric", spec=f"progress:{p['statement'][:48]}", baseline=0.0, target=1.0),
            )
            proposal = GoalProposal(
                statement=p["statement"],
                origin=GoalOrigin.SELF_GENERATED,
                tenant_id=tenant_id,
                owner_id=owner_id,
                suggested_budget=p["suggested_budget"],
                priority=priority,
                rationale=p["rationale"],
                checks=default_check,
                metadata={"source_entities": [c.label for c in concepts[:5]]},
            )
            proposals.append(proposal)

        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_GENERATED,
                payload={
                    "count": len(proposals),
                    "origin": GoalOrigin.SELF_GENERATED.value,
                    "tenant_id": tenant_id,
                },
            )
        )

        return proposals


class GoalEvaluatorUseCase(GoalEvaluatorPort):
    """
    Autonomous goal evaluation and pivot decisions.

    Evaluates progress on a goal using LLM analysis of the goal's plan, history,
    and outputs. Returns a progress score (0.0-1.0), pivot recommendation,
    and suggested subgoals. No human reward signal required.
    """

    def __init__(
        self,
        llm: LLMProviderProtocol,
        event_bus: EventBus,
    ) -> None:
        self._llm = llm
        self._event_bus = event_bus

    async def evaluate(self, goal: Goal, tenant_id: str) -> GoalEvaluation:
        """Assess progress on a goal, return score and pivot recommendation."""
        # Build context from goal state
        plan_text = "\n".join(
            f"  - {step.description} [{step.status.value}]: {step.output or step.error or 'no output'}"
            for step in goal.plan
        )
        history_text = "\n".join(f"  - {evt.kind}: {evt.detail}" for evt in goal.history[-10:])

        prompt = (
            f"Goal: {goal.statement}\n"
            f"Status: {goal.status.value}\n"
            f"Budget: {goal.budget_spent}/{goal.budget_units} spent ({goal.budget_remaining} remaining)\n"
            f"Priority: {goal.priority.value}\n"
            f"Plan:\n{plan_text}\n"
            f"History:\n{history_text}\n"
            f"Current result: {goal.result or 'none'}\n\n"
            "Evaluate progress on this autonomous goal. "
            "Return a progress score (0.0 = no progress, 1.0 = complete), "
            "whether to pivot (change direction), a pivot reason if so, "
            "and suggested subgoals if the goal should be decomposed."
        )

        try:
            structured = await self._llm.extract_structured(
                prompt, _EVALUATE_GOAL_SCHEMA, instructions="Evaluate autonomous goal progress objectively."
            )
        except Exception:
            # Fallback: simple heuristic evaluation
            progress_score = min(goal.budget_spent / max(goal.budget_units, 1), 1.0)
            if goal.status == GoalStatus.COMPLETED:
                progress_score = 1.0
            heuristic_error = PredictionError(
                goal_id=goal.id,
                predicted=progress_score,
                observed=progress_score,
                horizon=1,
                rpe=0.0,
            )
            return GoalEvaluation(
                goal_id=goal.id,
                progress=progress_score,
                observed_vs_forecast=0.0,
                recommendation="continue" if progress_score > 0.1 else "replan",
                rationale="Fallback heuristic evaluation (LLM unavailable).",
                errors=(heuristic_error,),
            )

        progress_score = float(structured["progress_score"])
        should_pivot = bool(structured["should_pivot"])
        pivot_reason = str(structured.get("pivot_reason", ""))
        expected = min(goal.budget_spent / max(goal.budget_units, 1), 1.0)
        rpe = progress_score - expected
        recommendation: Literal["continue", "replan", "pivot", "abandon"] = (
            "pivot" if should_pivot else ("continue" if progress_score > 0.1 else "replan")
        )
        evaluation = GoalEvaluation(
            goal_id=goal.id,
            progress=progress_score,
            observed_vs_forecast=rpe,
            recommendation=recommendation,
            rationale=pivot_reason or f"LLM progress evaluation: {progress_score:.2f}",
            errors=(
                PredictionError(
                    goal_id=goal.id,
                    predicted=expected,
                    observed=progress_score,
                    horizon=1,
                    rpe=rpe,
                ),
            ),
        )

        await self._event_bus.publish(
            Event(
                topic=EventTopic.GOAL_EVALUATED,
                payload={
                    "goal_id": goal.id,
                    "progress_score": evaluation.progress,
                    "should_pivot": evaluation.recommendation == "pivot",
                    "tenant_id": tenant_id,
                },
            )
        )

        return evaluation

    async def should_continue(self, goal: Goal, tenant_id: str) -> bool:
        """Return True if the goal should continue receiving budget."""
        if goal.status in (GoalStatus.COMPLETED, GoalStatus.FAILED, GoalStatus.CANCELLED):
            return False
        if not goal.has_budget:
            return False

        evaluation = await self.evaluate(goal, tenant_id)

        # Continue if making progress or if pivot is suggested (we'll pivot)
        if evaluation.progress > 0.1:
            return True

        # If stalled but pivot suggested, continue to allow pivot
        if evaluation.recommendation == "pivot":
            return True

        # If stalled and no pivot, stop
        return False

    async def propose_pivot(
        self, goal: Goal, evaluation: GoalEvaluation, tenant_id: str
    ) -> GoalProposal | None:
        """Generate a pivot proposal when evaluation suggests a direction change."""
        if evaluation.recommendation != "pivot":
            return None

        # Build prompt for pivot proposal
        plan_text = "\n".join(
            f"  - {step.description} [{step.status.value}]: {step.output or step.error or 'no output'}"
            for step in goal.plan
        )

        prompt = (
            f"Original goal: {goal.statement}\n"
            f"Pivot reason: {evaluation.rationale}\n"
            f"Progress so far: {evaluation.progress:.0%}\n"
            f"Plan executed:\n{plan_text}\n\n"
            "Propose a NEW goal that pivots from the original direction. "
            "The new goal should address the pivot reason while building on progress made. "
            "Return a single goal proposal."
        )

        try:
            structured = await self._llm.extract_structured(
                prompt, _GENERATE_FROM_PATTERNS_SCHEMA, instructions="Generate a single pivot goal proposal."
            )
        except Exception:
            return None

        proposals = structured.get("proposals", [])
        if not proposals:
            return None

        p = proposals[0]
        priority = GoalPriority(p.get("priority", "normal"))
        default_check = (
            GoalCheck(kind="metric", spec=f"progress:{p['statement'][:48]}", baseline=0.0, target=1.0),
        )

        return GoalProposal(
            statement=p["statement"],
            origin=GoalOrigin.SELF_GENERATED,  # pivot is self-generated
            tenant_id=tenant_id,
            owner_id=goal.owner_id,
            suggested_budget=p["suggested_budget"],
            priority=priority,
            rationale=f"Pivot from '{goal.statement}': {evaluation.rationale}. {p['rationale']}",
            parent_goal_id=goal.id,
            checks=default_check,
            metadata={"pivot_from": goal.id, "pivot_reason": evaluation.rationale},
        )


@dataclass
class AutonomousGoalCycleResult:
    """Result of running one autonomous goal generation cycle."""

    pattern_proposals: list[GoalProposal]
    dream_proposals: list[GoalProposal]
    synthesis_proposals: list[GoalProposal]
    total_generated: int


class AutonomousGoalCycleUseCase:
    """
    Runs a complete autonomous goal generation cycle.

    Called periodically (e.g., after dreaming, pattern detection, or on schedule)
    to invent new goals from all autonomous sources. Integrates with the
    SubconsciousCoordinator for seamless autonomous operation.
    """

    def __init__(
        self,
        goal_generator: GoalGeneratorUseCase,
        create_goal_use_case,  # CreateGoalUseCase - avoid circular import
        event_bus: EventBus,
        max_auto_goals_per_cycle: int = 5,
    ) -> None:
        self._goal_generator = goal_generator
        self._create_goal = create_goal_use_case
        self._event_bus = event_bus
        self._max_auto_goals = max_auto_goals_per_cycle

    async def run_cycle(self, tenant_id: str, owner_id: str = "system") -> AutonomousGoalCycleResult:
        """Run one full autonomous goal generation cycle."""
        all_proposals: list[GoalProposal] = []

        # Generate from all sources in parallel-ish (sequential for simplicity)
        pattern_proposals = await self._goal_generator.generate_from_patterns(tenant_id, owner_id)
        all_proposals.extend(pattern_proposals)

        dream_proposals = await self._goal_generator.generate_from_dreams(tenant_id, owner_id)
        all_proposals.extend(dream_proposals)

        synthesis_proposals = await self._goal_generator.generate_from_synthesis(tenant_id, owner_id)
        all_proposals.extend(synthesis_proposals)

        # Sort by priority and take top N
        priority_order = {
            GoalPriority.CRITICAL: 0,
            GoalPriority.HIGH: 1,
            GoalPriority.NORMAL: 2,
            GoalPriority.LOW: 3,
        }
        all_proposals.sort(key=lambda p: priority_order.get(p.priority, 99))

        created_goals = []
        for proposal in all_proposals[: self._max_auto_goals]:
            try:
                # Auto-approve autonomous goals (requires_approval=False)
                goal = await self._create_goal.execute(
                    statement=proposal.statement,
                    tenant_id=tenant_id,
                    owner_id=owner_id,
                    budget_units=proposal.suggested_budget,
                    priority=proposal.priority,
                    requires_approval=False,
                )
                # Tag the goal with its origin
                goal.history.append(
                    GoalEvent(
                        kind="auto_generated",
                        detail=f"origin={proposal.origin.value}, rationale={proposal.rationale}",
                        actor="autonomous_cycle",
                    )
                )
                created_goals.append(goal)
            except Exception:
                # Log but continue with other proposals
                pass

        await self._event_bus.publish(
            Event(
                topic=EventTopic.AUTONOMOUS_CYCLE_COMPLETED,
                payload={
                    "tenant_id": tenant_id,
                    "proposals_generated": len(all_proposals),
                    "goals_created": len(created_goals),
                    "origins": [p.origin.value for p in all_proposals],
                },
            )
        )

        return AutonomousGoalCycleResult(
            pattern_proposals=pattern_proposals,
            dream_proposals=dream_proposals,
            synthesis_proposals=synthesis_proposals,
            total_generated=len(created_goals),
        )
