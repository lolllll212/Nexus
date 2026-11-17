"""
GoalScreener - gates that filter proposals before they become active goals.

Screening gates (in order):
1. Verifiability: has at least one executable GoalCheck
2. Value of Information: estimated information gain per budget unit
3. Reversibility/Blast Radius: can we undo? what's the worst case?
4. Redundancy: similarity vs active goals (embedding cosine)
5. Non-interference: priority ledger vs standing commitments
6. Provenance Complete: origin, checks, rationale all present

Only goals passing ALL gates reach SCREENED status.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from nexus.domain.entities.goal import Goal, GoalCheck, GoalOrigin, GoalPriority, GoalProposal, GoalStatus
from nexus.domain.ports.llm_provider import EmbeddingProvider
from nexus.domain.ports.goal_repository import GoalRepository
from nexus.domain.ports.memory_repository import MemoryRepository


class ScreenGate(Enum):
    """Screening gate identifiers."""

    VERIFIABILITY = "verifiability"
    VALUE_OF_INFORMATION = "value_of_information"
    REVERSIBILITY = "reversibility"
    REDUNDANCY = "redundancy"
    NON_INTERFERENCE = "non_interference"
    PROVENANCE = "provenance"


@dataclass(frozen=True)
class ScreenResult:
    """Result of a single screening gate."""

    gate: ScreenGate
    passed: bool
    score: float  # 0.0 - 1.0, how well it passed
    detail: str


@dataclass
class ScreeningReport:
    """Complete screening report for a proposal."""

    proposal: GoalProposal
    results: tuple[ScreenResult, ...]
    overall_passed: bool = False
    overall_score: float = 0.0

    def __post_init__(self):
        self.overall_passed = all(r.passed for r in self.results)
        if self.results:
            self.overall_score = sum(r.score for r in self.results) / len(self.results)
        else:
            self.overall_score = 0.0


class GoalScreener:
    """
    Screens goal proposals through all gates.
    Only proposals passing all gates can become active goals.
    """

    def __init__(
        self,
        goal_repo: GoalRepository,
        memory_repo: MemoryRepository,
        embedder: EmbeddingProvider,
        similarity_threshold: float = 0.85,
        min_voi_score: float = 0.3,
        max_blast_radius: str = "reversible",  # "reversible" | "bounded" | "any"
    ) -> None:
        self._goal_repo = goal_repo
        self._memory_repo = memory_repo
        self._embedder = embedder
        self._similarity_threshold = similarity_threshold
        self._min_voi_score = min_voi_score
        self._max_blast_radius = max_blast_radius

    async def screen(self, proposal: GoalProposal, tenant_id: str) -> ScreeningReport:
        """Run all screening gates on a proposal."""
        results = []

        # Gate 1: Verifiability - must have executable checks
        results.append(await self._gate_verifiability(proposal))

        # Gate 2: Value of Information
        results.append(await self._gate_voi(proposal, tenant_id))

        # Gate 3: Reversibility/Blast Radius
        results.append(await self._gate_reversibility(proposal))

        # Gate 4: Redundancy - check against active goals
        results.append(await self._gate_redundancy(proposal, tenant_id))

        # Gate 5: Non-interference - check priority ledger
        results.append(await self._gate_non_interference(proposal, tenant_id))

        # Gate 6: Provenance Complete
        results.append(await self._gate_provenance(proposal))

        return ScreeningReport(proposal=proposal, results=tuple(results))

    async def _gate_verifiability(self, proposal: GoalProposal) -> ScreenResult:
        """Must have at least one executable GoalCheck."""
        if not proposal.checks:
            return ScreenResult(
                gate=ScreenGate.VERIFIABILITY,
                passed=False,
                score=0.0,
                detail="No GoalChecks declared - goal cannot be evaluated",
            )

        # Verify each check has valid spec
        valid_checks = 0
        for check in proposal.checks:
            if check.spec and check.spec.strip():
                valid_checks += 1

        if valid_checks == 0:
            return ScreenResult(
                gate=ScreenGate.VERIFIABILITY,
                passed=False,
                score=0.0,
                detail="No valid check specs",
            )

        score = valid_checks / len(proposal.checks)
        return ScreenResult(
            gate=ScreenGate.VERIFIABILITY,
            passed=True,
            score=score,
            detail=f"{valid_checks}/{len(proposal.checks)} checks have valid specs",
        )

    async def _gate_voi(self, proposal: GoalProposal, tenant_id: str) -> ScreenResult:
        """
        Estimate Value of Information: bits of uncertainty reduced per budget unit.
        Simple heuristic: more checks + higher target difficulty + lower baseline = higher VOI.
        """
        if not proposal.checks:
            return ScreenResult(
                gate=ScreenGate.VALUE_OF_INFORMATION,
                passed=False,
                score=0.0,
                detail="No checks to measure information gain",
            )

        # Heuristic VOI score
        check_count = len(proposal.checks)
        avg_target = sum(c.target for c in proposal.checks) / len(proposal.checks)
        avg_baseline = sum(c.baseline for c in proposal.checks) / len(proposal.checks)

        # Higher target, lower baseline, more checks = higher VOI
        voi_score = (check_count * 0.1) + (avg_target * 0.5) + ((1.0 - avg_baseline) * 0.4)
        voi_score = min(max(voi_score, 0.0), 1.0)

        passed = voi_score >= self._min_voi_score

        return ScreenResult(
            gate=ScreenGate.VALUE_OF_INFORMATION,
            passed=passed,
            score=voi_score,
            detail=f"VOI={voi_score:.2f} (threshold={self._min_voi_score}) checks={check_count} target={avg_target:.2f} baseline={avg_baseline:.2f}",
        )

    async def _gate_reversibility(self, proposal: GoalProposal) -> ScreenResult:
        """
        Assess blast radius from statement and metadata.
        Heuristic: file writes, deployments, deletions = high blast radius.
        """
        statement = proposal.statement.lower()
        metadata = proposal.metadata

        # High-risk keywords
        high_risk = ["delete", "drop", "remove", "destroy", "deploy", "push", "publish", "production", "prod"]
        medium_risk = ["write", "create", "update", "modify", "change", "migrate"]

        high_count = sum(1 for kw in high_risk if kw in statement)
        medium_count = sum(1 for kw in medium_risk if kw in statement)

        # Check metadata for explicit blast radius
        explicit_radius = metadata.get("blast_radius", "").lower()

        if explicit_radius == "irreversible" or high_count >= 2:
            blast = "irreversible"
        elif explicit_radius == "bounded" or high_count >= 1 or medium_count >= 3:
            blast = "bounded"
        else:
            blast = "reversible"

        # Score: reversible=1.0, bounded=0.5, irreversible=0.0
        blast_scores = {"reversible": 1.0, "bounded": 0.5, "irreversible": 0.0}
        score = blast_scores.get(blast, 0.5)

        # Check against configured max
        max_allowed = {"reversible": 1.0, "bounded": 0.5, "any": 0.0}.get(self._max_blast_radius, 0.5)
        passed = score >= max_allowed

        return ScreenResult(
            gate=ScreenGate.REVERSIBILITY,
            passed=passed,
            score=score,
            detail=f"blast_radius={blast} (score={score:.2f}, max_allowed={max_allowed}) high_risk={high_count} medium_risk={medium_count}",
        )

    async def _gate_redundancy(self, proposal: GoalProposal, tenant_id: str) -> ScreenResult:
        """Check similarity against active goals using embeddings."""
        active_goals = await self._goal_repo.list_active(tenant_id=tenant_id, limit=50)

        if not active_goals:
            return ScreenResult(
                gate=ScreenGate.REDUNDANCY,
                passed=True,
                score=1.0,
                detail="No active goals to compare against",
            )

        # Get embedding for proposal
        try:
            prop_embedding = await self._embedder.embed(proposal.statement)
        except Exception:
            return ScreenResult(
                gate=ScreenGate.REDUNDANCY,
                passed=True,  # Fail open if embedding fails
                score=1.0,
                detail="Embedding failed - skipping redundancy check",
            )

        max_similarity = 0.0
        most_similar = None

        for goal in active_goals:
            try:
                goal_embedding = await self._embedder.embed(goal.statement)
                similarity = self._cosine_similarity(prop_embedding, goal_embedding)
                if similarity > max_similarity:
                    max_similarity = similarity
                    most_similar = goal.id
            except Exception:
                continue

        passed = max_similarity < self._similarity_threshold
        score = 1.0 - max_similarity

        return ScreenResult(
            gate=ScreenGate.REDUNDANCY,
            passed=passed,
            score=score,
            detail=f"max_similarity={max_similarity:.3f} (threshold={self._similarity_threshold}) vs goal {most_similar}",
        )

    async def _gate_non_interference(self, proposal: GoalProposal, tenant_id: str) -> ScreenResult:
        """
        Check against priority ledger / standing commitments.
        For now: ensure we don't exceed max active goals for priority.
        """
        active_goals = await self._goal_repo.list_active(tenant_id=tenant_id, limit=100)

        # Count by priority
        priority_counts = {}
        for goal in active_goals:
            priority_counts[goal.priority] = priority_counts.get(goal.priority, 0) + 1

        # Proposed priority
        proposed_priority = proposal.priority

        # Limits per priority (configurable)
        limits = {
            GoalPriority.CRITICAL: 2,
            GoalPriority.HIGH: 5,
            GoalPriority.NORMAL: 10,
            GoalPriority.LOW: 20,
        }

        current = priority_counts.get(proposed_priority, 0)
        limit = limits.get(proposed_priority, 10)

        passed = current < limit
        score = max(0.0, 1.0 - (current / max(limit, 1)))

        return ScreenResult(
            gate=ScreenGate.NON_INTERFERENCE,
            passed=passed,
            score=score,
            detail=f"priority={proposed_priority.value} active={current}/{limit}",
        )

    async def _gate_provenance(self, proposal: GoalProposal) -> ScreenResult:
        """Verify all provenance fields are complete."""
        checks = [
            ("origin", bool(proposal.origin)),
            ("statement", bool(proposal.statement and proposal.statement.strip())),
            ("rationale", bool(proposal.rationale and proposal.rationale.strip())),
            ("checks", len(proposal.checks) > 0),
            ("budget", proposal.suggested_budget > 0),
            ("ttl", proposal.ttl_days > 0),
            ("pivot_budget", proposal.pivot_budget >= 0),
        ]

        passed_count = sum(1 for _, ok in checks if ok)
        total = len(checks)
        score = passed_count / total

        failed = [name for name, ok in checks if not ok]
        detail = "complete" if not failed else f"missing: {', '.join(failed)}"

        return ScreenResult(
            gate=ScreenGate.PROVENANCE,
            passed=passed_count == total,
            score=score,
            detail=detail,
        )

    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        """Compute cosine similarity between two vectors."""
        if len(a) != len(b) or len(a) == 0:
            return 0.0

        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a) ** 0.5
        norm_b = sum(y * y for y in b) ** 0.5

        if norm_a == 0 or norm_b == 0:
            return 0.0

        return dot / (norm_a * norm_b)


@dataclass
class ScreenedProposal:
    """A proposal that has passed screening."""

    proposal: GoalProposal
    report: ScreeningReport
    screened_at: float = 0.0  # timestamp