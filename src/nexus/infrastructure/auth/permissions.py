"""
Permission Service Implementation.

Checks user permissions based on roles and organization membership.
"""

from __future__ import annotations

from typing import Any

from nexus.domain.auth import (
    OrganizationMember,
    Permission,
    Role,
    Role as RoleEnum,
    User,
)
from nexus.domain.ports.auth import PermissionService
from nexus.infrastructure.auth.repositories import InMemoryOrganizationMemberRepository


class EnterprisePermissionService(PermissionService):
    """Enterprise permission service."""

    def __init__(self, org_member_repo: InMemoryOrganizationMemberRepository):
        self.org_member_repo = org_member_repo

    async def _get_user_memberships(self, user_id: str) -> list[OrganizationMember]:
        """Get all organization memberships for a user."""
        return await self.org_member_repo.get_user_organizations(user_id)

    def check_permission(self, user: User, permission: Permission, org_id: str) -> bool:
        """Check if user has specific permission in an organization."""
        # In a real implementation, this would check the user's role in the org
        # For now, we check if user has the permission in any org
        return user.has_permission(permission, {})

    def check_permission_any_org(self, user: User, permission: Permission) -> bool:
        """Check if user has permission in any organization."""
        # This would check across all user's organizations
        return True  # Simplified for now

    def get_user_roles(self, user_id: str) -> dict[str, Role]:
        """Get user's roles across all organizations."""
        # In a real implementation, this would query the org member repo
        return {}

    def get_user_permissions(self, user_id: str, org_id: str) -> set[Permission]:
        """Get all permissions for a user in an organization."""
        # In a real implementation, this would compute from role
        return set()


# Role permission mapping (from domain)
ROLE_PERMISSIONS = {
    Role.OWNER: set(Permission),
    Role.ADMIN: {
        Permission.ORG_READ,
        Permission.ORG_UPDATE,
        Permission.ORG_MANAGE_MEMBERS,
        Permission.ORG_MANAGE_BILLING,
        Permission.PROJECT_CREATE,
        Permission.PROJECT_READ,
        Permission.PROJECT_UPDATE,
        Permission.PROJECT_DELETE,
        Permission.PROJECT_SHARE,
        Permission.CONV_CREATE,
        Permission.CONV_READ,
        Permission.CONV_UPDATE,
        Permission.CONV_DELETE,
        Permission.CONV_SHARE,
        Permission.CONV_EXPORT,
        Permission.TOOL_EXECUTE,
        Permission.TOOL_CREATE,
        Permission.TOOL_INSTALL,
        Permission.SKILL_INSTALL,
        Permission.SKILL_CREATE,
        Permission.MEMORY_READ,
        Permission.MEMORY_WRITE,
        Permission.MEMORY_DELETE,
        Permission.MEMORY_SEARCH,
        Permission.ADMIN_USERS,
        Permission.ADMIN_ANALYTICS,
        Permission.ADMIN_AUDIT,
        Permission.API_KEY_CREATE,
        Permission.API_KEY_READ,
        Permission.API_KEY_REVOKE,
    },
    Role.DEVELOPER: {
        Permission.ORG_READ,
        Permission.PROJECT_CREATE,
        Permission.PROJECT_READ,
        Permission.PROJECT_UPDATE,
        Permission.PROJECT_SHARE,
        Permission.CONV_CREATE,
        Permission.CONV_READ,
        Permission.CONV_UPDATE,
        Permission.CONV_SHARE,
        Permission.CONV_EXPORT,
        Permission.TOOL_EXECUTE,
        Permission.TOOL_CREATE,
        Permission.TOOL_INSTALL,
        Permission.SKILL_INSTALL,
        Permission.MEMORY_READ,
        Permission.MEMORY_WRITE,
        Permission.MEMORY_SEARCH,
        Permission.API_KEY_CREATE,
        Permission.API_KEY_READ,
    },
    Role.MEMBER: {
        Permission.ORG_READ,
        Permission.PROJECT_READ,
        Permission.PROJECT_UPDATE,
        Permission.CONV_CREATE,
        Permission.CONV_READ,
        Permission.CONV_UPDATE,
        Permission.CONV_SHARE,
        Permission.TOOL_EXECUTE,
        Permission.TOOL_INSTALL,
        Permission.SKILL_INSTALL,
        Permission.MEMORY_READ,
        Permission.MEMORY_SEARCH,
    },
    Role.VIEWER: {
        Permission.ORG_READ,
        Permission.PROJECT_READ,
        Permission.CONV_READ,
        Permission.CONV_SHARE,
        Permission.MEMORY_READ,
        Permission.MEMORY_SEARCH,
    },
    Role.SYSTEM: set(Permission),
    Role.ANONYMOUS: set(),
}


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