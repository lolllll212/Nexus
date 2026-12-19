"""FastAPI routes for the Nexus Process Supervisor."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware

from nexus.application.process.use_cases import (
    CleanupExitedUseCase,
    GetProcessLogsUseCase,
    GetProcessUseCase,
    GetSessionInfoUseCase,
    HealthCheckUseCase,
    ListProcessesUseCase,
    ReapAllUseCase,
    ReapSessionUseCase,
    SpawnProcessUseCase,
    TerminateProcessUseCase,
)
from nexus.domain.entities.process import (
    HealthResponse,
    ProcessInfo,
    ProcessLogsResponse,
    ProcessSpawnRequest,
    ProcessSpawnResponse,
    SessionInfo,
)
from nexus.domain.ports.process_supervisor import ProcessSupervisorPort
from nexus.infrastructure.adapters.process.supervisor import ProcessSupervisorAdapter
from nexus.infrastructure.api.dependencies import require_identity

# Global supervisor instance
_supervisor: Optional[ProcessSupervisorAdapter] = None


def get_supervisor() -> ProcessSupervisorPort:
    """Dependency to get the process supervisor."""
    global _supervisor
    if _supervisor is None:
        log_buffer_lines = int(os.getenv("NEXUS_LOG_BUFFER_LINES", "1000"))
        _supervisor = ProcessSupervisorAdapter(default_log_buffer_lines=log_buffer_lines)
    return _supervisor


# Use case dependencies
def get_health_check_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> HealthCheckUseCase:
    return HealthCheckUseCase(supervisor)


def get_spawn_process_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> SpawnProcessUseCase:
    return SpawnProcessUseCase(supervisor)


def get_list_processes_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> ListProcessesUseCase:
    return ListProcessesUseCase(supervisor)


def get_get_process_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> GetProcessUseCase:
    return GetProcessUseCase(supervisor)


def get_get_process_logs_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> GetProcessLogsUseCase:
    return GetProcessLogsUseCase(supervisor)


def get_terminate_process_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> TerminateProcessUseCase:
    return TerminateProcessUseCase(supervisor)


def get_reap_session_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> ReapSessionUseCase:
    return ReapSessionUseCase(supervisor)


def get_reap_all_use_case(supervisor: ProcessSupervisorPort = Depends(get_supervisor)) -> ReapAllUseCase:
    return ReapAllUseCase(supervisor)


def get_session_info_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> GetSessionInfoUseCase:
    return GetSessionInfoUseCase(supervisor)


def get_cleanup_exited_use_case(
    supervisor: ProcessSupervisorPort = Depends(get_supervisor),
) -> CleanupExitedUseCase:
    return CleanupExitedUseCase(supervisor)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    global _supervisor
    log_buffer_lines = int(os.getenv("NEXUS_LOG_BUFFER_LINES", "1000"))
    _supervisor = ProcessSupervisorAdapter(default_log_buffer_lines=log_buffer_lines)
    yield
    # Shutdown: reap all processes if configured
    if os.getenv("NEXUS_REAP_ON_SHUTDOWN", "true").lower() == "true":
        await _supervisor.reap_all(force=True)


def create_process_supervisor_app() -> FastAPI:
    """Create the FastAPI app for process supervisor."""
    app = FastAPI(
        title="Nexus Process Supervisor",
        version="0.1.0",
        description="Managed process registry with PID tracking, log capture, and auto-reap",
        lifespan=lifespan,
    )

    # CORS for local development
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Every route that can spawn, inspect, or kill a process requires an
    # identity. Without this the whole supervisor surface was open: an
    # unauthenticated `DELETE /api/v1/processes/{pid}` terminated processes.
    # `/api/v1/health` stays public so orchestrators can probe it.
    control = [Depends(require_identity)]

    @app.get("/api/v1/health", response_model=HealthResponse)
    async def health_check(
        use_case: HealthCheckUseCase = Depends(get_health_check_use_case),
    ) -> HealthResponse:
        """Health check endpoint."""
        return await use_case.execute()

    @app.post(
        "/api/v1/processes",
        response_model=ProcessSpawnResponse,
        status_code=status.HTTP_201_CREATED,
        dependencies=control,
    )
    async def spawn_process(
        request: ProcessSpawnRequest,
        use_case: SpawnProcessUseCase = Depends(get_spawn_process_use_case),
    ) -> ProcessSpawnResponse:
        """Spawn a new managed process."""
        try:
            return await use_case.execute(request)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to spawn process: {e!r}"
            )

    @app.get("/api/v1/processes", response_model=list[ProcessInfo], dependencies=control)
    async def list_processes(
        session_id: Optional[str] = Query(None, description="Filter by session ID"),
        use_case: ListProcessesUseCase = Depends(get_list_processes_use_case),
    ) -> list[ProcessInfo]:
        """List all managed processes, optionally filtered by session."""
        return await use_case.execute(session_id)

    @app.get("/api/v1/processes/{pid}", response_model=ProcessInfo, dependencies=control)
    async def get_process(
        pid: int,
        use_case: GetProcessUseCase = Depends(get_get_process_use_case),
    ) -> ProcessInfo:
        """Get process info by PID."""
        info = await use_case.execute(pid)
        if not info:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Process {pid} not found")
        return info

    @app.get("/api/v1/processes/{pid}/logs", response_model=ProcessLogsResponse, dependencies=control)
    async def get_process_logs(
        pid: int,
        max_lines: Optional[int] = Query(None, ge=1, le=10000, description="Max lines to return"),
        use_case: GetProcessLogsUseCase = Depends(get_get_process_logs_use_case),
    ) -> ProcessLogsResponse:
        """Get rolling stdout/stderr logs for a process."""
        result = await use_case.execute(pid, max_lines)
        if result is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Process {pid} not found")
        return result

    @app.delete("/api/v1/processes/{pid}", status_code=status.HTTP_204_NO_CONTENT, dependencies=control)
    async def terminate_process(
        pid: int,
        force: bool = Query(False, description="Force terminate (SIGKILL / TerminateProcess)"),
        use_case: TerminateProcessUseCase = Depends(get_terminate_process_use_case),
    ) -> None:
        """Terminate a managed process by PID."""
        success = await use_case.execute(pid, force)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Process {pid} not found or not running"
            )

    @app.post("/api/v1/sessions/{session_id}/reap", dependencies=control)
    async def reap_session(
        session_id: str,
        force: bool = Query(False, description="Force terminate all processes"),
        use_case: ReapSessionUseCase = Depends(get_reap_session_use_case),
    ) -> dict:
        """Terminate all processes for a session."""
        count = await use_case.execute(session_id, force)
        return {"session_id": session_id, "reaped_count": count}

    @app.post("/api/v1/reap-all", dependencies=control)
    async def reap_all(
        force: bool = Query(False, description="Force terminate all processes"),
        use_case: ReapAllUseCase = Depends(get_reap_all_use_case),
    ) -> dict:
        """Terminate all managed processes."""
        count = await use_case.execute(force)
        return {"reaped_count": count}

    @app.get("/api/v1/sessions/{session_id}", dependencies=control)
    async def get_session(
        session_id: str,
        use_case: GetSessionInfoUseCase = Depends(get_session_info_use_case),
    ) -> SessionInfo:
        """Get session metadata."""
        info = await use_case.execute(session_id)
        if not info:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=f"Session {session_id} not found"
            )
        return info

    @app.post("/api/v1/cleanup-exited", dependencies=control)
    async def cleanup_exited(
        max_age_seconds: float = Query(3600, description="Max age in seconds for exited processes"),
        use_case: CleanupExitedUseCase = Depends(get_cleanup_exited_use_case),
    ) -> dict:
        """Remove exited process handles older than max_age_seconds."""
        removed = await use_case.execute(max_age_seconds)
        return {"removed_count": removed}

    return app


# Router for inclusion in main app
router = create_process_supervisor_app().router


# For direct execution
if __name__ == "__main__":
    import uvicorn

    host = os.getenv("NEXUS_SUPERVISOR_HOST", "127.0.0.1")
    port = int(os.getenv("NEXUS_SUPERVISOR_PORT", "8765"))
    uvicorn.run(
        "nexus.infrastructure.api.routes.process_supervisor:create_process_supervisor_app",
        host=host,
        port=port,
        reload=False,
        loop="asyncio",
    )
