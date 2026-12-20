"""Redis-backed Enterprise Auth Repositories for multi-replica deployments.

Implements all eight auth repository ports from ``nexus.domain.ports.auth``
with lazy ``redis.asyncio`` connection setup and optional ``client=`` injection
for hermetic unit tests.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime
from typing import Any

from nexus.domain.auth import (
    APIKey,
    AuditLog,
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
    Role,
    Session,
    User,
)
from nexus.domain.ports.auth import (
    APIKeyRepository,
    AuditLogRepository,
    OrganizationMemberRepository,
    OrganizationRepository,
    ProjectMemberRepository,
    ProjectRepository,
    SessionRepository,
    UserRepository,
)


def _dt_to_iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _iso_to_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _pair_key(first: str, second: str) -> str:
    return f"{len(first)}:{first}:{second}"


def _filter_items(items: list[Any], filters: dict | None) -> list[Any]:
    if not filters:
        return items
    for key, value in filters.items():
        items = [item for item in items if getattr(item, key, None) == value]
    return items


class _BaseRedisAuthRepository:
    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        client: Any | None = None,
    ) -> None:
        self._redis_url = redis_url
        self._client = client

    async def _redis(self) -> Any:
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client


def _user_to_json(user: User) -> str:
    return json.dumps(
        {
            "id": user.id,
            "email": user.email,
            "username": user.username,
            "full_name": user.full_name,
            "avatar_url": user.avatar_url,
            "password_hash": user.password_hash,
            "is_active": user.is_active,
            "is_verified": user.is_verified,
            "mfa_enabled": user.mfa_enabled,
            "mfa_secret": user.mfa_secret,
            "created_at": user.created_at.isoformat(),
            "updated_at": user.updated_at.isoformat(),
            "last_login_at": _dt_to_iso(user.last_login_at),
            "metadata": dict(user.metadata),
        }
    )


def _user_from_json(raw: str) -> User:
    d = json.loads(raw)
    return User(
        id=d["id"],
        email=d["email"],
        username=d["username"],
        full_name=d.get("full_name"),
        avatar_url=d.get("avatar_url"),
        password_hash=d.get("password_hash", ""),
        is_active=bool(d.get("is_active", True)),
        is_verified=bool(d.get("is_verified", False)),
        mfa_enabled=bool(d.get("mfa_enabled", False)),
        mfa_secret=d.get("mfa_secret"),
        created_at=datetime.fromisoformat(d["created_at"]),
        updated_at=datetime.fromisoformat(d["updated_at"]),
        last_login_at=_iso_to_dt(d.get("last_login_at")),
        metadata=dict(d.get("metadata") or {}),
    )


def _org_to_json(org: Organization) -> str:
    return json.dumps(
        {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "description": org.description,
            "logo_url": org.logo_url,
            "owner_id": org.owner_id,
            "plan": org.plan,
            "max_users": org.max_users,
            "max_projects": org.max_projects,
            "max_conversations_per_project": org.max_conversations_per_project,
            "settings": dict(org.settings),
            "created_at": org.created_at.isoformat(),
            "updated_at": org.updated_at.isoformat(),
            "is_active": org.is_active,
        }
    )


def _org_from_json(raw: str) -> Organization:
    d = json.loads(raw)
    return Organization(
        id=d["id"],
        name=d.get("name", ""),
        slug=d.get("slug", ""),
        description=d.get("description"),
        logo_url=d.get("logo_url"),
        owner_id=d.get("owner_id", ""),
        plan=d.get("plan", "free"),
        max_users=int(d.get("max_users", 10)),
        max_projects=int(d.get("max_projects", 5)),
        max_conversations_per_project=int(d.get("max_conversations_per_project", 100)),
        settings=dict(d.get("settings") or {}),
        created_at=datetime.fromisoformat(d["created_at"]),
        updated_at=datetime.fromisoformat(d["updated_at"]),
        is_active=bool(d.get("is_active", True)),
    )


def _org_member_to_json(member: OrganizationMember) -> str:
    return json.dumps(
        {
            "id": member.id,
            "organization_id": member.organization_id,
            "user_id": member.user_id,
            "role": member.role.value,
            "invited_by": member.invited_by,
            "invited_at": member.invited_at.isoformat(),
            "joined_at": _dt_to_iso(member.joined_at),
            "is_active": member.is_active,
        }
    )


def _org_member_from_json(raw: str) -> OrganizationMember:
    d = json.loads(raw)
    return OrganizationMember(
        id=d["id"],
        organization_id=d["organization_id"],
        user_id=d["user_id"],
        role=Role(d["role"]),
        invited_by=d.get("invited_by"),
        invited_at=datetime.fromisoformat(d["invited_at"]),
        joined_at=_iso_to_dt(d.get("joined_at")),
        is_active=bool(d.get("is_active", True)),
    )


def _project_to_json(project: Project) -> str:
    return json.dumps(
        {
            "id": project.id,
            "organization_id": project.organization_id,
            "name": project.name,
            "description": project.description,
            "visibility": project.visibility,
            "owner_id": project.owner_id,
            "settings": dict(project.settings),
            "created_at": project.created_at.isoformat(),
            "updated_at": project.updated_at.isoformat(),
            "archived_at": _dt_to_iso(project.archived_at),
        }
    )


def _project_from_json(raw: str) -> Project:
    d = json.loads(raw)
    return Project(
        id=d["id"],
        organization_id=d.get("organization_id", ""),
        name=d.get("name", ""),
        description=d.get("description"),
        visibility=d.get("visibility", "private"),
        owner_id=d.get("owner_id", ""),
        settings=dict(d.get("settings") or {}),
        created_at=datetime.fromisoformat(d["created_at"]),
        updated_at=datetime.fromisoformat(d["updated_at"]),
        archived_at=_iso_to_dt(d.get("archived_at")),
    )


def _project_member_to_json(member: ProjectMember) -> str:
    return json.dumps(
        {
            "id": member.id,
            "project_id": member.project_id,
            "user_id": member.user_id,
            "role": member.role.value,
            "joined_at": member.joined_at.isoformat(),
        }
    )


def _project_member_from_json(raw: str) -> ProjectMember:
    d = json.loads(raw)
    return ProjectMember(
        id=d["id"],
        project_id=d["project_id"],
        user_id=d["user_id"],
        role=Role(d["role"]),
        joined_at=datetime.fromisoformat(d["joined_at"]),
    )


def _api_key_to_json(key: APIKey) -> str:
    return json.dumps(
        {
            "id": key.id,
            "name": key.name,
            "key_hash": key.key_hash,
            "key_prefix": key.key_prefix,
            "organization_id": key.organization_id,
            "user_id": key.user_id,
            "scopes": list(key.scopes),
            "expires_at": _dt_to_iso(key.expires_at),
            "last_used_at": _dt_to_iso(key.last_used_at),
            "created_at": key.created_at.isoformat(),
            "revoked_at": _dt_to_iso(key.revoked_at),
        }
    )


def _api_key_from_json(raw: str) -> APIKey:
    d = json.loads(raw)
    return APIKey(
        id=d["id"],
        name=d.get("name", ""),
        key_hash=d.get("key_hash", ""),
        key_prefix=d.get("key_prefix", ""),
        organization_id=d.get("organization_id", ""),
        user_id=d.get("user_id", ""),
        scopes=list(d.get("scopes") or []),
        expires_at=_iso_to_dt(d.get("expires_at")),
        last_used_at=_iso_to_dt(d.get("last_used_at")),
        created_at=datetime.fromisoformat(d["created_at"]),
        revoked_at=_iso_to_dt(d.get("revoked_at")),
    )


def _session_to_json(session: Session) -> str:
    return json.dumps(
        {
            "id": session.id,
            "user_id": session.user_id,
            "organization_id": session.organization_id,
            "device_id": session.device_id,
            "device_name": session.device_name,
            "ip_address": session.ip_address,
            "user_agent": session.user_agent,
            "access_token": session.access_token,
            "refresh_token": session.refresh_token,
            "expires_at": session.expires_at.isoformat(),
            "created_at": session.created_at.isoformat(),
            "last_activity_at": session.last_activity_at.isoformat(),
            "revoked_at": _dt_to_iso(session.revoked_at),
        }
    )


def _session_from_json(raw: str) -> Session:
    d = json.loads(raw)
    return Session(
        id=d["id"],
        user_id=d["user_id"],
        organization_id=d.get("organization_id"),
        device_id=d.get("device_id"),
        device_name=d.get("device_name"),
        ip_address=d.get("ip_address"),
        user_agent=d.get("user_agent"),
        access_token=d.get("access_token", ""),
        refresh_token=d.get("refresh_token", ""),
        expires_at=datetime.fromisoformat(d["expires_at"]),
        created_at=datetime.fromisoformat(d["created_at"]),
        last_activity_at=datetime.fromisoformat(d["last_activity_at"]),
        revoked_at=_iso_to_dt(d.get("revoked_at")),
    )


def _audit_to_json(log: AuditLog) -> str:
    return json.dumps(
        {
            "id": log.id,
            "organization_id": log.organization_id,
            "user_id": log.user_id,
            "action": log.action,
            "resource_type": log.resource_type,
            "resource_id": log.resource_id,
            "old_values": log.old_values,
            "new_values": log.new_values,
            "ip_address": log.ip_address,
            "user_agent": log.user_agent,
            "success": log.success,
            "error_message": log.error_message,
            "created_at": log.created_at.isoformat(),
        }
    )


def _audit_from_json(raw: str) -> AuditLog:
    d = json.loads(raw)
    return AuditLog(
        id=d["id"],
        organization_id=d.get("organization_id"),
        user_id=d.get("user_id"),
        action=d.get("action", ""),
        resource_type=d.get("resource_type", ""),
        resource_id=d.get("resource_id"),
        old_values=d.get("old_values"),
        new_values=d.get("new_values"),
        ip_address=d.get("ip_address"),
        user_agent=d.get("user_agent"),
        success=bool(d.get("success", True)),
        error_message=d.get("error_message"),
        created_at=datetime.fromisoformat(d["created_at"]),
    )


class RedisUserRepository(_BaseRedisAuthRepository, UserRepository):
    """Redis-backed user repository with email and username indexes."""

    DATA_KEY = "nexus:auth:users"
    EMAIL_INDEX = "nexus:auth:users:by_email"
    USERNAME_INDEX = "nexus:auth:users:by_username"

    async def create(self, user: User) -> User:
        client = await self._redis()
        await client.hset(self.DATA_KEY, user.id, _user_to_json(user))
        await client.hset(self.EMAIL_INDEX, user.email.lower(), user.id)
        await client.hset(self.USERNAME_INDEX, user.username.lower(), user.id)
        return user

    async def get_by_id(self, user_id: str) -> User | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, user_id)
        return _user_from_json(raw) if raw else None

    async def get_by_email(self, email: str) -> User | None:
        client = await self._redis()
        user_id = await client.hget(self.EMAIL_INDEX, email.lower())
        return await self.get_by_id(user_id) if user_id else None

    async def get_by_username(self, username: str) -> User | None:
        client = await self._redis()
        user_id = await client.hget(self.USERNAME_INDEX, username.lower())
        return await self.get_by_id(user_id) if user_id else None

    async def update(self, user: User) -> User:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, user.id)
        if old_raw:
            old = _user_from_json(old_raw)
            if old.email.lower() != user.email.lower():
                await client.hdel(self.EMAIL_INDEX, old.email.lower())
            if old.username.lower() != user.username.lower():
                await client.hdel(self.USERNAME_INDEX, old.username.lower())
        return await self.create(user)

    async def delete(self, user_id: str) -> bool:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, user_id)
        if not old_raw:
            return False
        old = _user_from_json(old_raw)
        await client.hdel(self.DATA_KEY, user_id)
        await client.hdel(self.EMAIL_INDEX, old.email.lower())
        await client.hdel(self.USERNAME_INDEX, old.username.lower())
        return True

    async def list(self, offset: int = 0, limit: int = 50, filters: dict | None = None) -> list[User]:
        client = await self._redis()
        raw_map = await client.hgetall(self.DATA_KEY) or {}
        users = _filter_items([_user_from_json(raw) for raw in raw_map.values()], filters)
        return users[offset : offset + limit]


class RedisOrganizationRepository(_BaseRedisAuthRepository, OrganizationRepository):
    """Redis-backed organization repository with slug index."""

    DATA_KEY = "nexus:auth:orgs"
    SLUG_INDEX = "nexus:auth:orgs:by_slug"

    async def create(self, org: Organization) -> Organization:
        client = await self._redis()
        await client.hset(self.DATA_KEY, org.id, _org_to_json(org))
        await client.hset(self.SLUG_INDEX, org.slug.lower(), org.id)
        return org

    async def get_by_id(self, org_id: str) -> Organization | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, org_id)
        return _org_from_json(raw) if raw else None

    async def get_by_slug(self, slug: str) -> Organization | None:
        client = await self._redis()
        org_id = await client.hget(self.SLUG_INDEX, slug.lower())
        return await self.get_by_id(org_id) if org_id else None

    async def update(self, org: Organization) -> Organization:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, org.id)
        if old_raw:
            old = _org_from_json(old_raw)
            if old.slug.lower() != org.slug.lower():
                await client.hdel(self.SLUG_INDEX, old.slug.lower())
        return await self.create(org)

    async def delete(self, org_id: str) -> bool:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, org_id)
        if not old_raw:
            return False
        old = _org_from_json(old_raw)
        await client.hdel(self.DATA_KEY, org_id)
        await client.hdel(self.SLUG_INDEX, old.slug.lower())
        return True

    async def list(self, offset: int = 0, limit: int = 50, filters: dict | None = None) -> list[Organization]:
        client = await self._redis()
        raw_map = await client.hgetall(self.DATA_KEY) or {}
        orgs = _filter_items([_org_from_json(raw) for raw in raw_map.values()], filters)
        return orgs[offset : offset + limit]


class RedisOrganizationMemberRepository(_BaseRedisAuthRepository, OrganizationMemberRepository):
    """Redis-backed organization membership repository."""

    DATA_KEY = "nexus:auth:org_members"
    ORG_USER_INDEX = "nexus:auth:org_members:by_org_user"
    ORG_PREFIX = "nexus:auth:org_members:org:"
    USER_PREFIX = "nexus:auth:org_members:user:"

    async def create(self, member: OrganizationMember) -> OrganizationMember:
        client = await self._redis()
        await client.hset(self.DATA_KEY, member.id, _org_member_to_json(member))
        await client.hset(self.ORG_USER_INDEX, _pair_key(member.organization_id, member.user_id), member.id)
        await client.sadd(f"{self.ORG_PREFIX}{member.organization_id}", member.id)
        await client.sadd(f"{self.USER_PREFIX}{member.user_id}", member.id)
        return member

    async def get_by_id(self, member_id: str) -> OrganizationMember | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, member_id)
        return _org_member_from_json(raw) if raw else None

    async def get_by_org_and_user(self, org_id: str, user_id: str) -> OrganizationMember | None:
        client = await self._redis()
        member_id = await client.hget(self.ORG_USER_INDEX, _pair_key(org_id, user_id))
        return await self.get_by_id(member_id) if member_id else None

    async def get_members(self, org_id: str) -> list[OrganizationMember]:
        client = await self._redis()
        ids = await client.smembers(f"{self.ORG_PREFIX}{org_id}") or set()
        members: list[OrganizationMember] = []
        for mid in sorted(ids):
            member = await self.get_by_id(mid)
            if member is not None:
                members.append(member)
        return members

    async def get_user_organizations(self, user_id: str) -> list[OrganizationMember]:
        client = await self._redis()
        ids = await client.smembers(f"{self.USER_PREFIX}{user_id}") or set()
        members: list[OrganizationMember] = []
        for mid in sorted(ids):
            member = await self.get_by_id(mid)
            if member is not None:
                members.append(member)
        return members

    async def update(self, member: OrganizationMember) -> OrganizationMember:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, member.id)
        if old_raw:
            old = _org_member_from_json(old_raw)
            if (old.organization_id, old.user_id) != (member.organization_id, member.user_id):
                await client.hdel(self.ORG_USER_INDEX, _pair_key(old.organization_id, old.user_id))
                await client.srem(f"{self.ORG_PREFIX}{old.organization_id}", member.id)
                await client.srem(f"{self.USER_PREFIX}{old.user_id}", member.id)
        return await self.create(member)

    async def delete(self, member_id: str) -> bool:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, member_id)
        if not old_raw:
            return False
        old = _org_member_from_json(old_raw)
        await client.hdel(self.DATA_KEY, member_id)
        await client.hdel(self.ORG_USER_INDEX, _pair_key(old.organization_id, old.user_id))
        await client.srem(f"{self.ORG_PREFIX}{old.organization_id}", member_id)
        await client.srem(f"{self.USER_PREFIX}{old.user_id}", member_id)
        return True


class RedisProjectRepository(_BaseRedisAuthRepository, ProjectRepository):
    """Redis-backed auth project repository."""

    DATA_KEY = "nexus:auth:projects"
    ORG_PREFIX = "nexus:auth:projects:org:"

    async def create(self, project: Project) -> Project:
        client = await self._redis()
        await client.hset(self.DATA_KEY, project.id, _project_to_json(project))
        await client.sadd(f"{self.ORG_PREFIX}{project.organization_id}", project.id)
        return project

    async def get_by_id(self, project_id: str) -> Project | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, project_id)
        return _project_from_json(raw) if raw else None

    async def get_by_org(self, org_id: str, include_archived: bool = False) -> list[Project]:
        client = await self._redis()
        ids = await client.smembers(f"{self.ORG_PREFIX}{org_id}") or set()
        projects: list[Project] = []
        for pid in sorted(ids):
            project = await self.get_by_id(pid)
            if project is not None and (include_archived or project.archived_at is None):
                projects.append(project)
        return projects

    async def update(self, project: Project) -> Project:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, project.id)
        if old_raw:
            old = _project_from_json(old_raw)
            if old.organization_id != project.organization_id:
                await client.srem(f"{self.ORG_PREFIX}{old.organization_id}", project.id)
        return await self.create(project)

    async def delete(self, project_id: str) -> bool:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, project_id)
        if not old_raw:
            return False
        old = _project_from_json(old_raw)
        await client.hdel(self.DATA_KEY, project_id)
        await client.srem(f"{self.ORG_PREFIX}{old.organization_id}", project_id)
        return True

    async def list(self, offset: int = 0, limit: int = 50, filters: dict | None = None) -> list[Project]:
        client = await self._redis()
        raw_map = await client.hgetall(self.DATA_KEY) or {}
        projects = _filter_items([_project_from_json(raw) for raw in raw_map.values()], filters)
        return projects[offset : offset + limit]


class RedisProjectMemberRepository(_BaseRedisAuthRepository, ProjectMemberRepository):
    """Redis-backed project membership repository."""

    DATA_KEY = "nexus:auth:project_members"
    PROJECT_PREFIX = "nexus:auth:project_members:project:"
    USER_PREFIX = "nexus:auth:project_members:user:"

    async def create(self, member: ProjectMember) -> ProjectMember:
        client = await self._redis()
        await client.hset(self.DATA_KEY, member.id, _project_member_to_json(member))
        await client.sadd(f"{self.PROJECT_PREFIX}{member.project_id}", member.id)
        await client.sadd(f"{self.USER_PREFIX}{member.user_id}", member.id)
        return member

    async def get_by_id(self, member_id: str) -> ProjectMember | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, member_id)
        return _project_member_from_json(raw) if raw else None

    async def get_members(self, project_id: str) -> list[ProjectMember]:
        client = await self._redis()
        ids = await client.smembers(f"{self.PROJECT_PREFIX}{project_id}") or set()
        members: list[ProjectMember] = []
        for mid in sorted(ids):
            member = await self.get_by_id(mid)
            if member is not None:
                members.append(member)
        return members

    async def get_user_projects(self, user_id: str) -> list[ProjectMember]:
        client = await self._redis()
        ids = await client.smembers(f"{self.USER_PREFIX}{user_id}") or set()
        members: list[ProjectMember] = []
        for mid in sorted(ids):
            member = await self.get_by_id(mid)
            if member is not None:
                members.append(member)
        return members

    async def update(self, member: ProjectMember) -> ProjectMember:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, member.id)
        if old_raw:
            old = _project_member_from_json(old_raw)
            if old.project_id != member.project_id:
                await client.srem(f"{self.PROJECT_PREFIX}{old.project_id}", member.id)
            if old.user_id != member.user_id:
                await client.srem(f"{self.USER_PREFIX}{old.user_id}", member.id)
        return await self.create(member)

    async def delete(self, member_id: str) -> bool:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, member_id)
        if not old_raw:
            return False
        old = _project_member_from_json(old_raw)
        await client.hdel(self.DATA_KEY, member_id)
        await client.srem(f"{self.PROJECT_PREFIX}{old.project_id}", member_id)
        await client.srem(f"{self.USER_PREFIX}{old.user_id}", member_id)
        return True


class RedisAPIKeyRepository(_BaseRedisAuthRepository, APIKeyRepository):
    """Redis-backed API key repository with hash index and immutable revocation."""

    DATA_KEY = "nexus:auth:api_keys"
    HASH_INDEX = "nexus:auth:api_keys:by_hash"
    ORG_PREFIX = "nexus:auth:api_keys:org:"
    USER_PREFIX = "nexus:auth:api_keys:user:"

    async def create(self, key: APIKey) -> APIKey:
        client = await self._redis()
        await client.hset(self.DATA_KEY, key.id, _api_key_to_json(key))
        if key.revoked_at is None:
            await client.hset(self.HASH_INDEX, key.key_hash, key.id)
        await client.sadd(f"{self.ORG_PREFIX}{key.organization_id}", key.id)
        await client.sadd(f"{self.USER_PREFIX}{key.user_id}", key.id)
        return key

    async def get_by_id(self, key_id: str) -> APIKey | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, key_id)
        return _api_key_from_json(raw) if raw else None

    async def get_by_hash(self, key_hash: str) -> APIKey | None:
        client = await self._redis()
        key_id = await client.hget(self.HASH_INDEX, key_hash)
        return await self.get_by_id(key_id) if key_id else None

    async def get_by_org(self, org_id: str) -> list[APIKey]:
        client = await self._redis()
        ids = await client.smembers(f"{self.ORG_PREFIX}{org_id}") or set()
        keys: list[APIKey] = []
        for kid in sorted(ids):
            key = await self.get_by_id(kid)
            if key is not None:
                keys.append(key)
        return keys

    async def get_by_user(self, user_id: str) -> list[APIKey]:
        client = await self._redis()
        ids = await client.smembers(f"{self.USER_PREFIX}{user_id}") or set()
        keys: list[APIKey] = []
        for kid in sorted(ids):
            key = await self.get_by_id(kid)
            if key is not None:
                keys.append(key)
        return keys

    async def update(self, key: APIKey) -> APIKey:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, key.id)
        if old_raw:
            old = _api_key_from_json(old_raw)
            if old.key_hash != key.key_hash or key.revoked_at is not None:
                await client.hdel(self.HASH_INDEX, old.key_hash)
            if old.organization_id != key.organization_id:
                await client.srem(f"{self.ORG_PREFIX}{old.organization_id}", key.id)
            if old.user_id != key.user_id:
                await client.srem(f"{self.USER_PREFIX}{old.user_id}", key.id)
        return await self.create(key)

    async def revoke(self, key_id: str) -> bool:
        key = await self.get_by_id(key_id)
        if not key or key.revoked_at is not None:
            return False
        client = await self._redis()
        updated = replace(key, revoked_at=datetime.utcnow())
        await client.hset(self.DATA_KEY, key_id, _api_key_to_json(updated))
        await client.hdel(self.HASH_INDEX, key.key_hash)
        return True


class RedisSessionRepository(_BaseRedisAuthRepository, SessionRepository):
    """Redis-backed session repository with shared token indexes and revocation."""

    DATA_KEY = "nexus:auth:sessions"
    ACCESS_INDEX = "nexus:auth:sessions:by_access"
    REFRESH_INDEX = "nexus:auth:sessions:by_refresh"
    USER_PREFIX = "nexus:auth:sessions:user:"

    async def create(self, session: Session) -> Session:
        client = await self._redis()
        await client.hset(self.DATA_KEY, session.id, _session_to_json(session))
        if session.revoked_at is None:
            await client.hset(self.ACCESS_INDEX, session.access_token, session.id)
            await client.hset(self.REFRESH_INDEX, session.refresh_token, session.id)
        await client.sadd(f"{self.USER_PREFIX}{session.user_id}", session.id)
        return session

    async def get_by_id(self, session_id: str) -> Session | None:
        client = await self._redis()
        raw = await client.hget(self.DATA_KEY, session_id)
        return _session_from_json(raw) if raw else None

    async def get_by_access_token(self, token: str) -> Session | None:
        client = await self._redis()
        session_id = await client.hget(self.ACCESS_INDEX, token)
        return await self.get_by_id(session_id) if session_id else None

    async def get_by_refresh_token(self, token: str) -> Session | None:
        client = await self._redis()
        session_id = await client.hget(self.REFRESH_INDEX, token)
        return await self.get_by_id(session_id) if session_id else None

    async def get_user_sessions(self, user_id: str) -> list[Session]:
        client = await self._redis()
        ids = await client.smembers(f"{self.USER_PREFIX}{user_id}") or set()
        sessions: list[Session] = []
        for sid in sorted(ids):
            session = await self.get_by_id(sid)
            if session is not None:
                sessions.append(session)
        return sessions

    async def update(self, session: Session) -> Session:
        client = await self._redis()
        old_raw = await client.hget(self.DATA_KEY, session.id)
        if old_raw:
            old = _session_from_json(old_raw)
            await client.hdel(self.ACCESS_INDEX, old.access_token)
            await client.hdel(self.REFRESH_INDEX, old.refresh_token)
        return await self.create(session)

    async def revoke(self, session_id: str) -> bool:
        session = await self.get_by_id(session_id)
        if not session or session.revoked_at is not None:
            return False
        client = await self._redis()
        updated = replace(session, revoked_at=datetime.utcnow())
        await client.hset(self.DATA_KEY, session_id, _session_to_json(updated))
        await client.hdel(self.ACCESS_INDEX, session.access_token)
        await client.hdel(self.REFRESH_INDEX, session.refresh_token)
        return True

    async def revoke_user_sessions(self, user_id: str, except_session: str | None = None) -> int:
        client = await self._redis()
        ids = await client.smembers(f"{self.USER_PREFIX}{user_id}") or set()
        count = 0
        now = datetime.utcnow()
        for sid in sorted(ids):
            if sid == except_session:
                continue
            session = await self.get_by_id(sid)
            if session is not None and session.revoked_at is None:
                updated = replace(session, revoked_at=now)
                await client.hset(self.DATA_KEY, sid, _session_to_json(updated))
                await client.hdel(self.ACCESS_INDEX, session.access_token)
                await client.hdel(self.REFRESH_INDEX, session.refresh_token)
                count += 1
        return count

    async def cleanup_expired(self) -> int:
        client = await self._redis()
        raw_map = await client.hgetall(self.DATA_KEY) or {}
        now = datetime.utcnow()
        count = 0
        for sid, raw in raw_map.items():
            session = _session_from_json(raw)
            if session.expires_at < now and session.revoked_at is None:
                updated = replace(session, revoked_at=now)
                await client.hset(self.DATA_KEY, sid, _session_to_json(updated))
                await client.hdel(self.ACCESS_INDEX, session.access_token)
                await client.hdel(self.REFRESH_INDEX, session.refresh_token)
                count += 1
        return count


class RedisAuditLogRepository(_BaseRedisAuthRepository, AuditLogRepository):
    """Redis-backed bounded audit log repository."""

    LIST_KEY = "nexus:auth:audit_logs"

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379",
        *,
        maxlen: int = 10_000,
        client: Any | None = None,
    ) -> None:
        super().__init__(redis_url, client=client)
        self._maxlen = max(1, int(maxlen))

    async def create(self, log: AuditLog) -> AuditLog:
        client = await self._redis()
        await client.lpush(self.LIST_KEY, _audit_to_json(log))
        await client.ltrim(self.LIST_KEY, 0, self._maxlen - 1)
        return log

    async def query(
        self,
        organization_id: str | None = None,
        user_id: str | None = None,
        action: str | None = None,
        resource_type: str | None = None,
        start_date: datetime | None = None,
        end_date: datetime | None = None,
        offset: int = 0,
        limit: int = 100,
    ) -> list[AuditLog]:
        client = await self._redis()
        raw_items = await client.lrange(self.LIST_KEY, 0, self._maxlen - 1) or []
        logs = [_audit_from_json(raw) for raw in raw_items]
        if organization_id:
            logs = [entry for entry in logs if entry.organization_id == organization_id]
        if user_id:
            logs = [entry for entry in logs if entry.user_id == user_id]
        if action:
            logs = [entry for entry in logs if entry.action == action]
        if resource_type:
            logs = [entry for entry in logs if entry.resource_type == resource_type]
        if start_date:
            logs = [entry for entry in logs if entry.created_at >= start_date]
        if end_date:
            logs = [entry for entry in logs if entry.created_at <= end_date]
        logs.sort(key=lambda entry: entry.created_at, reverse=True)
        return logs[offset : offset + limit]
