"""Security tests verifying OpenCode+ PermissionPolicyEngine live gate translation semantics."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from nexus.domain.opencode_plus import PermissionRule, build_live_gate_policy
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
