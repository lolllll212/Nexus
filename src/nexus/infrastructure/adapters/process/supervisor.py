"""Process supervisor adapter implementation."""

from __future__ import annotations

import asyncio
import collections
import os
import signal
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set

from nexus.domain.entities.process import (
    HealthResponse,
    ProcessInfo,
    ProcessLogsResponse,
    ProcessSpawnRequest,
    ProcessSpawnResponse,
    ProcessStatus,
    SessionInfo,
)
from nexus.domain.ports.process_supervisor import ProcessSupervisorPort


@dataclass
class LogBuffer:
    """Ring buffer for process output."""

    max_lines: int
    stdout: collections.deque = field(default_factory=lambda: collections.deque(maxlen=1000))
    stderr: collections.deque = field(default_factory=lambda: collections.deque(maxlen=1000))
    total_stdout: int = 0
    total_stderr: int = 0

    def __post_init__(self):
        self.stdout = collections.deque(maxlen=self.max_lines)
        self.stderr = collections.deque(maxlen=self.max_lines)

    def add_stdout(self, line: str) -> None:
        self.stdout.append(line.rstrip("\n"))
        self.total_stdout += 1

    def add_stderr(self, line: str) -> None:
        self.stderr.append(line.rstrip("\n"))
        self.total_stderr += 1

    def get_logs(self, max_lines: Optional[int] = None) -> tuple[List[str], List[str], bool]:
        """Get recent logs. Returns (stdout, stderr, truncated)."""
        limit = max_lines or self.max_lines
        stdout = list(self.stdout)[-limit:]
        stderr = list(self.stderr)[-limit:]
        truncated = self.total_stdout > limit or self.total_stderr > limit
        return stdout, stderr, truncated


@dataclass
class ProcessHandle:
    """Runtime handle for a managed subprocess."""

    info: ProcessInfo
    process: asyncio.subprocess.Process
    log_buffer: LogBuffer
    stdout_task: Optional[asyncio.Task] = None
    stderr_task: Optional[asyncio.Task] = None
    wait_task: Optional[asyncio.Task] = None
    terminated_by_supervisor: bool = False


