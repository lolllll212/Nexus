"""
Enterprise Authentication Provider.

Implements the AuthProvider port with JWT, sessions, and MFA.
"""

from __future__ import annotations

import secrets
from dataclasses import replace
from datetime import datetime, timedelta

from nexus.domain.auth import (
    ROLE_PERMISSIONS,
    AuditLog,
    Organization,
    OrganizationMember,
    Role,
    Session,
    User,
)
from nexus.domain.ports.auth import (
    APIKeyRepository,
    AuditLogRepository,
    AuthProvider,
    AuthResult,
    OrganizationMemberRepository,
    OrganizationRepository,
    PermissionService,
    ProjectMemberRepository,
    ProjectRepository,
    SessionRepository,
    TokenService,
    UserRepository,
)
from nexus.infrastructure.auth.mfa import MFAService
from nexus.infrastructure.auth.password import hash_password, verify_password
from nexus.infrastructure.auth.token_service import TokenPayload


class EnterpriseAuthProvider(AuthProvider):
    """Enterprise authentication provider with JWT, sessions, and MFA."""

    def __init__(
        self,
        user_repo: UserRepository,
        org_repo: OrganizationRepository,
        org_member_repo: OrganizationMemberRepository,
        project_repo: ProjectRepository,
        project_member_repo: ProjectMemberRepository,
        api_key_repo: APIKeyRepository,
        session_repo: SessionRepository,
        audit_repo: AuditLogRepository,
        token_service: TokenService,
        permission_service: PermissionService,
        mfa_service: MFAService,
        access_token_ttl: int = 3600,
        refresh_token_ttl: int = 604800,
    ) -> None:
        self.user_repo = user_repo
        self.org_repo = org_repo
        self.org_member_repo = org_member_repo
        self.project_repo = project_repo
        self.project_member_repo = project_member_repo
        self.api_key_repo = api_key_repo
        self.session_repo = session_repo
        self.audit_repo = audit_repo
        self.token_service = token_service
        self.permission_service = permission_service
        self.mfa_service = mfa_service
        self.access_token_ttl = access_token_ttl
        self.refresh_token_ttl = refresh_token_ttl

    async def _create_session(
        self,
        user: User,
        organization_id: str | None = None,
        device_id: str | None = None,
        device_name: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> tuple[Session, str, str]:
        """Create a new session and tokens."""
        memberships = await self.org_member_repo.get_user_organizations(user.id)
        roles: dict[str, Role] = {m.organization_id: m.role for m in memberships if m.is_active}
        if not roles:
            roles = self.permission_service.get_user_roles(user.id)
        role_claims = {org_id: role.value for org_id, role in roles.items()}
        permissions: set[str] = set()
        for role in roles.values():
            permissions.update(p.value for p in ROLE_PERMISSIONS.get(role, set()))

        payload = TokenPayload(
            sub=user.id,
            org_id=organization_id,
            roles=role_claims,
            permissions=sorted(permissions),
            session_id=f"ses_{secrets.token_hex(16)}",
            exp=int((datetime.utcnow() + timedelta(seconds=self.access_token_ttl)).timestamp()),
            iat=int(datetime.utcnow().timestamp()),
            type="access",
        )

        access_token = self.token_service.create_access_token(payload)
        refresh_token = self.token_service.create_refresh_token(payload)

        session = Session(
            user_id=user.id,
            organization_id=organization_id,
            device_id=device_id,
            device_name=device_name,
            ip_address=ip_address,
            user_agent=user_agent,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=datetime.utcnow() + timedelta(seconds=self.refresh_token_ttl),
        )

        session = await self.session_repo.create(session)
        return session, access_token, refresh_token

    async def _log_audit(
        self,
        action: str,
        resource_type: str,
        resource_id: str | None = None,
        user_id: str | None = None,
        organization_id: str | None = None,
        old_values: dict | None = None,
        new_values: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
        success: bool = True,
        error_message: str | None = None,
    ):
        """Log audit event."""
        log = AuditLog(
            organization_id=organization_id,
            user_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            old_values=old_values,
            new_values=new_values,
            ip_address=ip_address,
            user_agent=user_agent,
            success=success,
            error_message=error_message,
        )
        await self.audit_repo.create(log)

    async def authenticate(
        self,
        email: str,
        password: str,
        organization_id: str | None = None,
        device_id: str | None = None,
        device_name: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResult:
        """Authenticate user with email/password."""
        user = await self.user_repo.get_by_email(email)
        if not user:
            await self._log_audit(
                "login_failed",
                "user",
                user_id=None,
                organization_id=organization_id,
                ip_address=ip_address,
                user_agent=user_agent,
                success=False,
                error_message="User not found",
            )
            return AuthResult(success=False, error="Invalid credentials")

        if not user.is_active:
            return AuthResult(success=False, error="Account deactivated")

        if not verify_password(user.password_hash, password):
            await self._log_audit(
                "login_failed",
                "user",
                user_id=user.id,
                organization_id=organization_id,
                ip_address=ip_address,
                user_agent=user_agent,
                success=False,
                error_message="Invalid password",
            )
            return AuthResult(success=False, error="Invalid credentials")

        # Check MFA
        if user.mfa_enabled:
            return AuthResult(
                success=False,
                error="MFA required",
                requires_mfa=True,
                mfa_methods=["totp", "backup_codes"],
            )

        # Create session
        session, access_token, refresh_token = await self._create_session(
            user, organization_id, device_id, device_name, ip_address, user_agent
        )

        # Update last login
        user = replace(user, last_login_at=datetime.utcnow())
        await self.user_repo.update(user)

        await self._log_audit(
            "login",
            "user",
            resource_id=user.id,
            user_id=user.id,
            organization_id=organization_id,
            ip_address=ip_address,
            user_agent=user_agent,
            success=True,
        )

        return AuthResult(
            success=True,
            user=user,
            session=session,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=session.expires_at,
        )

    async def register(
        self,
        email: str,
        username: str,
        password: str,
        full_name: str | None = None,
        organization_name: str | None = None,
        device_id: str | None = None,
        device_name: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResult:
        """Register a new user."""
        # Check if user exists
        if await self.user_repo.get_by_email(email):
            return AuthResult(success=False, error="Email already registered")

        if await self.user_repo.get_by_username(username):
            return AuthResult(success=False, error="Username already taken")

        # Create user
        user = User(
            email=email,
            username=username,
            full_name=full_name,
            password_hash=hash_password(password),
            is_verified=False,  # Would send verification email in production
        )
        user = await self.user_repo.create(user)

        # Create organization if provided
        organization_id = None
        if organization_name:
            org = Organization(
                name=organization_name,
                slug=organization_name.lower().replace(" ", "-"),
                owner_id=user.id,
            )
            org = await self.org_repo.create(org)

            # Add user as owner
            member = OrganizationMember(
                organization_id=org.id,
                user_id=user.id,
                role=Role.OWNER,
                joined_at=datetime.utcnow(),
            )
            await self.org_member_repo.create(member)
            organization_id = org.id

        # Create session
        session, access_token, refresh_token = await self._create_session(
            user, organization_id, device_id, device_name, ip_address, user_agent
        )

        await self._log_audit(
            "register",
            "user",
            resource_id=user.id,
            user_id=user.id,
            organization_id=organization_id,
            ip_address=ip_address,
            user_agent=user_agent,
            success=True,
        )

        return AuthResult(
            success=True,
            user=user,
            session=session,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=session.expires_at,
        )

    async def refresh_token(
        self,
        refresh_token: str,
        device_id: str | None = None,
        device_name: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResult:
        """Refresh access token using refresh token."""
        # Decode refresh token
        payload = self.token_service.decode_token(refresh_token)
        if not payload or payload.type != "refresh":
            return AuthResult(success=False, error="Invalid refresh token")

        # Check session exists and is valid
        session = await self.session_repo.get_by_refresh_token(refresh_token)
        if not session or session.revoked_at or session.expires_at < datetime.utcnow():
            return AuthResult(success=False, error="Session expired or revoked")

        # Get user
        user = await self.user_repo.get_by_id(payload.sub)
        if not user or not user.is_active:
            return AuthResult(success=False, error="User not found or inactive")

        # Create new tokens
        new_payload = TokenPayload(
            sub=user.id,
            org_id=payload.org_id,
            roles=payload.roles,
            permissions=payload.permissions,
            session_id=session.id,
            exp=int((datetime.utcnow() + timedelta(seconds=self.access_token_ttl)).timestamp()),
            iat=int(datetime.utcnow().timestamp()),
            type="access",
        )

        new_access_token = self.token_service.create_access_token(new_payload)
        new_refresh_token = self.token_service.create_refresh_token(new_payload)

        # Update session
        session = replace(
            session,
            access_token=new_access_token,
            refresh_token=new_refresh_token,
            expires_at=datetime.utcnow() + timedelta(seconds=self.refresh_token_ttl),
            last_activity_at=datetime.utcnow(),
            device_id=device_id or session.device_id,
            device_name=device_name or session.device_name,
            ip_address=ip_address or session.ip_address,
            user_agent=user_agent or session.user_agent,
        )

        await self.session_repo.update(session)

        return AuthResult(
            success=True,
            user=user,
            session=session,
            access_token=new_access_token,
            refresh_token=new_refresh_token,
            expires_at=session.expires_at,
        )

    async def verify_mfa(
        self,
        user_id: str,
        code: str,
        method: str = "totp",
        organization_id: str | None = None,
        device_id: str | None = None,
        device_name: str | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuthResult:
        """Verify MFA code."""
        user = await self.user_repo.get_by_id(user_id)
        if not user or not user.mfa_enabled:
            return AuthResult(success=False, error="MFA not enabled")

        if method == "totp":
            if not user.mfa_secret:
                return AuthResult(success=False, error="MFA not configured")
            result = self.mfa_service.verify_totp(user.mfa_secret, code)
            if not result.success:
                await self._log_audit(
                    "mfa_failed",
                    "user",
                    resource_id=user.id,
                    user_id=user.id,
                    organization_id=organization_id,
                    ip_address=ip_address,
                    user_agent=user_agent,
                    success=False,
                    error_message="Invalid TOTP code",
                )
                return AuthResult(success=False, error="Invalid code")
        elif method == "backup_codes":
            # In real implementation, verify against stored hashed backup codes
            return AuthResult(success=False, error="Backup codes not implemented")
        else:
            return AuthResult(success=False, error="Unknown MFA method")

        # MFA successful - create session
        session, access_token, refresh_token = await self._create_session(
            user, organization_id, device_id, device_name, ip_address, user_agent
        )

        await self._log_audit(
            "mfa_success",
            "user",
            resource_id=user.id,
            user_id=user.id,
            organization_id=organization_id,
            ip_address=ip_address,
            user_agent=user_agent,
            success=True,
        )

        return AuthResult(
            success=True,
            user=user,
            session=session,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=session.expires_at,
        )

    async def revoke_token(self, access_token: str) -> bool:
        """Revoke an access token by revoking its backing session."""
        session = await self.session_repo.get_by_access_token(access_token)
        if not session:
            return False
        revoked = await self.session_repo.revoke(session.id)
        if revoked:
            await self._log_audit(
                "token_revoked",
                "session",
                resource_id=session.id,
                user_id=session.user_id,
                organization_id=session.organization_id,
                success=True,
            )
        return revoked

    async def enable_mfa(self, user_id: str, method: str = "totp") -> tuple[str, str]:
        """Enable MFA for a user."""
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            raise ValueError("User not found")

        if method == "totp":
            setup_result = self.mfa_service.setup_totp(user_id, user.email)
            # Save secret to user
            user = replace(user, mfa_secret=setup_result.secret, mfa_enabled=True)
            await self.user_repo.update(user)

            await self._log_audit(
                "mfa_enabled",
                "user",
                resource_id=user_id,
                user_id=user_id,
                success=True,
            )

            return setup_result.secret, setup_result.qr_code_base64
        else:
            raise ValueError(f"Unsupported MFA method: {method}")

    async def disable_mfa(self, user_id: str) -> bool:
        """Disable MFA for a user."""
        user = await self.user_repo.get_by_id(user_id)
        if not user:
            return False

        user = replace(user, mfa_secret=None, mfa_enabled=False)
        await self.user_repo.update(user)

        await self._log_audit(
            "mfa_disabled",
            "user",
            resource_id=user_id,
            user_id=user_id,
            success=True,
        )

        return True
