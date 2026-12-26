"""OpenCode+ domain primitives adapted and upgraded from opencode-dev."""

from nexus.domain.opencode_plus.context_classifier import (
    ContextUsageReport,
    analyze_context_usage,
    classify_message_bucket,
    estimate_tokens,
)
from nexus.domain.opencode_plus.instruction_loader import (
    DEFAULT_INSTRUCTION_FILENAMES,
    DiscoveredInstruction,
    discover_instructions,
    scan_instruction_warnings,
)
from nexus.domain.opencode_plus.patch_engine import (
    PATCH_CONTEXT_LINES,
    PatchAnalysis,
    analyze_patch,
    count_patch,
    generate_unified_diff,
    split_git_patch,
)
from nexus.domain.opencode_plus.permission_policy import (
    EXPLICIT_ACTIONS,
    PATH_ACTIONS,
    PermissionDecision,
    PermissionPolicyEngine,
    PermissionRule,
    build_default_nexus_policy,
    build_live_gate_policy,
    find_shell_sensitive_target,
)

__all__ = [
    "ContextUsageReport",
    "DEFAULT_INSTRUCTION_FILENAMES",
    "DiscoveredInstruction",
    "EXPLICIT_ACTIONS",
    "PATCH_CONTEXT_LINES",
    "PATH_ACTIONS",
    "PatchAnalysis",
    "PermissionDecision",
    "PermissionPolicyEngine",
    "PermissionRule",
    "analyze_context_usage",
    "analyze_patch",
    "build_default_nexus_policy",
    "build_live_gate_policy",
    "classify_message_bucket",
    "count_patch",
    "discover_instructions",
    "find_shell_sensitive_target",
    "estimate_tokens",
    "generate_unified_diff",
    "scan_instruction_warnings",
    "split_git_patch",
]
