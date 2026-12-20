"""Process supervisor use cases."""

from __future__ import annotations

from typing import List, Optional

from nexus.domain.entities.process import (
    HealthResponse,
    ProcessInfo,
    ProcessLogsResponse,
    ProcessSpawnRequest,
    ProcessSpawnResponse,
    SessionInfo,
)
from nexus.domain.ports.process_supervisor import ProcessSupervisorPort


class HealthCheckUseCase:
    """Use case for checking supervisor health."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self) -> HealthResponse:
        return await self._supervisor.health_check()


class SpawnProcessUseCase:
    """Use case for spawning a new managed process."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, request: ProcessSpawnRequest) -> ProcessSpawnResponse:
        return await self._supervisor.spawn(request)


class ListProcessesUseCase:
    """Use case for listing managed processes."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, session_id: Optional[str] = None) -> List[ProcessInfo]:
        return await self._supervisor.list_processes(session_id)


class GetProcessUseCase:
    """Use case for getting process info by PID."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, pid: int) -> Optional[ProcessInfo]:
        return await self._supervisor.get_process(pid)


class GetProcessLogsUseCase:
    """Use case for getting process logs."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, pid: int, max_lines: Optional[int] = None) -> Optional[ProcessLogsResponse]:
        return await self._supervisor.get_logs(pid, max_lines)


class TerminateProcessUseCase:
    """Use case for terminating a process."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, pid: int, force: bool = False) -> bool:
        return await self._supervisor.terminate(pid, force)


class ReapSessionUseCase:
    """Use case for reaping all processes in a session."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, session_id: str, force: bool = False) -> int:
        return await self._supervisor.reap_session(session_id, force)


class ReapAllUseCase:
    """Use case for reaping all processes."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, force: bool = False) -> int:
        return await self._supervisor.reap_all(force)


class GetSessionInfoUseCase:
    """Use case for getting session metadata."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, session_id: str) -> Optional[SessionInfo]:
        return await self._supervisor.get_session_info(session_id)


class CleanupExitedUseCase:
    """Use case for cleaning up old exited processes."""

    def __init__(self, supervisor: ProcessSupervisorPort):
        self._supervisor = supervisor

    async def execute(self, max_age_seconds: float = 3600) -> int:
        return await self._supervisor.cleanup_exited(max_age_seconds)
