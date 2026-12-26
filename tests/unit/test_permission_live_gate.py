"""Security tests verifying OpenCode+ PermissionPolicyEngine live gate translation semantics."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import pytest

from nexus.domain.opencode_plus import (
    PermissionPolicyEngine,
    PermissionRule,
    build_live_gate_policy,
    find_shell_sensitive_target,
)
from nexus.infrastructure.adapters.execution import extended_tools as et


class _AlwaysAllowAutonomy:
    async def require_approval(self, action: str, actor: str, tenant_id: str = "default") -> bool:
        return True


class _AlwaysDenyAutonomy:
    async def require_approval(self, action: str, actor: str, tenant_id: str = "default") -> bool:
        return False


async def test_live_gate_never_auto_allows_workspace_mutations():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_AlwaysDenyAutonomy())
        et.set_permission_policy(build_live_gate_policy())
        blocked = await et._require_file_tool_approval("edit_file", Path("src/nexus/app.py"))
        assert blocked is not None
        assert blocked["approval_required"] is True
        assert blocked.get("denied_by_policy") is not True
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


async def test_live_gate_deny_blocks_even_when_autonomy_allows():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_AlwaysAllowAutonomy())
        engine = build_live_gate_policy()
        engine.add_override_layer("session", [PermissionRule(action="*", resource="*", effect="allow")])
        et.set_permission_policy(engine)
        blocked = await et._require_file_tool_approval("edit_file", Path("/tmp/app/.env"))
        assert blocked is not None
        assert blocked["denied_by_policy"] is True
        assert blocked["risk"] == "critical"
        assert any("hard_floor" in step for step in blocked["audit_trace"])
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


async def test_live_gate_fails_closed_when_no_autonomy_policy():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(None)
        engine = build_live_gate_policy()
        engine.add_override_layer(
            "session", [PermissionRule(action="edit", resource="*", effect="allow", max_uses=1)]
        )
        et.set_permission_policy(engine)
        blocked = await et._require_file_tool_approval("edit_file", Path("src/nexus/a.py"))
        assert blocked is not None
        assert blocked["approval_required"] is True
        assert "no policy configured" in blocked["error"]
        # Fail-closed rejection must not burn a bounded session grant.
        assert engine.evaluate("edit", "src/nexus/a.py", consume=False).effect == "allow"
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


async def test_live_gate_stateful_session_grant_consumes_max_uses():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_AlwaysDenyAutonomy())
        engine = build_live_gate_policy()
        engine.add_override_layer(
            "session",
            [PermissionRule(action="edit", resource="src/**", effect="allow", max_uses=1)],
        )
        et.set_permission_policy(engine)
        first = await et._require_file_tool_approval("edit_file", Path("src/nexus/demo.py"))
        assert first is None
        second = await et._require_file_tool_approval("edit_file", Path("src/nexus/demo.py"))
        assert second is not None
        assert second["approval_required"] is True
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


@pytest.mark.parametrize(
    "command",
    [
        "echo SECRET=1 > .env",
        "cat .env.local",
        "tee -a config/.env",
        "type secrets/api.txt",
        "cat .ssh/config",
        "cat cert.pem",
        "cat ~/.ssh/id_rsa",
        "cat ../outside.txt",
        "cat /etc/passwd",
        r"type C:\Windows\System32\drivers\etc\hosts",
    ],
)
async def test_shell_gate_denies_sensitive_and_out_of_workspace_commands(command: str):
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_AlwaysAllowAutonomy())
        engine = build_live_gate_policy()
        engine.add_override_layer("session", [PermissionRule(action="*", resource="*", effect="allow")])
        et.set_permission_policy(engine)
        blocked = await et.EXTENDED_HANDLERS["run_shell"]({"command": command})
        assert blocked["denied_by_policy"] is True
        assert blocked["approval_required"] is False
        assert blocked["returncode"] == -1
        assert blocked["risk"] == "critical"
        assert any("hard_floor" in step for step in blocked["audit_trace"])
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


async def test_shell_gate_defaults_to_ask_under_live_gate_policy():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_AlwaysDenyAutonomy())
        et.set_permission_policy(build_live_gate_policy())
        blocked = await et._require_shell_tool_approval(
            "echo hello", "tool:run_shell:abc", "tool:run_shell"
        )
        assert blocked is not None
        assert blocked["approval_required"] is True
        assert blocked.get("denied_by_policy") is not True
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


async def test_shell_gate_fails_closed_without_consuming_session_grant():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(None)
        engine = build_live_gate_policy()
        engine.add_override_layer(
            "session",
            [PermissionRule(action="shell", resource="echo *", effect="allow", max_uses=1)],
        )
        et.set_permission_policy(engine)
        blocked = await et._require_shell_tool_approval(
            "echo hello", "tool:run_shell:abc", "tool:run_shell"
        )
        assert blocked is not None
        assert blocked["approval_required"] is True
        assert "no autonomy policy" in blocked["stderr"].lower()
        assert engine.evaluate("shell", "echo hello", consume=False).effect == "allow"
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


async def test_shell_gate_session_allowlist_consumes_and_defaults_allow_still_asks():
    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_AlwaysDenyAutonomy())
        # A `defaults` allow rule must NOT bypass require_approval for shell.
        defaults_allow = PermissionPolicyEngine(
            override_layers=[
                ("defaults", [PermissionRule(action="shell", resource="git status*", effect="allow")])
            ]
        )
        et.set_permission_policy(defaults_allow)
        still_asked = await et._require_shell_tool_approval(
            "git status", "tool:run_shell:def", "tool:run_shell"
        )
        assert still_asked is not None
        assert still_asked["approval_required"] is True

        # An explicit bounded session grant allows once, then falls back to ask.
        engine = build_live_gate_policy()
        engine.add_override_layer(
            "session",
            [PermissionRule(action="shell", resource="git status*", effect="allow", max_uses=1)],
        )
        et.set_permission_policy(engine)
        first = await et._require_shell_tool_approval(
            "git status", "tool:run_shell:def", "tool:run_shell"
        )
        assert first is None
        second = await et._require_shell_tool_approval(
            "git status", "tool:run_shell:def", "tool:run_shell"
        )
        assert second is not None
        assert second["approval_required"] is True
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)


def test_shell_sensitive_target_avoids_benign_false_positives():
    assert find_shell_sensitive_target("echo environment", workspace_root="C:/repo") is None
    assert find_shell_sensitive_target("git diff main..HEAD", workspace_root="C:/repo") is None
    assert find_shell_sensitive_target("echo ok 2>/dev/null", workspace_root="C:/repo") is None
    assert (
        find_shell_sensitive_target("pytest C:/repo/tests/unit", workspace_root="C:/repo") is None
    )


@pytest.mark.parametrize("exc_cls", [NameError, TypeError, AttributeError])
async def test_approval_gates_reraise_programming_errors(exc_cls: type[Exception]):
    class _BrokenAutonomy:
        async def require_approval(self, action: str, actor: str, tenant_id: str = "default") -> bool:
            raise exc_cls("boom")

    prev_auto = et.get_autonomy_policy()
    prev_perm = et.get_permission_policy()
    try:
        et.set_autonomy_policy(_BrokenAutonomy())
        et.set_permission_policy(build_live_gate_policy())
        with pytest.raises(exc_cls, match="boom"):
            await et._require_file_tool_approval("edit_file", Path("src/nexus/app.py"))
        with pytest.raises(exc_cls, match="boom"):
            await et._require_shell_tool_approval(
                "echo hello", "tool:run_shell:abc", "tool:run_shell"
            )
    finally:
        et.set_autonomy_policy(prev_auto)
        et.set_permission_policy(prev_perm)
