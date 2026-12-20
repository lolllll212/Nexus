"""
In-Memory Repository Implementations.

For development and testing. Production should use PostgreSQL/Redis.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import replace
from datetime import datetime

from nexus.domain.auth import (
    APIKey,
    AuditLog,
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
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


class InMemoryUserRepository(UserRepository):
    """In-memory user repository."""

    def __init__(self):
        self._users: dict[str, User] = {}
        self._email_index: dict[str, str] = {}
        self._username_index: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def create(self, user: User) -> User:
        async with self._lock:
            self._users[user.id] = user
            self._email_index[user.email.lower()] = user.id
            self._username_index[user.username.lower()] = user.id
        return user

    async def get_by_id(self, user_id: str) -> User | None:
        return self._users.get(user_id)

    async def get_by_email(self, email: str) -> User | None:
        user_id = self._email_index.get(email.lower())
        return self._users.get(user_id) if user_id else None

    async def get_by_username(self, username: str) -> User | None:
        user_id = self._username_index.get(username.lower())
        return self._users.get(user_id) if user_id else None

    async def update(self, user: User) -> User:
        async with self._lock:
            old = self._users.get(user.id)
            if old:
                self._email_index.pop(old.email.lower(), None)
                self._username_index.pop(old.username.lower(), None)
            self._users[user.id] = user
            self._email_index[user.email.lower()] = user.id
            self._username_index[user.username.lower()] = user.id
        return user

    async def delete(self, user_id: str) -> bool:
        async with self._lock:
            user = self._users.pop(user_id, None)
            if user:
                self._email_index.pop(user.email.lower(), None)
                self._username_index.pop(user.username.lower(), None)
                return True
        return False

    async def list(self, offset: int = 0, limit: int = 50, filters: dict | None = None) -> list[User]:
        users = list(self._users.values())
        if filters:
            for key, value in filters.items():
                users = [u for u in users if getattr(u, key, None) == value]
        return users[offset : offset + limit]


class InMemoryOrganizationRepository(OrganizationRepository):
    """In-memory organization repository."""

    def __init__(self):
        self._orgs: dict[str, Organization] = {}
        self._slug_index: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def create(self, org: Organization) -> Organization:
        async with self._lock:
            self._orgs[org.id] = org
            self._slug_index[org.slug.lower()] = org.id
        return org

    async def get_by_id(self, org_id: str) -> Organization | None:
        return self._orgs.get(org_id)

    async def get_by_slug(self, slug: str) -> Organization | None:
        org_id = self._slug_index.get(slug.lower())
        return self._orgs.get(org_id) if org_id else None

    async def update(self, org: Organization) -> Organization:
        async with self._lock:
            old = self._orgs.get(org.id)
            if old:
                self._slug_index.pop(old.slug.lower(), None)
            self._orgs[org.id] = org
            self._slug_index[org.slug.lower()] = org.id
        return org

    async def delete(self, org_id: str) -> bool:
        async with self._lock:
            org = self._orgs.pop(org_id, None)
            if org:
                self._slug_index.pop(org.slug.lower(), None)
                return True
        return False

    async def list(self, offset: int = 0, limit: int = 50, filters: dict | None = None) -> list[Organization]:
        orgs = list(self._orgs.values())
        if filters:
            for key, value in filters.items():
                orgs = [o for o in orgs if getattr(o, key, None) == value]
        return orgs[offset : offset + limit]


class InMemoryOrganizationMemberRepository(OrganizationMemberRepository):
    """In-memory organization member repository."""

    def __init__(self):
        self._members: dict[str, OrganizationMember] = {}
        self._org_user_index: dict[tuple[str, str], str] = {}
        self._user_orgs: dict[str, list[str]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def create(self, member: OrganizationMember) -> OrganizationMember:
        async with self._lock:
            self._members[member.id] = member
            self._org_user_index[(member.organization_id, member.user_id)] = member.id
            self._user_orgs[member.user_id].append(member.id)
        return member

    async def get_by_id(self, member_id: str) -> OrganizationMember | None:
        return self._members.get(member_id)

    async def get_by_org_and_user(self, org_id: str, user_id: str) -> OrganizationMember | None:
        member_id = self._org_user_index.get((org_id, user_id))
        return self._members.get(member_id) if member_id else None

    async def get_members(self, org_id: str) -> list[OrganizationMember]:
        return [m for m in self._members.values() if m.organization_id == org_id]

    async def get_user_organizations(self, user_id: str) -> list[OrganizationMember]:
        return [self._members[mid] for mid in self._user_orgs.get(user_id, []) if mid in self._members]

    async def update(self, member: OrganizationMember) -> OrganizationMember:
        async with self._lock:
            self._members[member.id] = member
            self._org_user_index[(member.organization_id, member.user_id)] = member.id
        return member

    async def delete(self, member_id: str) -> bool:
        async with self._lock:
            member = self._members.pop(member_id, None)
            if member:
                self._org_user_index.pop((member.organization_id, member.user_id), None)
                if member_id in self._user_orgs[member.user_id]:
                    self._user_orgs[member.user_id].remove(member_id)
                return True
        return False


class InMemoryProjectRepository(ProjectRepository):
    """In-memory project repository."""

    def __init__(self):
        self._projects: dict[str, Project] = {}
        self._org_projects: dict[str, list[str]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def create(self, project: Project) -> Project:
        async with self._lock:
            self._projects[project.id] = project
            self._org_projects[project.organization_id].append(project.id)
        return project

    async def get_by_id(self, project_id: str) -> Project | None:
        return self._projects.get(project_id)

    async def get_by_org(self, org_id: str, include_archived: bool = False) -> list[Project]:
        projects = [
            self._projects[pid] for pid in self._org_projects.get(org_id, []) if pid in self._projects
        ]
        if not include_archived:
            projects = [p for p in projects if p.archived_at is None]
        return projects

    async def update(self, project: Project) -> Project:
        async with self._lock:
            self._projects[project.id] = project
        return project

    async def delete(self, project_id: str) -> bool:
        async with self._lock:
            project = self._projects.pop(project_id, None)
            if project:
                if project_id in self._org_projects[project.organization_id]:
                    self._org_projects[project.organization_id].remove(project_id)
                return True
        return False

    async def list(self, offset: int = 0, limit: int = 50, filters: dict | None = None) -> list[Project]:
        projects = list(self._projects.values())
        if filters:
            for key, value in filters.items():
                projects = [p for p in projects if getattr(p, key, None) == value]
        return projects[offset : offset + limit]


class InMemoryProjectMemberRepository(ProjectMemberRepository):
    """In-memory project member repository."""

    def __init__(self):
        self._members: dict[str, ProjectMember] = {}
        self._project_members: dict[str, list[str]] = defaultdict(list)
        self._user_projects: dict[str, list[str]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def create(self, member: ProjectMember) -> ProjectMember:
        async with self._lock:
            self._members[member.id] = member
            self._project_members[member.project_id].append(member.id)
            self._user_projects[member.user_id].append(member.id)
        return member

    async def get_by_id(self, member_id: str) -> ProjectMember | None:
        return self._members.get(member_id)

    async def get_members(self, project_id: str) -> list[ProjectMember]:
        return [
            self._members[mid] for mid in self._project_members.get(project_id, []) if mid in self._members
        ]

    async def get_user_projects(self, user_id: str) -> list[ProjectMember]:
        return [self._members[mid] for mid in self._user_projects.get(user_id, []) if mid in self._members]

    async def update(self, member: ProjectMember) -> ProjectMember:
        async with self._lock:
            self._members[member.id] = member
        return member

    async def delete(self, member_id: str) -> bool:
        async with self._lock:
            member = self._members.pop(member_id, None)
            if member:
                if member_id in self._project_members[member.project_id]:
                    self._project_members[member.project_id].remove(member_id)
                if member_id in self._user_projects[member.user_id]:
                    self._user_projects[member.user_id].remove(member_id)
                return True
        return False


class InMemoryAPIKeyRepository(APIKeyRepository):
    """In-memory API key repository."""

    def __init__(self):
        self._keys: dict[str, APIKey] = {}
        self._hash_index: dict[str, str] = {}
        self._org_keys: dict[str, list[str]] = defaultdict(list)
        self._user_keys: dict[str, list[str]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def create(self, key: APIKey) -> APIKey:
        async with self._lock:
            self._keys[key.id] = key
            self._hash_index[key.key_hash] = key.id
            self._org_keys[key.organization_id].append(key.id)
            self._user_keys[key.user_id].append(key.id)
        return key

    async def get_by_id(self, key_id: str) -> APIKey | None:
        return self._keys.get(key_id)

    async def get_by_hash(self, key_hash: str) -> APIKey | None:
        key_id = self._hash_index.get(key_hash)
        return self._keys.get(key_id) if key_id else None

    async def get_by_org(self, org_id: str) -> list[APIKey]:
        return [self._keys[kid] for kid in self._org_keys.get(org_id, []) if kid in self._keys]

    async def get_by_user(self, user_id: str) -> list[APIKey]:
        return [self._keys[kid] for kid in self._user_keys.get(user_id, []) if kid in self._keys]

    async def update(self, key: APIKey) -> APIKey:
        async with self._lock:
            self._keys[key.id] = key
        return key

    async def revoke(self, key_id: str) -> bool:
        async with self._lock:
            key = self._keys.get(key_id)
            if key and key.revoked_at is None:
                self._keys[key_id] = replace(key, revoked_at=datetime.utcnow())
                return True
        return False


class InMemorySessionRepository(SessionRepository):
    """In-memory session repository."""

    def __init__(self):
        self._sessions: dict[str, Session] = {}
        self._access_token_index: dict[str, str] = {}
        self._refresh_token_index: dict[str, str] = {}
        self._user_sessions: dict[str, list[str]] = defaultdict(list)
        self._lock = asyncio.Lock()

    async def create(self, session: Session) -> Session:
        async with self._lock:
            self._sessions[session.id] = session
            self._access_token_index[session.access_token] = session.id
            self._refresh_token_index[session.refresh_token] = session.id
            self._user_sessions[session.user_id].append(session.id)
        return session

    async def get_by_id(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    async def get_by_access_token(self, token: str) -> Session | None:
        session_id = self._access_token_index.get(token)
        return self._sessions.get(session_id) if session_id else None

    async def get_by_refresh_token(self, token: str) -> Session | None:
        session_id = self._refresh_token_index.get(token)
        return self._sessions.get(session_id) if session_id else None

    async def get_user_sessions(self, user_id: str) -> list[Session]:
        return [self._sessions[sid] for sid in self._user_sessions.get(user_id, []) if sid in self._sessions]

    async def update(self, session: Session) -> Session:
        async with self._lock:
            old = self._sessions.get(session.id)
            if old:
                self._access_token_index.pop(old.access_token, None)
                self._refresh_token_index.pop(old.refresh_token, None)
            self._sessions[session.id] = session
            self._access_token_index[session.access_token] = session.id
            self._refresh_token_index[session.refresh_token] = session.id
        return session

    async def revoke(self, session_id: str) -> bool:
        async with self._lock:
            session = self._sessions.get(session_id)
            if session and session.revoked_at is None:
                self._sessions[session_id] = replace(session, revoked_at=datetime.utcnow())
                self._access_token_index.pop(session.access_token, None)
                self._refresh_token_index.pop(session.refresh_token, None)
                return True
        return False

    async def revoke_user_sessions(self, user_id: str, except_session: str | None = None) -> int:
        async with self._lock:
            count = 0
            now = datetime.utcnow()
            for sid in self._user_sessions.get(user_id, []):
                if sid != except_session and sid in self._sessions:
                    session = self._sessions[sid]
                    if session.revoked_at is None:
                        self._sessions[sid] = replace(session, revoked_at=now)
                        self._access_token_index.pop(session.access_token, None)
                        self._refresh_token_index.pop(session.refresh_token, None)
                        count += 1
            return count

    async def cleanup_expired(self) -> int:
        async with self._lock:
            count = 0
            now = datetime.utcnow()
            for sid, session in list(self._sessions.items()):
                if session.expires_at < now and not session.revoked_at:
                    self._sessions[sid] = replace(session, revoked_at=now)
                    self._access_token_index.pop(session.access_token, None)
                    self._refresh_token_index.pop(session.refresh_token, None)
                    count += 1
            return count


class InMemoryAuditLogRepository(AuditLogRepository):
    """In-memory audit log repository."""

    def __init__(self):
        self._logs: list[AuditLog] = []
        self._lock = asyncio.Lock()

    async def create(self, log: AuditLog) -> AuditLog:
        async with self._lock:
            self._logs.append(log)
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
        async with self._lock:
            logs = self._logs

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

            # Sort by created_at descending
            logs.sort(key=lambda entry: entry.created_at, reverse=True)
            return logs[offset : offset + limit]
