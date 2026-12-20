"""Process supervisor domain entities (pure stdlib — zero third-party deps)."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class ProcessStatus(str, Enum):
    """Process lifecycle states."""

    STARTING = "starting"
    RUNNING = "running"
    EXITED = "exited"
    TERMINATED = "terminated"
    FAILED = "failed"


def _serialize(obj: Any) -> dict[str, Any]:
    data = asdict(obj)
    status = data.get("status")
    if isinstance(status, ProcessStatus):
        data["status"] = status.value
    return data


@dataclass
class ProcessInfo:
    """Process metadata."""

    pid: int
    command: list[str]
    cwd: str
    session_id: str
    env: dict[str, str] = field(default_factory=dict)
    owner: str = "nexus-agent"
    started_at: float = field(default_factory=time.time)
    exited_at: float | None = None
    exit_code: int | None = None
    status: ProcessStatus = ProcessStatus.STARTING
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def runtime_seconds(self) -> float:
        end = self.exited_at or time.time()
        return end - self.started_at

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)

    def model_dump(self) -> dict[str, Any]:
        return self.to_dict()


@dataclass
class ProcessSpawnRequest:
    """Request to spawn a new managed process."""

    command: list[str]
    session_id: str
    cwd: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    owner: str = "nexus-agent"
    tags: dict[str, str] = field(default_factory=dict)
    capture_logs: bool = True
    log_buffer_lines: int = 1000

    def __post_init__(self) -> None:
        if not self.command or not str(self.command[0]).strip():
            raise ValueError("Command must have at least one non-empty element")
        if not self.session_id or not str(self.session_id).strip():
            raise ValueError("session_id must be non-empty")
        if not (50 <= int(self.log_buffer_lines) <= 100000):
            raise ValueError("log_buffer_lines must be between 50 and 100000")

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)


@dataclass
class ProcessSpawnResponse:
    """Response after spawning a process."""

    pid: int
    status: ProcessStatus
    message: str

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)


@dataclass
class ProcessLogsResponse:
    """Rolling log output."""

    pid: int
    stdout: list[str]
    stderr: list[str]
    truncated: bool
    total_lines: int

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)


@dataclass
class SessionInfo:
    """Session metadata."""

    session_id: str
    process_count: int
    running_count: int
    created_at: float
    last_activity: float
    tags: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)


@dataclass
class HealthResponse:
    """Health check response."""

    supervisor_pid: int
    uptime_seconds: float
    active_processes: int
    total_spawned: int
    total_reaped: int
    status: str = "healthy"

    def to_dict(self) -> dict[str, Any]:
        return _serialize(self)
