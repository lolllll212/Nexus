"""Upgraded Permission Policy Engine inspired by opencode-dev permission/policy.ts.

Upgrades over opencode-dev:
- Full audit trace naming the exact layer & rule that decided allow/ask/deny.
- TTL- and usage-bounded ephemeral session grants (prevents runaway approvals).
- Hard-floor sensitive-path guard blocking ``.env*``, keys, and traversal even under blanket allow.
- Risk-tier classification (low / medium / high / critical).
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
import time
from dataclasses import dataclass, field
from typing import Any, Literal

Effect = Literal["allow", "ask", "deny"]
RiskTier = Literal["low", "medium", "high", "critical"]

PATH_ACTIONS = frozenset({"external_directory", "read", "edit", "delete", "write"})
SHELL_ACTIONS = frozenset({"shell", "bash", "execute"})
EXPLICIT_ACTIONS = frozenset({"artifact_publish", "tool_promote", "git_push", "env_write"})
_WINDOWS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|//|\\\\)")
_SENSITIVE_PATH_TOKENS = (".env", "id_rsa", ".pem", ".key", "secrets/")
_SHELL_ENV_RE = re.compile(r"(?:^|[\s\"'=/\\:;|<>(&])\.env(?:\.[a-z0-9_-]+)?(?=$|[\s\"'/\\:;|<>&)])")
_SHELL_CRED_RE = re.compile(
    r"(?:^|[\s\"'=/\\:;|<>(&])"
    r"(?:(?:\.ssh|secrets)/"
    r"|(?:id_rsa|id_ed25519|id_ecdsa|id_dsa|\.npmrc|\.pypirc|credentials\.json"
    r"|\.aws/credentials|[^\s\"'/\\:;|<>&)]+\.(?:pem|key|pfx|p12|kdbx))"
    r"(?=$|[\s\"'/\\:;|<>&)]))"
)
_SHELL_TRAVERSAL_RE = re.compile(r"(?:^|[\s\"'=/\\:;|<>(&])\.\.(?=/|$|[\s\"'/\\:;|<>&)])")
_SHELL_HOME_RE = re.compile(
    r"(?:^|[\s\"'=<>])~(?:/|$|\s)|\$home(?:/|\b)|%(?:userprofile|appdata|localappdata)%"
)
_SHELL_WIN_ABS_RE = re.compile(r"(?:^|[\s\"'=<>])([A-Za-z]:/[^\s\"'|;&<>]*)")
_SHELL_POSIX_ABS_RE = re.compile(
    r"(?:^|[\s\"'=<>])"
    r"(/(?:etc|root|home|users|var|proc|sys|boot|dev|tmp|opt|mnt|media)(?:/[^\s\"'|;&<>]*)?)"
    r"(?=$|[\s\"'|;&<>])"
)


def _is_universal(pattern: str) -> bool:
    return bool(re.fullmatch(r"\*+(?: \*)?", pattern.strip()))


def _ignores_case(action: str, resource: str, *, case_insensitive: bool | None = None) -> bool:
    if case_insensitive is not None:
        return case_insensitive
    if action in PATH_ACTIONS and _WINDOWS_PATH_RE.match(resource):
        return True
    return action in PATH_ACTIONS and ("\\" in resource)


def _wildcard_match(text: str, pattern: str, *, ignore_case: bool = False) -> bool:
    t = text.replace("\\", "/")
    p = pattern.replace("\\", "/")
    if ignore_case:
        t = t.lower()
        p = p.lower()
    if p.endswith(" *"):
        base = p[:-2]
        if t == base:
            return True
    return fnmatch.fnmatchcase(t, p)


def _is_sensitive_path(resource: str) -> bool:
    norm = resource.replace("\\", "/").lower()
    if "../" in norm or norm.startswith(".."):
        return True
    return any(tok in norm for tok in _SENSITIVE_PATH_TOKENS)


def _is_under_root(candidate: str, root: str) -> bool:
    cand = candidate.replace("\\", "/")
    base = root.replace("\\", "/")
    if _WINDOWS_PATH_RE.match(cand) or _WINDOWS_PATH_RE.match(base):
        cand = cand.lower()
        base = base.lower()
    cand_norm = posixpath.normpath(cand)
    base_norm = posixpath.normpath(base)
    if base_norm != "/":
        base_norm = base_norm.rstrip("/")
    return cand_norm == base_norm or cand_norm.startswith(base_norm + "/")


def find_shell_sensitive_target(command: str, *, workspace_root: str | None = None) -> str | None:
    """Return a short violation reason if a shell command targets sensitive paths or escapes root."""
    norm = command.replace("\\", "/")
    low = norm.lower()
    if _SHELL_ENV_RE.search(low):
        return "command references sensitive .env file"
    if _SHELL_CRED_RE.search(low):
        return "command references sensitive credential/key material"
    if _SHELL_TRAVERSAL_RE.search(low):
        return "command traverses outside workspace root via '..'"
    if _SHELL_HOME_RE.search(low):
        return "command references user home directory outside workspace root"

    for match in _SHELL_WIN_ABS_RE.finditer(norm):
        cand = match.group(1).rstrip(").,;")
        if workspace_root is None or not _is_under_root(cand, workspace_root):
            return f"command targets path outside workspace root ('{cand}')"

    for match in _SHELL_POSIX_ABS_RE.finditer(low):
        cand = match.group(1).rstrip(").,;")
        if cand == "/dev/null":
            continue
        if workspace_root is None or not _is_under_root(cand, workspace_root):
            return f"command targets path outside workspace root ('{cand}')"

    return None


def _risk_for(action: str, resource: str, *, workspace_root: str | None = None) -> RiskTier:
    low = action.lower()
    if low in SHELL_ACTIONS and find_shell_sensitive_target(resource, workspace_root=workspace_root):
        return "critical"
    if _is_sensitive_path(resource) or low in {"git_push", "env_write"}:
        return "critical"
    if low in EXPLICIT_ACTIONS or low in SHELL_ACTIONS:
        return "high"
    if low in {"edit", "write", "external_directory"}:
        return "medium"
    return "low"


@dataclass
class PermissionRule:
    action: str
    resource: str = "*"
    effect: Effect = "ask"
    layer: str = "default"
    expires_at: float | None = None
    max_uses: int | None = None
    uses: int = 0
    note: str = ""

    def is_active(self, now: float) -> bool:
        if self.expires_at is not None and now >= self.expires_at:
            return False
        if self.max_uses is not None and self.uses >= self.max_uses:
            return False
        return True

    def matches(self, action: str, resource: str, *, case_insensitive: bool | None = None) -> bool:
        if self.effect == "allow" and self.action != action and action in EXPLICIT_ACTIONS:
            return False
        ignore_case = _ignores_case(action, resource, case_insensitive=case_insensitive)
        if not _wildcard_match(action, self.action, ignore_case=ignore_case):
            return False
        return _wildcard_match(resource, self.resource, ignore_case=ignore_case)

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "resource": self.resource,
            "effect": self.effect,
            "layer": self.layer,
            "expires_at": self.expires_at,
            "max_uses": self.max_uses,
            "uses": self.uses,
            "note": self.note,
        }


@dataclass(frozen=True)
class PermissionDecision:
    effect: Effect
    action: str
    resource: str
    risk: RiskTier
    matched_rule: dict[str, Any] | None
    reason: str
    audit_trace: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "effect": self.effect,
            "action": self.action,
            "resource": self.resource,
            "risk": self.risk,
            "matched_rule": self.matched_rule,
            "reason": self.reason,
            "audit_trace": list(self.audit_trace),
        }


class PermissionPolicyEngine:
    """Composable ``override`` (last-match-wins) + ``fallback`` (ask-settling) engine."""

    def __init__(
        self,
        *,
        override_layers: list[tuple[str, list[PermissionRule]]] | None = None,
        fallback_rules: list[PermissionRule] | None = None,
    ) -> None:
        self._override_layers = list(override_layers or [])
        self._fallback_rules = list(fallback_rules or [])

    def add_override_layer(self, name: str, rules: list[PermissionRule]) -> None:
        for rule in rules:
            rule.layer = name
        self._override_layers.append((name, list(rules)))

    def add_fallback_rules(self, rules: list[PermissionRule]) -> None:
        for rule in rules:
            if not rule.layer or rule.layer == "default":
                rule.layer = "saved_approval"
        self._fallback_rules.extend(rules)

    def evaluate(
        self,
        action: str,
        resource: str = "*",
        *,
        now: float | None = None,
        case_insensitive: bool | None = None,
        consume: bool = True,
        workspace_root: str | None = None,
    ) -> PermissionDecision:
        ts = time.time() if now is None else now
        risk = _risk_for(action, resource, workspace_root=workspace_root)
        trace: list[str] = []

        # Ordered last-match-wins across override layers.
        winner: PermissionRule | None = None
        for layer_name, rules in self._override_layers:
            for rule in rules:
                if not rule.is_active(ts):
                    trace.append(f"skip expired/exhausted {layer_name}:{rule.action}({rule.resource})")
                    continue
                if rule.matches(action, resource, case_insensitive=case_insensitive):
                    winner = rule
                    trace.append(f"match {layer_name}:{rule.action}({rule.resource})->{rule.effect}")

        # Shell sensitive-target hard floor: blocks .env, credentials, traversal,
        # and out-of-workspace absolute paths even under ask or blanket allow.
        if action.lower() in SHELL_ACTIONS:
            shell_violation = find_shell_sensitive_target(resource, workspace_root=workspace_root)
            if shell_violation is not None:
                trace.append(f"hard_floor blocked shell sensitive target ({shell_violation})")
                return PermissionDecision(
                    effect="deny",
                    action=action,
                    resource=resource,
                    risk="critical",
                    matched_rule=winner.as_dict() if winner is not None else None,
                    reason=f"Shell command denied: {shell_violation}",
                    audit_trace=tuple(trace),
                )

        # Sensitive-path hard floor: blanket allow never grants .env/keys/traversal.
        if (
            winner is not None
            and winner.effect == "allow"
            and action in PATH_ACTIONS
            and _is_sensitive_path(resource)
            and _is_universal(winner.resource)
        ):
            trace.append(f"hard_floor blocked blanket allow on sensitive path '{resource}'")
            return PermissionDecision(
                effect="deny",
                action=action,
                resource=resource,
                risk="critical",
                matched_rule=winner.as_dict(),
                reason=f"Blanket allow denied on sensitive path '{resource}'",
                audit_trace=tuple(trace),
            )

        effect: Effect = winner.effect if winner is not None else "ask"
        if effect == "ask":
            # Fallback only settles `ask` (never overrides explicit deny/allow).
            for rule in reversed(self._fallback_rules):
                if not rule.is_active(ts):
                    continue
                if rule.matches(action, resource, case_insensitive=case_insensitive):
                    winner = rule
                    effect = rule.effect
                    trace.append(f"fallback {rule.layer}:{rule.action}({rule.resource})->{rule.effect}")
                    break

        if consume and winner is not None and winner.max_uses is not None:
            winner.uses += 1

        reason = (
            f"Decided by {winner.layer} rule ({winner.action} -> {winner.resource})"
            if winner is not None
            else "No matching rule; defaulting to ask"
        )
        return PermissionDecision(
            effect=effect,
            action=action,
            resource=resource,
            risk=risk,
            matched_rule=winner.as_dict() if winner is not None else None,
            reason=reason,
            audit_trace=tuple(trace),
        )


def build_live_gate_policy() -> PermissionPolicyEngine:
    """Strict fail-closed policy for live tool approval gates.

    Unlike the demo ``build_default_nexus_policy()``, NO mutating action
    (``edit``, ``write``, ``delete``, ``shell``) is auto-allowed on workspace
    paths — every mutation returns ``ask`` and falls through to the existing
    human-approval queue unless explicitly granted via a bounded session rule.
    """
    return PermissionPolicyEngine(
        override_layers=[
            (
                "defaults",
                [
                    PermissionRule(action="read", resource="*", effect="allow"),
                    PermissionRule(action="search", resource="*", effect="allow"),
                    PermissionRule(action="edit", resource="*", effect="ask"),
                    PermissionRule(action="write", resource="*", effect="ask"),
                    PermissionRule(action="delete", resource="*", effect="ask"),
                    PermissionRule(action="shell", resource="*", effect="ask"),
                    PermissionRule(action="artifact_publish", resource="*", effect="ask"),
                    PermissionRule(action="tool_promote", resource="*", effect="ask"),
                    PermissionRule(action="git_push", resource="*", effect="ask"),
                    PermissionRule(action="env_write", resource="*", effect="deny"),
                ],
            )
        ]
    )


def build_default_nexus_policy() -> PermissionPolicyEngine:
    """Interactive demo/inspector policy (NOT for live mutation approval gates)."""
    return PermissionPolicyEngine(
        override_layers=[
            (
                "defaults",
                [
                    PermissionRule(action="read", resource="*", effect="allow"),
                    PermissionRule(action="search", resource="*", effect="allow"),
                    PermissionRule(action="edit", resource="src/**", effect="allow"),
                    PermissionRule(action="edit", resource="tests/**", effect="allow"),
                    PermissionRule(action="edit", resource="web/**", effect="allow"),
                    PermissionRule(action="shell", resource="*", effect="ask"),
                    PermissionRule(action="artifact_publish", resource="*", effect="ask"),
                    PermissionRule(action="tool_promote", resource="*", effect="ask"),
                    PermissionRule(action="git_push", resource="*", effect="ask"),
                    PermissionRule(action="env_write", resource="*", effect="deny"),
                ],
            )
        ]
    )
