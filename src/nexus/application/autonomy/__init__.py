"""Autonomy application use cases - explicit goals and guarded self-improvement."""

from nexus.application.autonomy.drive_kernel import HomeostaticDriveKernel
from nexus.application.autonomy.goal_check_runner import (
    GoalCheckRunnerUseCase,
    GoalCheckSuiteRunnerUseCase,
)
from nexus.application.autonomy.goal_evaluator import RPEGoalEvaluator
from nexus.application.autonomy.goal_generator import (
    AutonomousGoalCycleResult,
    AutonomousGoalCycleUseCase,
    GoalEvaluatorUseCase,
    GoalGeneratorUseCase,
)
from nexus.application.autonomy.goal_pivot import (
    GoalPivotUseCase,
    LLMPivotProposer,
    PivotProposer,
    PivotResult,
)
from nexus.application.autonomy.goal_screener import (
    GoalScreener,
    ScreenGate,
    ScreenResult,
    ScreeningReport,
    ScreenedProposal,
)
from nexus.application.autonomy.goal_selector import BasalGangliaGoalSelector
from nexus.application.autonomy.goal_shadow import (
    DryRunResult,
    GoalShadowUseCase,
)
from nexus.application.autonomy.goals import (
    ApproveGoalUseCase,
    AutonomyLoopUseCase,
    CancelGoalUseCase,
    CreateGoalUseCase,
    CreateGoalFromProposalUseCase,
    GetGoalUseCase,
    GoalEvaluationUseCase,
    ListGoalsUseCase,
    StepExecutor,
    StepOutcome,
)
from nexus.application.autonomy.metrics import (
    AutonomyDriftAuditor,
    AutonomyDriftReport,
    AutonomyMetrics,
    AutonomyMetricsPort,
    build_autonomy_metrics,
    build_drift_auditor,
)

__all__ = [
    "ApproveGoalUseCase",
    "AutonomousGoalCycleResult",
    "AutonomousGoalCycleUseCase",
    "AutonomyDriftAuditor",
    "AutonomyDriftReport",
    "AutonomyLoopUseCase",
    "AutonomyMetrics",
    "AutonomyMetricsPort",
    "CancelGoalUseCase",
    "CreateGoalUseCase",
    "CreateGoalFromProposalUseCase",
    "DryRunResult",
    "GoalCheckRunnerUseCase",
    "GoalCheckSuiteRunnerUseCase",
    "GoalEvaluatorUseCase",
    "GoalEvaluationUseCase",
    "GoalGeneratorUseCase",
    "GoalPivotUseCase",
    "GoalScreener",
    "GoalShadowUseCase",
    "GetGoalUseCase",
    "LLMPivotProposer",
    "ListGoalsUseCase",
    "PivotProposer",
    "PivotResult",
    "ScreenGate",
    "ScreenResult",
    "ScreenedProposal",
    "ScreeningReport",
    "StepExecutor",
    "StepOutcome",
    "build_autonomy_metrics",
    "build_drift_auditor",
]
