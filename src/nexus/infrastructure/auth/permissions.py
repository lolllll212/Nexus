"""
Permission Service Implementation.

Checks user permissions based on roles and organization membership.
"""

from __future__ import annotations

from nexus.domain.auth import (
    ROLE_PERMISSIONS,
    OrganizationMember,
    Permission,
    Role,
    User,
)
from nexus.domain.ports.auth import OrganizationMemberRepository, PermissionService


class EnterprisePermissionService(PermissionService):
    """Enterprise permission service backed by an OrganizationMemberRepository port."""

    def __init__(self, org_member_repo: OrganizationMemberRepository):
        self.org_member_repo = org_member_repo

    async def _get_user_memberships(self, user_id: str) -> list[OrganizationMember]:
        """Get all organization memberships for a user."""
        return await self.org_member_repo.get_user_organizations(user_id)

    async def resolve_user_roles(self, user_id: str) -> dict[str, Role]:
        """Resolve active organization roles for a user from the repository."""
        memberships = await self._get_user_memberships(user_id)
        return {m.organization_id: m.role for m in memberships if m.is_active}

    async def check_permission_async(self, user_id: str, permission: Permission, org_id: str) -> bool:
        """Fail-closed permission check against persisted organization membership."""
        member = await self.org_member_repo.get_by_org_and_user(org_id, user_id)
        if not member or not member.is_active:
            return False
        return role_has_permission(member.role, permission)

    def check_permission(self, user: User, permission: Permission, org_id: str) -> bool:
        """Sync fail-closed check (use ``check_permission_async`` for repo lookup)."""
        return user.has_permission(permission, {})

    def check_permission_any_org(self, user: User, permission: Permission) -> bool:
        """Sync fail-closed check across organizations."""
        return user.has_permission(permission, {})

    def get_user_roles(self, user_id: str) -> dict[str, Role]:
        """Sync fallback (use ``resolve_user_roles`` for async repo lookup)."""
        return {}

    def get_user_permissions(self, user_id: str, org_id: str) -> set[Permission]:
        """Sync fallback (use ``check_permission_async`` for async repo lookup)."""
        return set()


def get_role_permissions(role: Role) -> set[Permission]:
    """Get permissions for a role."""
    return ROLE_PERMISSIONS.get(role, set())


def role_has_permission(role: Role, permission: Permission) -> bool:
    """Check if a role has a specific permission."""
    return permission in get_role_permissions(role)


def get_highest_role(roles: list[Role]) -> Role:
    """Get the highest role from a list."""
    hierarchy = [
        Role.OWNER,
        Role.ADMIN,
        Role.DEVELOPER,
        Role.MEMBER,
        Role.VIEWER,
        Role.ANONYMOUS,
    ]
    for role in hierarchy:
        if role in roles:
            return role
    return Role.ANONYMOUS
