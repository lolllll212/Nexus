"""
Enterprise Authentication Infrastructure.

Exports all auth infrastructure components.
"""

from nexus.infrastructure.auth.mfa import MFAService, MFASetupResult, MFAVerificationResult, TOTPService
from nexus.infrastructure.auth.password import (
    PasswordManager,
    check_password_strength,
    get_password_manager,
    hash_password,
    verify_password,
)
from nexus.infrastructure.auth.permissions import (
    EnterprisePermissionService,
    get_highest_role,
    get_role_permissions,
    role_has_permission,
)
from nexus.infrastructure.auth.provider import EnterpriseAuthProvider
from nexus.infrastructure.auth.repositories import (
    InMemoryAPIKeyRepository,
    InMemoryAuditLogRepository,
    InMemoryOrganizationMemberRepository,
    InMemoryOrganizationRepository,
    InMemoryProjectMemberRepository,
    InMemoryProjectRepository,
    InMemorySessionRepository,
    InMemoryUserRepository,
)
from nexus.infrastructure.auth.token_service import HS256TokenService, JWTTokenService

__all__ = [
    # Password
    "PasswordManager",
    "hash_password",
    "verify_password",
    "check_password_strength",
    "get_password_manager",
    # MFA
    "TOTPService",
    "MFAService",
    "MFASetupResult",
    "MFAVerificationResult",
    # Token
    "JWTTokenService",
    "HS256TokenService",
    # Permissions
    "EnterprisePermissionService",
    "get_role_permissions",
    "role_has_permission",
    "get_highest_role",
    # Provider
    "EnterpriseAuthProvider",
    # Repositories
    "InMemoryUserRepository",
    "InMemoryOrganizationRepository",
    "InMemoryOrganizationMemberRepository",
    "InMemoryProjectRepository",
    "InMemoryProjectMemberRepository",
    "InMemoryAPIKeyRepository",
    "InMemorySessionRepository",
    "InMemoryAuditLogRepository",
]