class ProcessSupervisorAdapter(ProcessSupervisorPort):
    """In-memory process supervisor with PID tracking and rolling log buffers."""

    def __init__(self, default_log_buffer_lines: int = 1000):
        self._processes: Dict[int, ProcessHandle] = {}
        self._session_index: Dict[str, Set[int]] = collections.defaultdict(set)
        self._lock = asyncio.Lock()
        self._default_log_buffer_lines = default_log_buffer_lines
        self._total_spawned = 0
        self._total_reaped = 0
        self._supervisor_start_time = time.time()

    @property
    def supervisor_pid(self) -> int:
        return os.getpid()

    @property
    def uptime_seconds(self) -> float:
        return time.time() - self._supervisor_start_time

    @property
    def active_process_count(self) -> int:
        return sum(1 for h in self._processes.values() if h.info.status == ProcessStatus.RUNNING)

    @property
    def total_spawned(self) -> int:
        return self._total_spawned

    @property
    def total_reaped(self) -> int:
        return self._total_reaped

    async def health_check(self) -> HealthResponse:
        """Check supervisor health."""
        return HealthResponse(
            supervisor_pid=self.supervisor_pid,
            uptime_seconds=self.uptime_seconds,
            active_processes=self.active_process_count,
            total_spawned=self.total_spawned,
            total_reaped=self.total_reaped,
        )

    async def spawn(self, request: ProcessSpawnRequest) -> ProcessSpawnResponse:
        """Spawn a new managed subprocess."""
        async with self._lock:
            env = os.environ.copy()
            env.update(request.env)
            env["NEXUS_SESSION_ID"] = request.session_id
            env["NEXUS_PROCESS_PID"] = str(os.getpid())

            cwd = request.cwd or os.getcwd()

            process = await asyncio.create_subprocess_exec(
                *request.command,
                cwd=cwd,
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            pid = process.pid
            if pid is None:
                raise RuntimeError("Failed to obtain PID from subprocess")

            env["NEXUS_PROCESS_PID"] = str(pid)

            info = ProcessInfo(
                pid=pid,
                command=request.command,
                cwd=cwd,
                env=request.env,
                session_id=request.session_id,
                owner=request.owner,
                tags=request.tags,
                status=ProcessStatus.RUNNING,
            )

            log_buffer = LogBuffer(max_lines=request.log_buffer_lines)

            handle = ProcessHandle(
                info=info,
                process=process,
                log_buffer=log_buffer,
            )

            if request.capture_logs and process.stdout:
                handle.stdout_task = asyncio.create_task(
                    self._capture_stream(process.stdout, log_buffer, "stdout")
                )
            if request.capture_logs and process.stderr:
                handle.stderr_task = asyncio.create_task(
                    self._capture_stream(process.stderr, log_buffer, "stderr")
                )

            handle.wait_task = asyncio.create_task(self._wait_for_exit(handle))

            self._processes[pid] = handle
            self._session_index[request.session_id].add(pid)
            self._total_spawned += 1

            return ProcessSpawnResponse(
                pid=handle.info.pid,
                status=handle.info.status,
                message=f"Process spawned successfully (PID: {handle.info.pid})",
            )

    async def _capture_stream(
        self, stream: asyncio.StreamReader, buffer: LogBuffer, stream_name: str
    ) -> None:
        """Read lines from a stream into the ring buffer."""
        try:
            while True:
                line_bytes = await stream.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace")
                if stream_name == "stdout":
                    buffer.add_stdout(line)
                else:
                    buffer.add_stderr(line)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass

    async def _wait_for_exit(self, handle: ProcessHandle) -> None:
        """Wait for process exit and update status."""
        try:
            exit_code = await handle.process.wait()
            handle.info.exited_at = time.time()
            handle.info.exit_code = exit_code
            handle.info.status = (
                ProcessStatus.TERMINATED if handle.terminated_by_supervisor else ProcessStatus.EXITED
            )
        except asyncio.CancelledError:
            pass
        except Exception:
            handle.info.exited_at = time.time()
            handle.info.exit_code = -1
            handle.info.status = ProcessStatus.FAILED

    async def list_processes(self, session_id: Optional[str] = None) -> List[ProcessInfo]:
        """List all processes, optionally filtered by session."""
        async with self._lock:
            if session_id:
                pids = self._session_index.get(session_id, set())
                return [self._processes[pid].info for pid in pids if pid in self._processes]
            return [h.info for h in self._processes.values()]

    async def get_process(self, pid: int) -> Optional[ProcessInfo]:
        """Get process info by PID."""
        async with self._lock:
            handle = self._processes.get(pid)
            return handle.info if handle else None

    async def get_logs(self, pid: int, max_lines: Optional[int] = None) -> Optional[ProcessLogsResponse]:
        """Get rolling logs for a process."""
        async with self._lock:
            handle = self._processes.get(pid)
        if not handle:
            return None
        stdout, stderr, truncated = handle.log_buffer.get_logs(max_lines)
        return ProcessLogsResponse(
            pid=pid,
            stdout=stdout,
            stderr=stderr,
            truncated=truncated,
            total_lines=len(stdout) + len(stderr),
        )

    async def terminate(self, pid: int, force: bool = False) -> bool:
        """Terminate a process by PID."""
        async with self._lock:
            handle = self._processes.get(pid)
        if not handle:
            return False
        if handle.info.status not in (ProcessStatus.RUNNING, ProcessStatus.STARTING):
            return False

        handle.terminated_by_supervisor = True
        try:
            if force or os.name == "nt":
                handle.process.terminate()
            else:
                handle.process.send_signal(signal.SIGTERM)
                try:
                    await asyncio.wait_for(handle.process.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    handle.process.kill()
        except ProcessLookupError:
            pass
        except Exception:
            handle.process.kill()
        return True

    async def reap_session(self, session_id: str, force: bool = False) -> int:
        """Terminate all processes for a session. Returns count reaped."""
        async with self._lock:
            pids = list(self._session_index.get(session_id, set()))

        reaped = 0
        for pid in pids:
            if await self.terminate(pid, force=force):
                reaped += 1

        async with self._lock:
            self._session_index.pop(session_id, None)
            self._total_reaped += reaped

        return reaped

    async def reap_all(self, force: bool = False) -> int:
        """Terminate all managed processes. Returns count reaped."""
        async with self._lock:
            all_pids = list(self._processes.keys())
            self._session_index.clear()

        reaped = 0
        for pid in all_pids:
            if await self.terminate(pid, force=force):
                reaped += 1

        async with self._lock:
            self._total_reaped += reaped

        return reaped

    async def get_session_info(self, session_id: str) -> Optional[SessionInfo]:
        """Get session metadata."""
        async with self._lock:
            pids = self._session_index.get(session_id, set())
            if not pids:
                return None
            processes = [self._processes[pid].info for pid in pids if pid in self._processes]
            if not processes:
                return None
            return SessionInfo(
                session_id=session_id,
                process_count=len(processes),
                running_count=sum(1 for p in processes if p.status == ProcessStatus.RUNNING),
                created_at=min(p.started_at for p in processes),
                last_activity=max(p.started_at for p in processes),
                tags={},
            )

    async def cleanup_exited(self, max_age_seconds: float = 3600) -> int:
        """Remove exited process handles older than max_age_seconds."""
        now = time.time()
        removed = 0
        async with self._lock:
            to_remove = [
                pid
                for pid, handle in self._processes.items()
                if handle.info.status
                in (ProcessStatus.EXITED, ProcessStatus.TERMINATED, ProcessStatus.FAILED)
                and handle.info.exited_at is not None
                and (now - handle.info.exited_at) > max_age_seconds
            ]
            for pid in to_remove:
                handle = self._processes.pop(pid, None)
                if handle:
                    self._session_index[handle.info.session_id].discard(pid)
                    removed += 1
            empty_sessions = [sid for sid, pids in self._session_index.items() if not pids]
            for sid in empty_sessions:
                self._session_index.pop(sid, None)
        return removed
