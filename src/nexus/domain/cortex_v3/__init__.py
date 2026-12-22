"""Cortex v3 domain primitives: typed parallel DAG, Artifact Arena, 4-tier Compute Arbiter."""

from nexus.domain.cortex_v3.arena import ArtifactArena, ArtifactRef
from nexus.domain.cortex_v3.compute_arbiter import (
    ArbiterDecision,
    ArbiterRequest,
    ComputeTier,
    TieredComputeArbiter,
)
from nexus.domain.cortex_v3.dag import DagNode, DagValidationError, ExecutionDag, resolve_params

__all__ = [
    "ArbiterDecision",
    "ArbiterRequest",
    "ArtifactArena",
    "ArtifactRef",
    "ComputeTier",
    "DagNode",
    "DagValidationError",
    "ExecutionDag",
    "TieredComputeArbiter",
    "resolve_params",
]
