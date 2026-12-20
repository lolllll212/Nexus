"""Hermetic unit tests for enterprise auth fixes and Redis auth repositories.

Covers:
- Frozen-entity mutation fixes in InMemoryAPIKeyRepository and InMemorySessionRepository
- All 8 Redis auth repositories with shared fake async Redis client
- EnterpriseAuthProvider register/login/MFA/refresh/revoke end-to-end (InMemory & Redis)
- Real JWT role & permission claims (no character-by-character role.value bug)
- EnterprisePermissionService fail-closed sync checks and async membership checks
- Container DI wiring for external vs memory infra backends
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from nexus.domain.auth import (
    APIKey,
    AuditLog,
    Organization,
    OrganizationMember,
    Permission,
    Project,
    ProjectMember,
    Role,
    Session,
    User,
)
from nexus.infrastructure.auth.mfa import MFAService
from nexus.infrastructure.auth.permissions import EnterprisePermissionService
from nexus.infrastructure.auth.provider import EnterpriseAuthProvider
from nexus.infrastructure.auth.redis_repositories import (
    RedisAPIKeyRepository,
    RedisAuditLogRepository,
    RedisOrganizationMemberRepository,
    RedisOrganizationRepository,
    RedisProjectMemberRepository,
    RedisProjectRepository,
    RedisSessionRepository,
    RedisUserRepository,
)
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
from nexus.infrastructure.auth.token_service import HS256TokenService
from nexus.infrastructure.di.container import Config, Container


class _FakeAsyncRedis:
    """In-memory async Redis supporting hashes, sets, and bounded lists."""

    def __init__(self) -> None:
        self.hashes: dict[str, dict[str, str]] = {}
        self.sets: dict[str, set[str]] = {}
        self.lists: dict[str, list[str]] = {}

    async def hset(self, name: str, key: str, value: str) -> None:
        self.hashes.setdefault(name, {})[key] = value

    async def hget(self, name: str, key: str) -> str | None:
        return self.hashes.get(name, {}).get(key)

    async def hdel(self, name: str, key: str) -> int:
        bucket = self.hashes.get(name, {})
        if key in bucket:
            del bucket[key]
            return 1
        return 0

    async def hgetall(self, name: str) -> dict[str, str]:
        return dict(self.hashes.get(name, {}))

    async def sadd(self, name: str, value: str) -> int:
        bucket = self.sets.setdefault(name, set())
        if value in bucket:
            return 0
        bucket.add(value)
        return 1

    async def srem(self, name: str, value: str) -> int:
        bucket = self.sets.get(name, set())
        if value in bucket:
            bucket.remove(value)
            return 1
        return 0

    async def smembers(self, name: str) -> set[str]:
        return set(self.sets.get(name, set()))

    async def lpush(self, name: str, value: str) -> None:
        self.lists.setdefault(name, []).insert(0, value)

    async def ltrim(self, name: str, start: int, end: int) -> None:
        items = self.lists.get(name, [])
        self.lists[name] = items[start : end + 1]

    async def lrange(self, name: str, start: int, end: int) -> list[str]:
        items = self.lists.get(name, [])
        return items[start : end + 1]


def _make_provider(redis: _FakeAsyncRedis | None) -> EnterpriseAuthProvider:
    if redis is None:
        org_member_repo = InMemoryOrganizationMemberRepository()
        return EnterpriseAuthProvider(
            user_repo=InMemoryUserRepository(),
            org_repo=InMemoryOrganizationRepository(),
            org_member_repo=org_member_repo,
            project_repo=InMemoryProjectRepository(),
            project_member_repo=InMemoryProjectMemberRepository(),
            api_key_repo=InMemoryAPIKeyRepository(),
            session_repo=InMemorySessionRepository(),
            audit_repo=InMemoryAuditLogRepository(),
            token_service=HS256TokenService(secret="unit-test-secret-0123456789abcdef"),
            permission_service=EnterprisePermissionService(org_member_repo),
            mfa_service=MFAService(),
        )
    redis_org_member_repo = RedisOrganizationMemberRepository(client=redis)
    return EnterpriseAuthProvider(
        user_repo=RedisUserRepository(client=redis),
        org_repo=RedisOrganizationRepository(client=redis),
        org_member_repo=redis_org_member_repo,
        project_repo=RedisProjectRepository(client=redis),
        project_member_repo=RedisProjectMemberRepository(client=redis),
        api_key_repo=RedisAPIKeyRepository(client=redis),
        session_repo=RedisSessionRepository(client=redis),
        audit_repo=RedisAuditLogRepository(client=redis),
        token_service=HS256TokenService(secret="unit-test-secret-0123456789abcdef"),
        permission_service=EnterprisePermissionService(redis_org_member_repo),
        mfa_service=MFAService(),
    )


@pytest.mark.parametrize("backend", ["memory", "redis"])
async def test_auth_provider_full_lifecycle(backend: str) -> None:
    redis = _FakeAsyncRedis() if backend == "redis" else None
    provider = _make_provider(redis)

    reg = await provider.register(
        email="alice@example.com",
        username="alice",
        password="StrongPassword!123",
        full_name="Alice",
        organization_name="Acme Corp",
    )
    assert reg.success is True
    assert reg.user is not None
    assert reg.access_token and reg.refresh_token
    assert reg.session is not None and reg.session.organization_id is not None

    decoded = provider.token_service.decode_token(reg.access_token)
    assert decoded is not None
    assert decoded.roles == {reg.session.organization_id: "owner"}
    assert "org:read" in (decoded.permissions or [])
    assert "o" not in (decoded.permissions or [])

    login = await provider.authenticate("alice@example.com", "StrongPassword!123")
    assert login.success is True
    assert login.user is not None and login.user.last_login_at is not None

    refreshed = await provider.refresh_token(login.refresh_token or "")
    assert refreshed.success is True
    assert refreshed.access_token and refreshed.refresh_token
    assert refreshed.refresh_token != login.refresh_token
    # Old refresh token must be invalidated after rotation.
    assert (await provider.refresh_token(login.refresh_token or "")).success is False

    # Revoke access token and verify backing session cannot be reused.
    assert await provider.revoke_token(refreshed.access_token or "") is True
    assert await provider.revoke_token(refreshed.access_token or "") is False
    assert (await provider.refresh_token(refreshed.refresh_token or "")).success is False

    # MFA enable -> authenticate requires MFA -> verify -> disable.
    secret, qr_b64 = await provider.enable_mfa(reg.user.id)
    assert secret and qr_b64
    mfa_challenge = await provider.authenticate("alice@example.com", "StrongPassword!123")
    assert mfa_challenge.success is False and mfa_challenge.requires_mfa is True

    code = provider.mfa_service.totp.generate_totp(secret)
    mfa_ok = await provider.verify_mfa(reg.user.id, code)
    assert mfa_ok.success is True
    assert await provider.disable_mfa(reg.user.id) is True

    # Audit log captures lifecycle events.
    audits = await provider.audit_repo.query(user_id=reg.user.id)
    actions = {entry.action for entry in audits}
    assert {"register", "login", "token_revoked", "mfa_enabled", "mfa_success", "mfa_disabled"}.issubset(
        actions
    )


async def test_redis_auth_repos_crud_indexes_revocation_and_bounds() -> None:
    redis = _FakeAsyncRedis()
    users = RedisUserRepository(client=redis)
    orgs = RedisOrganizationRepository(client=redis)
    org_members = RedisOrganizationMemberRepository(client=redis)
    projects = RedisProjectRepository(client=redis)
    project_members = RedisProjectMemberRepository(client=redis)
    keys = RedisAPIKeyRepository(client=redis)
    sessions = RedisSessionRepository(client=redis)
    audits = RedisAuditLogRepository(client=redis, maxlen=2)

    u = await users.create(User(id="u1", email="old@ex.com", username="oldname"))
    assert await users.get_by_email("OLD@ex.com") == u
    u2 = await users.update(replace(u, email="new@ex.com", username="newname"))
    assert await users.get_by_email("old@ex.com") is None
    assert await users.get_by_username("newname") == u2
    assert len(await users.list(filters={"username": "newname"})) == 1
    assert await users.delete("u1") is True
    assert await users.delete("u1") is False

    org = await orgs.create(Organization(id="o1", name="Org", slug="old-slug", owner_id="u1"))
    assert await orgs.get_by_slug("OLD-SLUG") == org
    await orgs.update(replace(org, slug="new-slug"))
    assert await orgs.get_by_slug("old-slug") is None
    assert await orgs.get_by_slug("new-slug") is not None
    assert await orgs.delete("o1") is True

    mem = await org_members.create(
        OrganizationMember(id="m1", organization_id="o1", user_id="u1", role=Role.ADMIN)
    )
    assert await org_members.get_by_org_and_user("o1", "u1") == mem
    assert len(await org_members.get_members("o1")) == 1
    assert len(await org_members.get_user_organizations("u1")) == 1
    await org_members.update(replace(mem, organization_id="o2", user_id="u2"))
    assert await org_members.get_by_org_and_user("o1", "u1") is None
    assert await org_members.get_by_org_and_user("o2", "u2") is not None
    assert await org_members.delete("m1") is True

    await projects.create(Project(id="p1", organization_id="o1", name="P"))
    archived = await projects.create(
        Project(id="p2", organization_id="o1", name="Old", archived_at=datetime.utcnow())
    )
    assert [p.id for p in await projects.get_by_org("o1")] == ["p1"]
    assert {p.id for p in await projects.get_by_org("o1", include_archived=True)} == {"p1", archived.id}
    assert await projects.delete("p1") is True

    pm = await project_members.create(
        ProjectMember(id="pm1", project_id="p2", user_id="u1", role=Role.DEVELOPER)
    )
    assert await project_members.get_members("p2") == [pm]
    assert await project_members.get_user_projects("u1") == [pm]
    assert await project_members.delete("pm1") is True

    key = await keys.create(APIKey(id="k1", key_hash="h1", organization_id="o1", user_id="u1"))
    assert await keys.get_by_hash("h1") == key
    assert await keys.revoke("k1") is True
    assert await keys.revoke("k1") is False
    assert await keys.get_by_hash("h1") is None

    now = datetime.utcnow()
    s_live = await sessions.create(
        Session(
            id="s1", user_id="u1", access_token="a1", refresh_token="r1", expires_at=now + timedelta(hours=1)
        )
    )
    s_keep = await sessions.create(
        Session(
            id="s2", user_id="u1", access_token="a2", refresh_token="r2", expires_at=now + timedelta(hours=1)
        )
    )
    await sessions.create(
        Session(
            id="s3",
            user_id="u1",
            access_token="a3",
            refresh_token="r3",
            expires_at=now - timedelta(minutes=1),
        )
    )
    assert await sessions.cleanup_expired() == 1
    assert await sessions.get_by_access_token("a3") is None
    assert await sessions.revoke_user_sessions("u1", except_session=s_keep.id) == 1
    assert await sessions.get_by_access_token(s_live.access_token) is None
    assert await sessions.get_by_access_token(s_keep.access_token) is not None

    for idx in range(4):
        await audits.create(
            AuditLog(
                id=f"aud{idx}",
                organization_id="o1",
                action=f"act{idx}",
                created_at=now + timedelta(seconds=idx),
            )
        )
    logs = await audits.query(organization_id="o1")
    assert [entry.id for entry in logs] == ["aud3", "aud2"]


@pytest.mark.parametrize("repo_cls", [InMemorySessionRepository, RedisSessionRepository])
async def test_session_repo_revoke_and_cleanup_handle_frozen_entities(repo_cls: type) -> None:
    repo = repo_cls(client=_FakeAsyncRedis()) if repo_cls is RedisSessionRepository else repo_cls()
    now = datetime.utcnow()
    s = await repo.create(
        Session(
            id="sx",
            user_id="ux",
            access_token="ax",
            refresh_token="rx",
            expires_at=now - timedelta(seconds=5),
        )
    )
    assert await repo.cleanup_expired() == 1
    fetched = await repo.get_by_id(s.id)
    assert fetched is not None and fetched.revoked_at is not None


async def test_api_key_inmemory_revoke_handles_frozen_entity() -> None:
    repo = InMemoryAPIKeyRepository()
    await repo.create(APIKey(id="k1", key_hash="hash1", organization_id="o1", user_id="u1"))
    assert await repo.revoke("k1") is True
    assert await repo.revoke("k1") is False


async def test_permission_service_fail_closed_and_async_resolution() -> None:
    repo = RedisOrganizationMemberRepository(client=_FakeAsyncRedis())
    svc = EnterprisePermissionService(repo)
    user = User(id="u1", email="u1@ex.com", username="u1")

    assert svc.check_permission(user, Permission.ADMIN_SYSTEM, "o1") is False
    assert svc.check_permission_any_org(user, Permission.ADMIN_SYSTEM) is False

    await repo.create(OrganizationMember(id="m1", organization_id="o1", user_id="u1", role=Role.OWNER))
    await repo.create(
        OrganizationMember(id="m2", organization_id="o2", user_id="u1", role=Role.ADMIN, is_active=False)
    )
    assert await svc.resolve_user_roles("u1") == {"o1": Role.OWNER}
    assert await svc.check_permission_async("u1", Permission.ADMIN_SYSTEM, "o1") is True
    assert await svc.check_permission_async("u1", Permission.ORG_READ, "o2") is False
    assert await svc.check_permission_async("u1", Permission.ORG_READ, "o3") is False


def test_container_wires_redis_and_inmemory_auth_repositories(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NEXUS_API_KEYS", '{"test-key":"tenant-a"}')

    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "external")
    ext = Container(Config()).auth_provider
    assert isinstance(ext, EnterpriseAuthProvider)
    assert isinstance(ext.user_repo, RedisUserRepository)
    assert isinstance(ext.org_repo, RedisOrganizationRepository)
    assert isinstance(ext.org_member_repo, RedisOrganizationMemberRepository)
    assert isinstance(ext.project_repo, RedisProjectRepository)
    assert isinstance(ext.project_member_repo, RedisProjectMemberRepository)
    assert isinstance(ext.api_key_repo, RedisAPIKeyRepository)
    assert isinstance(ext.session_repo, RedisSessionRepository)
    assert isinstance(ext.audit_repo, RedisAuditLogRepository)

    monkeypatch.setenv("NEXUS_INFRA_BACKEND", "memory")
    mem = Container(Config()).auth_provider
    assert isinstance(mem, EnterpriseAuthProvider)
    assert isinstance(mem.user_repo, InMemoryUserRepository)
    assert isinstance(mem.org_repo, InMemoryOrganizationRepository)
    assert isinstance(mem.org_member_repo, InMemoryOrganizationMemberRepository)
    assert isinstance(mem.project_repo, InMemoryProjectRepository)
    assert isinstance(mem.project_member_repo, InMemoryProjectMemberRepository)
    assert isinstance(mem.api_key_repo, InMemoryAPIKeyRepository)
    assert isinstance(mem.session_repo, InMemorySessionRepository)
    assert isinstance(mem.audit_repo, InMemoryAuditLogRepository)
