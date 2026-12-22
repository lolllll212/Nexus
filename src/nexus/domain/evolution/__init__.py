"""Evolution v2 domain primitives: Capability Manifest, Challenger Gate, Skill Lineage."""

from nexus.domain.evolution.capability_manifest import CapabilityManifest, validate_manifest
from nexus.domain.evolution.challenger_gate import (
    DEFAULT_FUZZ_CORPUS,
    ChallengerVerdict,
    analyze_source_taint,
    run_challenger_gate,
)
from nexus.domain.evolution.skill_lineage import SkillLineageLedger, SkillMutationRecord

__all__ = [
    "CapabilityManifest",
    "ChallengerVerdict",
    "DEFAULT_FUZZ_CORPUS",
    "SkillLineageLedger",
    "SkillMutationRecord",
    "analyze_source_taint",
    "run_challenger_gate",
    "validate_manifest",
]
