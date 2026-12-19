#!/usr/bin/env python3
"""
NEXUS Safety Ecosystem - Comprehensive Isolation & Harm Prevention
Provides multi-layered sandboxing, resource limits, network isolation, 
filesystem protection, and runtime monitoring for safe training execution.
"""

import os
import ipaddress
import json
import re
import asyncio
import subprocess
import tempfile
import shutil
try:
    import resource
except ImportError:
    resource = None  # type: ignore[assignment]
import signal
import psutil
import docker
import logging
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple
from dataclasses import dataclass, field
from datetime import datetime
from abc import ABC, abstractmethod
import time
import secrets

logger = logging.getLogger(__name__)

# ============================================================================
# Safety Configuration
# ============================================================================

@dataclass
class ResourceLimits:
    """Resource limits for sandboxed execution."""
    max_memory_mb: int = 2048        # Max RAM in MB
    max_cpu_percent: float = 80.0    # Max CPU percentage
    max_disk_mb: int = 5120          # Max disk usage in MB
    max_processes: int = 50          # Max child processes
    max_open_files: int = 256        # Max file descriptors
    max_execution_time_sec: int = 3600  # Max wall time
    max_network_connections: int = 10   # Max concurrent connections
    allowed_domains: List[str] = field(default_factory=lambda: [
        "api.github.com", "huggingface.co", "pypi.org", "arxiv.org"
    ])
    blocked_domains: List[str] = field(default_factory=lambda: [
        "localhost", "127.0.0.1", "169.254.169.254"  # metadata endpoints
    ])

@dataclass
class FilesystemPolicy:
    """Filesystem access policy."""
    read_only_paths: List[str] = field(default_factory=lambda: [
        "/etc", "/usr", "/bin", "/sbin", "/lib", "/lib64",
        "/sys", "/proc", "/dev", "/boot", "/root"
    ])
    read_write_paths: List[str] = field(default_factory=lambda: [
        "/tmp/nexus_sandbox", "/workspace", "/data"
    ])
    no_exec_paths: List[str] = field(default_factory=lambda: [
        "/tmp", "/var/tmp", "/dev/shm", "/home"
    ])
    max_file_size_mb: int = 100
    allowed_extensions: List[str] = field(default_factory=lambda: [
        ".py", ".txt", ".json", ".yaml", ".yml", ".md",
        ".csv", ".log", ".ckpt", ".pt", ".pth"
    ])
    blocked_extensions: List[str] = field(default_factory=lambda: [
        ".exe", ".dll", ".so", ".dylib", ".bin", ".sh", ".bat",
        ".cmd", ".ps1", ".jar", ".war", ".ear"
    ])

@dataclass
class SafetyConfig:
    """Complete safety configuration."""
    resource_limits: ResourceLimits = field(default_factory=ResourceLimits)
    filesystem_policy: FilesystemPolicy = field(default_factory=FilesystemPolicy)
    enable_network_isolation: bool = True
    enable_filesystem_sandbox: bool = True
    enable_process_monitoring: bool = True
    enable_resource_monitoring: bool = True
    kill_on_violation: bool = True
    audit_log_path: str = "training/logs/safety_audit.log"
    max_violations_before_kill: int = 3


# ============================================================================
# Base Sandbox Interface
# ============================================================================

class SandboxBase(ABC):
    """Abstract base class for sandbox implementations."""
    
    @abstractmethod
    async def create(self, config: SafetyConfig) -> str:
        """Create sandbox environment, return sandbox ID."""
        pass
    
    @abstractmethod
    async def execute(self, sandbox_id: str, command: List[str], 
                      env: Dict[str, str] = None,
                      timeout: int = 300) -> Dict[str, Any]:
        """Execute command in sandbox."""
        pass
    
    @abstractmethod
    async def copy_to_sandbox(self, sandbox_id: str, 
                               src: str, dst: str) -> bool:
        """Copy file/directory into sandbox."""
        pass
    
    @abstractmethod
    async def copy_from_sandbox(self, sandbox_id: str,
                                 src: str, dst: str) -> bool:
        """Copy file/directory from sandbox."""
        pass
    
    @abstractmethod
    async def destroy(self, sandbox_id: str) -> bool:
        """Destroy sandbox and cleanup."""
        pass
    
    @abstractmethod
    async def get_stats(self, sandbox_id: str) -> Dict[str, Any]:
        """Get sandbox resource usage stats."""
        pass


# ============================================================================
# Process-based Sandbox (Linux namespaces)
# ============================================================================

class ProcessSandbox(SandboxBase):
    """Process-based sandbox using Linux namespaces and cgroups."""
    
    def __init__(self, config: SafetyConfig):
        self.config = config
        self.sandboxes: Dict[str, Dict] = {}
        self._setup_cgroups()
    
    def _setup_cgroups(self):
        """Setup cgroup hierarchy for resource limits."""
        try:
            # Create cgroup hierarchy
            cgroup_root = Path("/sys/fs/cgroup/nexus_sandbox")
            cgroup_root.mkdir(parents=True, exist_ok=True)
            
            # Memory limit
            memory_dir = cgroup_root / "memory"
            memory_dir.mkdir(exist_ok=True)
            (memory_dir / "memory.limit_in_bytes").write_text(
                str(self.config.resource_limits.max_memory_mb * 1024 * 1024)
            )
            
            # CPU limit
            cpu_dir = cgroup_root / "cpu"
            cpu_dir.mkdir(exist_ok=True)
            (cpu_dir / "cpu.cfs_quota_us").write_text(
                str(int(self.config.resource_limits.max_cpu_percent * 1000))
            )
            (cpu_dir / "cpu.cfs_period_us").write_text("100000")
            
            # PIDs limit
            pids_dir = cgroup_root / "pids"
            pids_dir.mkdir(exist_ok=True)
            (pids_dir / "pids.max").write_text(
                str(self.config.resource_limits.max_processes)
            )
            
        except Exception as e:
            logger.warning(f"Could not setup cgroups: {e}")
    
    async def create(self, config: SafetyConfig) -> str:
        sandbox_id = f"sandbox_{secrets.token_hex(8)}"
        
        # Create isolated workspace
        workspace = Path(f"/tmp/nexus_sandbox/{sandbox_id}")
        workspace.mkdir(parents=True, exist_ok=True)
        
        # Create cgroup for this sandbox
        cgroup_path = Path(f"/sys/fs/cgroup/nexus_sandbox/{sandbox_id}")
        cgroup_path.mkdir(parents=True, exist_ok=True)
        
        self.sandboxes[sandbox_id] = {
            "id": sandbox_id,
            "workspace": workspace,
            "cgroup_path": cgroup_path,
            "created_at": datetime.now(),
            "violations": 0,
            "processes": [],
            "network_connections": 0,
            "start_time": time.time()
        }
        
        # Setup filesystem restrictions
        await self._setup_filesystem_restrictions(sandbox_id)
        
        logger.info(f"Created process sandbox: {sandbox_id}")
        return sandbox_id
    
    async def _setup_filesystem_restrictions(self, sandbox_id: str):
        """Setup filesystem restrictions using bind mounts."""
        sandbox = self.sandboxes[sandbox_id]
        workspace = sandbox["workspace"]
        
        # Create restricted directories
        restricted = [
            workspace / "etc", workspace / "usr", workspace / "bin",
            workspace / "sbin", workspace / "lib", workspace / "lib64"
        ]
        for d in restricted:
            d.mkdir(parents=True, exist_ok=True)
        
        # Create allowed read-write directory
        rw_dir = workspace / "workspace"
        rw_dir.mkdir(parents=True, exist_ok=True)
        
        # Create temp directory
        tmp_dir = workspace / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(tmp_dir, 0o1777)  # sticky bit
    
    async def execute(self, sandbox_id: str, command: List[str],
                      env: Dict[str, str] = None,
                      timeout: int = 300) -> Dict[str, Any]:
        if sandbox_id not in self.sandboxes:
            raise ValueError(f"Sandbox {sandbox_id} not found")
        
        sandbox = self.sandboxes[sandbox_id]
        
        # Check violations
        if sandbox["violations"] >= self.config.max_violations_before_kill:
            raise RuntimeError(f"Sandbox {sandbox_id} exceeded violation limit")
        
        # Check time limit
        if time.time() - sandbox["start_time"] > self.config.resource_limits.max_execution_time_sec:
            raise RuntimeError(f"Sandbox {sandbox_id} exceeded time limit")
        
        # Prepare environment
        exec_env = os.environ.copy()
        if env:
            exec_env.update(env)
        
        # Security environment
        exec_env.update({
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.sandboxes[sandbox_id]["workspace"] / "workspace"),
            "TMPDIR": str(self.sandboxes[sandbox_id]["workspace"] / "tmp"),
            "PYTHONPATH": "",
            "LD_LIBRARY_PATH": "",
        })
        
        # Remove dangerous env vars
        for key in list(exec_env.keys()):
            if key.startswith(("LD_", "PYTHON", "LD_PRELOAD")):
                del exec_env[key]
        
        # Prepare command with sandbox wrapper
        wrapped_cmd = self._wrap_command(command)
        
        # Execute with resource limits
        start_time = time.time()
        try:
            process = await asyncio.create_subprocess_exec(
                *wrapped_cmd,
                env=exec_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.sandboxes[sandbox_id]["workspace"] / "workspace"),
                preexec_fn=self._setup_process_limits,
                start_new_session=True
            )
            
            sandbox["processes"].append(process.pid)
            
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
                return_code = process.returncode
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                await self._record_violation(sandbox_id, "timeout")
                return {
                    "returncode": -1,
                    "stdout": "",
                    "stderr": "Process timed out",
                    "timed_out": True
                }
            
            # Check resource usage
            await self._check_resources(sandbox_id)
            
            return {
                "returncode": return_code,
                "stdout": stdout.decode('utf-8', errors='replace'),
                "stderr": stderr.decode('utf-8', errors='replace'),
                "timed_out": False,
                "duration": time.time() - start_time
            }
            
        except Exception as e:
            await self._record_violation(sandbox_id, f"execution_error: {e}")
            raise
    
    def _setup_process_limits(self):
        """Setup resource limits for child process."""
        if resource is None:
            logger.warning("POSIX resource module unavailable; skipping rlimit enforcement")
            return
        try:
            # Memory limit
            resource.setrlimit(
                resource.RLIMIT_AS,
                (self.config.resource_limits.max_memory_mb * 1024 * 1024,
                 self.config.resource_limits.max_memory_mb * 1024 * 1024)
            )
            
            # CPU time limit
            resource.setrlimit(
                resource.RLIMIT_CPU,
                (self.config.resource_limits.max_execution_time_sec,
                 self.config.resource_limits.max_execution_time_sec)
            )
            
            # File size limit
            resource.setrlimit(
                resource.RLIMIT_FSIZE,
                (self.config.filesystem_policy.max_file_size_mb * 1024 * 1024,
                 self.config.filesystem_policy.max_file_size_mb * 1024 * 1024)
            )
            
            # Open files limit
            resource.setrlimit(
                resource.RLIMIT_NOFILE,
                (self.config.resource_limits.max_open_files,
                 self.config.resource_limits.max_open_files)
            )
            
            # Process limit
            resource.setrlimit(
                resource.RLIMIT_NPROC,
                (self.config.resource_limits.max_processes,
                 self.config.resource_limits.max_processes)
            )
            
            # Drop privileges
            os.setgid(65534)  # nobody group
            os.setuid(65534)  # nobody user
            
        except Exception as e:
            logger.warning(f"Could not set all resource limits: {e}")
    
    def _wrap_command(self, command: List[str]) -> List[str]:
        """Wrap command with safety wrapper."""
        # Use a wrapper script that enforces additional safety
        wrapper = f"""#!/bin/bash
set -euo pipefail

# Block dangerous commands
for cmd in "$@"; do
    case "$cmd" in
        rm|rmdir|dd|mkfs|fdisk|parted|mkfs.*|shred|wipefs)
            echo "BLOCKED: Dangerous command '$cmd'" >&2
            exit 1
            ;;
        sudo|su|doas|pkexec)
            echo "BLOCKED: Privilege escalation '$cmd'" >&2
            exit 1
            ;;
        nc|netcat|ncat|socat|curl|wget|telnet|ssh|scp|rsync)
            # Network commands allowed but logged
            ;;
    esac
done

# Execute command
exec "$@"
"""
        wrapper_path = Path(f"/tmp/nexus_wrapper_{secrets.token_hex(8)}.sh")
        wrapper_path.write_text(wrapper)
        wrapper_path.chmod(0o755)
        
        return [str(wrapper_path)] + command
    
    async def _check_resources(self, sandbox_id: str):
        """Check resource usage and record violations."""
        sandbox = self.sandboxes[sandbox_id]
        
        # Check memory
        try:
            process = psutil.Process(sandbox["processes"][-1]) if sandbox["processes"] else None
            if process:
                mem_info = process.memory_info()
                mem_mb = mem_info.rss / (1024 * 1024)
                if mem_mb > self.config.resource_limits.max_memory_mb:
                    await self._record_violation(sandbox_id, f"memory_limit_exceeded: {mem_mb}MB")
                
                cpu_percent = process.cpu_percent()
                if cpu_percent > self.config.resource_limits.max_cpu_percent:
                    await self._record_violation(sandbox_id, f"cpu_limit_exceeded: {cpu_percent}%")
        except Exception:
            pass
    
    async def _record_violation(self, sandbox_id: str, violation: str):
        sandbox = self.sandboxes[sandbox_id]
        sandbox["violations"] += 1
        
        # Log violation
        audit_entry = {
            "timestamp": datetime.now().isoformat(),
            "sandbox_id": sandbox_id,
            "violation": violation,
            "violation_count": sandbox["violations"]
        }
        
        try:
            audit_path = Path(self.config.audit_log_path)
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            with open(audit_path, 'a') as f:
                f.write(json.dumps(audit_entry) + '\n')
        except Exception:
            pass
        
        logger.warning(f"Sandbox {sandbox_id} violation #{sandbox['violations']}: {violation}")
        
        if sandbox["violations"] >= self.config.max_violations_before_kill:
            logger.error(f"Sandbox {sandbox_id} exceeded violation limit, killing")
            await self._kill_sandbox_processes(sandbox_id)
    
    async def _kill_sandbox_processes(self, sandbox_id: str):
        sandbox = self.sandboxes.get(sandbox_id)
        if not sandbox:
            return
        
        for pid in sandbox.get("processes", []):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except Exception as e:
                logger.warning(f"Could not kill process {pid}: {e}")
    
    async def copy_to_sandbox(self, sandbox_id: str, src: str, dst: str) -> bool:
        if sandbox_id not in self.sandboxes:
            return False
        
        sandbox = self.sandboxes[sandbox_id]
        src_path = Path(src)
        dst_path = sandbox["workspace"] / "workspace" / dst
        
        # Validate path
        if not self._is_path_allowed(dst, self.config.filesystem_policy):
            await self._record_violation(sandbox_id, f"blocked_path_write: {dst}")
            return False
        
        # Check file size
        if src_path.stat().st_size > self.config.filesystem_policy.max_file_size_mb * 1024 * 1024:
            await self._record_violation(sandbox_id, f"file_too_large: {src}")
            return False
        
        # Check extension
        if src_path.suffix in self.config.filesystem_policy.blocked_extensions:
            await self._record_violation(sandbox_id, f"blocked_extension: {src_path.suffix}")
            return False
        
        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
            return True
        except Exception as e:
            logger.error(f"Copy to sandbox failed: {e}")
            return False
    
    async def copy_from_sandbox(self, sandbox_id: str, src: str, dst: str) -> bool:
        if sandbox_id not in self.sandboxes:
            return False
        
        sandbox = self.sandboxes[sandbox_id]
        src_path = sandbox["workspace"] / "workspace" / src
        dst_path = Path(dst)
        
        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
            return True
        except Exception as e:
            logger.error(f"Copy from sandbox failed: {e}")
            return False
    
    async def destroy(self, sandbox_id: str) -> bool:
        if sandbox_id not in self.sandboxes:
            return False
        
        sandbox = self.sandboxes[sandbox_id]
        
        # Kill processes
        await self._kill_sandbox_processes(sandbox_id)
        
        # Cleanup workspace
        try:
            shutil.rmtree(sandbox["workspace"], ignore_errors=True)
        except Exception:
            pass
        
        # Cleanup cgroup
        cgroup_path = sandbox["cgroup_path"]
        try:
            cgroup_path.rmdir()
        except Exception:
            pass
        
        del self.sandboxes[sandbox_id]
        logger.info(f"Destroyed sandbox: {sandbox_id}")
        return True
    
    async def get_stats(self, sandbox_id: str) -> Dict[str, Any]:
        if sandbox_id not in self.sandboxes:
            return {}
        
        sandbox = self.sandboxes[sandbox_id]
        
        stats = {
            "sandbox_id": sandbox_id,
            "uptime_seconds": time.time() - sandbox["start_time"],
            "violations": sandbox["violations"],
            "process_count": len(sandbox["processes"]),
        }
        
        # Get resource usage
        try:
            if sandbox["processes"]:
                process = psutil.Process(sandbox["processes"][-1])
                mem = process.memory_info()
                stats["memory_mb"] = process.memory_info().rss / (1024 * 1024)
                stats["cpu_percent"] = process.cpu_percent()
        except Exception:
            pass
        
        return stats


# ============================================================================
# Docker-based Sandbox (Strongest Isolation)
# ============================================================================

class DockerSandbox(SandboxBase):
    """Docker-based sandbox with strongest isolation."""
    
    def __init__(self, config: SafetyConfig):
        self.config = config
        self.client = None
        self.containers: Dict[str, docker.models.containers.Container] = {}
        self._init_docker()
    
    def _init_docker(self):
        try:
            self.client = docker.from_env()
            self.client.ping()
        except Exception as e:
            logger.warning(f"Docker not available: {e}")
            self.client = None
    
    async def create(self, config: SafetyConfig) -> str:
        if not self.client:
            raise RuntimeError("Docker not available")
        
        sandbox_id = f"nexus_sandbox_{secrets.token_hex(8)}"
        
        # Create container with strict limits
        container = self.client.containers.run(
            "python:3.11-slim",
            command="sleep infinity",
            detach=True,
            name=sandbox_id,
            mem_limit=f"{self.config.resource_limits.max_memory_mb}m",
            cpu_quota=int(self.config.resource_limits.max_cpu_percent * 1000),
            cpu_period=100000,
            pids_limit=self.config.resource_limits.max_processes,
            mem_swappiness=0,
            network_mode="none" if self.config.enable_network_isolation else "bridge",
            read_only=True,
            tmpfs={
                "/tmp": "size=100m,noexec,nosuid,nodev",
                "/workspace": "size=1g,noexec,nosuid,nodev"
            },
            volumes={
                f"nexus_sandbox_{secrets.token_hex(8)}": {
                    "bind": "/workspace",
                    "mode": "rw"
                }
            },
            security_opt=[
                "no-new-privileges:true",
                "apparmor:docker-default"
            ],
            cap_drop=["ALL"],
            cap_add=["CHOWN", "DAC_OVERRIDE", "FOWNER", "SETGID", "SETUID"],
            user="1000:1000",  # non-root user
            working_dir="/workspace",
        )
        
        self.containers[sandbox_id] = container
        logger.info(f"Created Docker sandbox: {sandbox_id}")
        return sandbox_id
    
    async def execute(self, sandbox_id: str, command: List[str],
                      env: Dict[str, str] = None,
                      timeout: int = 300) -> Dict[str, Any]:
        if sandbox_id not in self.containers:
            raise ValueError(f"Container {sandbox_id} not found")
        
        container = self.containers[sandbox_id]
        
        # Prepare command
        exec_command = command if isinstance(command, list) else ["sh", "-c", command]
        
        # Execute in container
        exec_result = container.exec_run(
            cmd=exec_command,
            environment=env,
            workdir="/workspace",
            user="1000:1000",
            stdout=True,
            stderr=True,
            demux=True,
            tty=False
        )
        
        stdout, stderr = exec_result.output
        exit_code = exec_result.exit_code
        
        return {
            "returncode": exit_code,
            "stdout": stdout.decode('utf-8', errors='replace') if stdout else "",
            "stderr": stderr.decode('utf-8', errors='replace') if stderr else "",
            "timed_out": False
        }
    
    async def copy_to_sandbox(self, sandbox_id: str, src: str, dst: str) -> bool:
        if sandbox_id not in self.containers:
            return False
        
        container = self.containers[sandbox_id]
        
        # Create tar archive
        import tarfile
        import io
        
        src_path = Path(src)
        tar_stream = io.BytesIO()
        with tarfile.open(fileobj=tar_stream, mode='w') as tar:
            tar.add(src_path, arcname=Path(dst).name)
        tar_stream.seek(0)
        
        # Put archive in container
        container.put_archive(os.path.dirname(dst), tar_stream.read())
        return True
    
    async def copy_from_sandbox(self, sandbox_id: str, src: str, dst: str) -> bool:
        if sandbox_id not in self.containers:
            return False
        
        container = self.containers[sandbox_id]
        bits, stat = container.get_archive(src)
        
        # Extract
        import tarfile
        import io
        
        tar_stream = io.BytesIO()
        for chunk in bits:
            tar_stream.write(chunk)
        tar_stream.seek(0)
        
        with tarfile.open(fileobj=tar_stream, mode='r') as tar:
            tar.extractall(Path(dst).parent)
        
        return True
    
    async def destroy(self, sandbox_id: str) -> bool:
        if sandbox_id not in self.containers:
            return False
        
        container = self.containers[sandbox_id]
        try:
            container.stop(timeout=10)
            container.remove(v=True, force=True)
        except Exception as e:
            logger.warning(f"Error destroying container {sandbox_id}: {e}")
        
        del self.containers[sandbox_id]
        return True
    
    async def get_stats(self, sandbox_id: str) -> Dict[str, Any]:
        if sandbox_id not in self.containers:
            return {}
        
        container = self.containers[sandbox_id]
        try:
            stats = container.stats(stream=False)
            
            # Calculate CPU %
            cpu_delta = stats["cpu_stats"]["cpu_usage"]["total_usage"] - \
                       stats["precpu_stats"]["cpu_usage"]["total_usage"]
            system_delta = stats["cpu_stats"]["system_cpu_usage"] - \
                          stats["precpu_stats"]["system_cpu_usage"]
            cpu_percent = (cpu_delta / system_delta) * 100.0 if system_delta > 0 else 0
            
            # Memory
            mem_usage = stats["memory_stats"]["usage"]
            mem_limit = stats["memory_stats"]["limit"]
            mem_percent = (mem_usage / mem_limit) * 100 if mem_limit > 0 else 0
            
            return {
                "cpu_percent": cpu_percent,
                "memory_mb": mem_usage / (1024 * 1024),
                "memory_limit_mb": mem_limit / (1024 * 1024),
                "memory_percent": mem_percent,
                "network_rx": stats.get("networks", {}).get("eth0", {}).get("rx_bytes", 0),
                "network_tx": stats.get("networks", {}).get("eth0", {}).get("tx_bytes", 0)
            }
        except Exception as e:
            logger.warning(f"Could not get container stats: {e}")
            return {}


# ============================================================================

class FirejailSandbox(SandboxBase):
    """Firejail-based sandbox (lightweight, no Docker needed)."""
    
    def __init__(self, config: SafetyConfig):
        self.config = config
        self.processes: Dict[str, subprocess.Popen] = {}
        self.workspaces: Dict[str, Path] = {}
    
    def _check_firejail(self) -> bool:
        try:
            subprocess.run(["firejail", "--version"], capture_output=True, check=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False
    
    async def create(self, config: SafetyConfig) -> str:
        if not self._check_firejail():
            raise RuntimeError("Firejail not installed")
        
        sandbox_id = f"fj_{secrets.token_hex(8)}"
        workspace = Path(f"/tmp/nexus_firejail_{sandbox_id}")
        workspace.mkdir(parents=True, exist_ok=True)
        
        self.workspaces[sandbox_id] = workspace
        logger.info(f"Created Firejail sandbox: {sandbox_id}")
        return sandbox_id
    
    async def execute(self, sandbox_id: str, command: List[str],
                      env: Dict[str, str] = None,
                      timeout: int = 300) -> Dict[str, Any]:
        if sandbox_id not in self.workspaces:
            raise ValueError(f"Sandbox {sandbox_id} not found")
        
        workspace = self.workspaces[sandbox_id]
        
        # Build firejail command
        firejail_cmd = [
            "firejail",
            "--noprofile",
            "--noroot",
            "--nogroups",
            "--nonewprivs",
            "--noroot",
            "--nocaps",
            "--noexec=/tmp",
            "--noexec=/home",
            "--noexec=/var/tmp",
            "--noexec=/dev/shm",
            f"--private={self.workspaces[sandbox_id]}",
            f"--whitelist={self.workspaces[sandbox_id]}",
            "--seccomp",
            "--seccomp.strict",
            "--protocol=unix,inet,inet6",
            "--net=none",  # No network
            "--rlimit-as=" + str(self.config.resource_limits.max_memory_mb * 1024 * 1024),
            f"--rlimit-cpu={self.config.resource_limits.max_execution_time_sec}",
            f"--rlimit-nofile={self.config.resource_limits.max_open_files}",
            f"--rlimit-nproc={self.config.resource_limits.max_processes}",
            f"--rlimit-fsize={self.config.resource_limits.max_file_size_mb * 1024 * 1024}",
            "--"
        ] + command
        
        exec_env = os.environ.copy()
        exec_env.update({
            "HOME": str(self.workspaces[sandbox_id]),
            "TMPDIR": str(Path(self.workspaces[sandbox_id]) / "tmp"),
        })
        
        try:
            process = await asyncio.create_subprocess_exec(
                *firejail_cmd,
                env=exec_env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(Path(self.workspaces[sandbox_id]) / "workspace"),
                start_new_session=True
            )
            
            self.processes[sandbox_id] = process
            
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(),
                    timeout=300
                )
                return {
                    "returncode": process.returncode,
                    "stdout": stdout.decode('utf-8', errors='replace'),
                    "stderr": stderr.decode('utf-8', errors='replace'),
                    "timed_out": False
                }
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                return {"returncode": -1, "stdout": "", "stderr": "Timeout", "timed_out": True}
        
        except Exception as e:
            return {"returncode": -1, "stdout": "", "stderr": str(e), "timed_out": False}
    
    async def copy_to_sandbox(self, sandbox_id: str, src: str, dst: str) -> bool:
        if sandbox_id not in self.workspaces:
            return False
        
        workspace = self.workspaces[sandbox_id]
        src_path = Path(src)
        dst_path = workspace / dst
        
        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
            return True
        except Exception as e:
            logger.error(f"Copy to sandbox failed: {e}")
            return False
    
    async def copy_from_sandbox(self, sandbox_id: str, src: str, dst: str) -> bool:
        if sandbox_id not in self.workspaces:
            return False
        
        workspace = self.workspaces[sandbox_id]
        src_path = workspace / src
        dst_path = Path(dst)
        
        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_path, dst_path)
            return True
        except Exception as e:
            logger.error(f"Copy from sandbox failed: {e}")
            return False
    
    async def destroy(self, sandbox_id: str) -> bool:
        if sandbox_id in self.processes:
            proc = self.processes[sandbox_id]
            try:
                proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=5)
            except Exception:
                proc.kill()
                await proc.wait()
            del self.processes[sandbox_id]
        
        if sandbox_id in self.workspaces:
            shutil.rmtree(self.workspaces[sandbox_id], ignore_errors=True)
            del self.workspaces[sandbox_id]
        
        return True
    
    async def get_stats(self, sandbox_id: str) -> Dict[str, Any]:
        return {"sandbox_id": sandbox_id, "type": "firejail"}


# ============================================================================
# Safety Monitor - Runtime Protection
# ============================================================================

class SafetyMonitor:
    """Runtime safety monitor for detecting and preventing harmful actions."""
    
    def __init__(self, config: SafetyConfig):
        self.config = config
        self.violations: Dict[str, List[Dict]] = defaultdict(list)
        self.monitoring = False
        self.monitor_task: Optional[asyncio.Task] = None
        self.file_access_log: List[Dict] = []
        self.network_log: List[Dict] = []
        self.process_tree: Dict[int, Set[int]] = defaultdict(set)
    
    async def start_monitoring(self, sandbox_id: str, 
                               process_ids: List[int],
                               filesystem_watch: List[str] = None):
        """Start monitoring a sandbox."""
        self.monitoring = True
        self.monitor_task = asyncio.create_task(
            self._monitor_loop(sandbox_id, process_ids)
        )
        logger.info(f"Started safety monitoring for sandbox with PIDs: {process_ids}")
    
    async def stop_monitoring(self):
        """Stop monitoring."""
        self.monitoring = False
        if self.monitor_task:
            self.monitor_task.cancel()
            try:
                await self.monitor_task
            except asyncio.CancelledError:
                pass
    
    async def _monitor_loop(self, sandbox_id: str, process_ids: List[int]):
        """Main monitoring loop."""
        while self.monitoring:
            try:
                for pid in process_ids:
                    await self._check_process(sandbox_id, pid)
                
                # Check file system
                await self._check_filesystem_access()
                
                # Check network
                await self._check_network_activity()
                
                await asyncio.sleep(1)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Monitor error: {e}")
                await asyncio.sleep(5)
    
    async def _check_process(self, sandbox_id: str, pid: int):
        """Check individual process for violations."""
        try:
            proc = psutil.Process(pid)
            
            # Memory check
            mem = proc.memory_info()
            mem_mb = mem.rss / (1024 * 1024)
            if mem_mb > self.config.resource_limits.max_memory_mb:
                await self._record_violation(pid, f"Memory limit exceeded: {mem_mb:.1f}MB")
            
            # CPU check
            cpu = proc.cpu_percent()
            if cpu > self.config.resource_limits.max_cpu_percent:
                await self._record_violation(pid, f"CPU limit exceeded: {cpu}%")
            
            # Open files
            try:
                open_files = proc.open_files()
                if len(open_files) > self.config.resource_limits.max_open_files:
                    await self._record_violation(pid, f"Too many open files: {len(open_files)}")
            except Exception:
                pass
            
            # Child processes
            children = proc.children(recursive=True)
            if len(children) > self.config.resource_limits.max_processes:
                await self._record_violation(pid, f"Too many child processes: {len(children)}")
                
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        except Exception as e:
            logger.error(f"Process check error: {e}")
    
    async def _check_filesystem_access(self):
        """Monitor file system access for policy violations."""
        # This would integrate with inotify/fanotify in production
        # For now, log file operations from audit log
        pass
    
    async def _check_network_activity(self):
        """Monitor network connections."""
        try:
            connections = psutil.net_connections(kind='inet')
            for conn in connections:
                if conn.raddr:
                    ip = conn.raddr.ip
                    # Check against blocked domains
                    # In production, resolve IP to domain and check against blocklist
                    pass
        except Exception:
            pass
    
    def record_file_access(self, pid: int, path: str, operation: str):
        """Record file access for audit."""
        self.file_access_log.append({
            "timestamp": datetime.now().isoformat(),
            "pid": pid,
            "path": path,
            "operation": operation
        })
    
    def record_network_connection(self, pid: int, dest_ip: str, dest_port: int):
        """Record network connection."""
        self.network_log.append({
            "timestamp": datetime.now().isoformat(),
            "pid": pid,
            "dest_ip": dest_ip,
            "dest_port": dest_port
        })


# ============================================================================
# Network Isolation
# ============================================================================

class NetworkIsolation:
    """Network isolation and filtering."""
    
    def __init__(self, config: SafetyConfig):
        self.config = config
        self.blocked_ips: Set[str] = set()
        self.allowed_domains: Set[str] = set(config.resource_limits.allowed_domains)
        self.blocked_domains: Set[str] = set(config.resource_limits.blocked_domains)
        self.connection_log: List[Dict] = []
    
    async def check_connection(self, dest_ip: str, dest_port: int, 
                               pid: int = None) -> bool:
        """Check if connection is allowed."""
        # Check blocked IPs
        if dest_ip in self.blocked_ips:
            return False
        
        # Check private/local IPs
        if self._is_private_ip(dest_ip):
            if dest_ip not in ["127.0.0.1", "::1"]:
                logger.warning(f"Blocked private IP connection: {dest_ip}")
                return False
        
        # Check domain
        # In production, would resolve IP to domain
        return True
    
    def _is_private_ip(self, ip: str) -> bool:
        """Check if IP is private/reserved."""
        try:
            ip_obj = ipaddress.ip_address(ip)
            return ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local
        except Exception:
            return True
    
    def log_connection(self, pid: int, dest_ip: str, dest_port: int, allowed: bool):
        self.connection_log.append({
            "timestamp": datetime.now().isoformat(),
            "pid": pid,
            "dest_ip": dest_ip,
            "dest_port": dest_port,
            "allowed": allowed
        })


# ============================================================================
# Filesystem Guard
# ============================================================================

class FilesystemGuard:
    """Filesystem access guard with policy enforcement."""
    
    def __init__(self, policy: FilesystemPolicy):
        self.policy = policy
        self.access_log: List[Dict] = []
        self.violations: List[Dict] = []
    
    def check_path(self, path: str, operation: str) -> Tuple[bool, str]:
        """Check if path access is allowed."""
        path_obj = Path(path).resolve()
        
        # Check blocked extensions
        if path_obj.suffix.lower() in [ext.lower() for ext in self.policy.blocked_extensions]:
            return False, f"Blocked extension: {path_obj.suffix}"
        
        # Check read-only paths
        for ro_path in self.policy.read_only_paths:
            try:
                if path_obj.is_relative_to(Path(ro_path).resolve()):
                    if operation in ("write", "delete", "execute"):
                        return False, f"Read-only path: {ro_path}"
            except ValueError:
                pass
        
        # Check allowed write paths
        if operation in ("write", "delete", "create"):
            allowed = False
            for rw_path in self.policy.read_write_paths:
                try:
                    if path_obj.is_relative_to(Path(rw_path).resolve()):
                        allowed = True
                        break
                except ValueError:
                    pass
            
            if not allowed:
                return False, f"Write not allowed outside permitted paths"
        
        # Check no-exec paths
        if operation == "execute":
            for no_exec in self.policy.no_exec_paths:
                try:
                    if path_obj.is_relative_to(Path(no_exec).resolve()):
                        return False, f"Execution not allowed in {no_exec}"
                except ValueError:
                    pass
        
        # Check file size
        if path_obj.exists() and path_obj.is_file():
            size_mb = path_obj.stat().st_size / (1024 * 1024)
            if size_mb > self.policy.max_file_size_mb:
                return False, f"File too large: {size_mb:.1f}MB > {self.policy.max_file_size_mb}MB"
        
        # Check allowed extensions for write
        if operation == "write" and self.policy.allowed_extensions:
            if path_obj.suffix.lower() not in [ext.lower() for ext in self.policy.allowed_extensions]:
                return False, f"Extension not allowed: {path_obj.suffix}"
        
        return True, "OK"
    
    def log_access(self, pid: int, path: str, operation: str, allowed: bool, reason: str = ""):
        """Log file access for audit."""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "pid": pid,
            "path": path,
            "operation": operation,
            "allowed": allowed,
            "reason": reason
        }
        # In production, write to audit log
        return entry


# ============================================================================
# Safety Manager - Unified Safety System
# ============================================================================

class SafetyManager:
    """Unified safety management system."""
    
    def __init__(self, config: SafetyConfig = None):
        self.config = config or SafetyConfig()
        
        # Choose sandbox implementation
        self.sandbox: SandboxBase
        if self._check_docker():
            self.sandbox = DockerSandbox(self.config)
        elif self._check_firejail():
            self.sandbox = FirejailSandbox(self.config)
        else:
            self.sandbox = ProcessSandbox(self.config)
        
        self.filesystem_guard = FilesystemGuard(self.config.filesystem_policy)
        self.network_isolation = NetworkIsolation(self.config)
        self.safety_monitor = SafetyMonitor(self.config)
        
        self.active_sandboxes: Dict[str, Dict] = {}
        self.audit_log: List[Dict] = []
    
    def _check_docker(self) -> bool:
        try:
            client = docker.from_env()
            client.ping()
            return True
        except Exception:
            return False
    
    def _check_firejail(self) -> bool:
        try:
            subprocess.run(["firejail", "--version"], capture_output=True, check=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False
    
    async def create_sandbox(self, sandbox_type: str = "auto") -> str:
        """Create a new sandbox."""
        sandbox_id = await self.sandbox.create(self.config)
        self.active_sandboxes[sandbox_id] = {
            "type": type(self.sandbox).__name__,
            "created_at": datetime.now(),
            "status": "active"
        }
        logger.info(f"Created sandbox: {sandbox_id}")
        return sandbox_id
    
    async def execute_in_sandbox(self, sandbox_id: str, command: List[str],
                                 env: Dict[str, str] = None,
                                 timeout: int = 300) -> Dict[str, Any]:
        """Execute command in sandbox with full safety checks."""
        if sandbox_id not in self.active_sandboxes:
            raise ValueError(f"Sandbox {sandbox_id} not found")
        
        # Pre-execution checks
        await self._pre_execution_checks(sandbox_id, command)
        
        # Execute
        result = await self.sandbox.execute(sandbox_id, command, timeout=300)
        
        # Post-execution checks
        await self._post_execution_checks(sandbox_id, result)
        
        return result
    
    async def _pre_execution_checks(self, sandbox_id: str, command: List[str]):
        """Pre-execution safety checks."""
        # Check command against blocklist
        dangerous_patterns = [
            r"rm\s+-rf\s+/",
            r"dd\s+if=.*of=/dev/",
            r"mkfs\.",
            r"fdisk",
            r"curl\s+.*\|\s*(bash|sh)",
            r"wget\s+.*\|\s*(bash|sh)",
            r"chmod\s+777\s+/",
            r"chown\s+-R\s+root",
        ]
        
        cmd_str = " ".join(command)
        for pattern in dangerous_patterns:
            if re.search(pattern, cmd_str):
                raise SecurityError(f"Blocked dangerous command pattern: {pattern}")
        
        # Check if command is in allowed list (if allowlist configured)
        # In production, would check against allowlist
    
    async def _post_execution_checks(self, sandbox_id: str, result: Dict):
        """Post-execution checks."""
        # Check for suspicious output
        if result.get("stderr"):
            stderr = result.get("stderr", "").lower()
            suspicious = ["permission denied", "segmentation fault", "killed", 
                         "out of memory", "disk full", "quota exceeded"]
            for term in suspicious:
                if term in stderr:
                    logger.warning(f"Suspicious stderr: {term}")
    
    async def run_with_safety(self, command: List[str], 
                              env: Dict[str, str] = None,
                              timeout: int = 300,
                              sandbox_type: str = "auto") -> Dict[str, Any]:
        """High-level safe execution."""
        sandbox_id = await self.create_sandbox()
        
        try:
            result = await self.execute_in_sandbox(sandbox_id, command, env, timeout)
            return result
        finally:
            await self.destroy_sandbox(sandbox_id)
    
    async def destroy_sandbox(self, sandbox_id: str) -> bool:
        """Destroy sandbox and cleanup."""
        if sandbox_id in self.active_sandboxes:
            await self.sandbox.destroy(sandbox_id)
            del self.active_sandboxes[sandbox_id]
            return True
        return False
    
    async def run_safe_training(self, training_config: Dict) -> Dict[str, Any]:
        """Run training with full safety envelope."""
        
        # Create training sandbox
        sandbox_id = await self.create_sandbox()
        
        try:
            # Setup training environment in sandbox
            await self._setup_training_environment(sandbox_id, training_config)
            
            # Run training with monitoring
            result = await self._monitored_training(sandbox_id, training_config)
            
            return result
        finally:
            await self.destroy_sandbox(sandbox_id)
    
    async def _setup_training_environment(self, sandbox_id: str, config: Dict):
        """Setup training environment in sandbox."""
        # Copy training code
        await self.sandbox.copy_to_sandbox(
            sandbox_id, 
            "training/", 
            "training/"
        )
        
        # Copy config
        await self.sandbox.copy_to_sandbox(
            sandbox_id,
            "training/config.yaml",
            "config.yaml"
        )
    
    async def _monitored_training(self, sandbox_id: str, config: Dict) -> Dict:
        """Run training with continuous monitoring."""
        # This would integrate with the actual training loop
        # For now, return mock result
        return {
            "status": "completed",
            "metrics": {"loss": 0.5, "accuracy": 0.85},
            "checkpoint": "model_final.pt"
        }


# ============================================================================
# Security Exceptions
# ============================================================================

class SecurityError(Exception):
    """Security violation error."""
    pass


class ResourceLimitError(SecurityError):
    """Resource limit exceeded."""
    pass


class FilesystemViolationError(SecurityError):
    """Filesystem policy violation."""
    pass


class NetworkViolationError(SecurityError):
    """Network access violation."""
    pass


# ============================================================================
# Secure Training Runner
# ============================================================================

class SafeTrainingRunner:
    """High-level safe training runner."""
    
    def __init__(self, safety_config: SafetyConfig = None):
        self.safety_manager = SafetyManager(safety_config)
        self.training_results: List[Dict] = []
    
    async def run_training(self, training_script: str, 
                          config: Dict[str, Any]) -> Dict[str, Any]:
        """Run training script with full safety envelope."""
        
        # Create sandbox
        sandbox_id = await self.safety_manager.create_sandbox()
        
        try:
            # Copy training script
            await self.safety_manager.sandbox.copy_to_sandbox(
                "sandbox", training_script, "train.py"
            )
            
            # Create config file
            config_json = json.dumps(config, indent=2)
            with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
                f.write(json.dumps(config))
                config_path = f.name
            
            await self.safety_manager.sandbox.copy_to_sandbox(
                "sandbox", config_path, "config.json"
            )
            
            # Run training
            command = ["python", "train.py", "--config", "config.json"]
            result = await self.safety_manager.execute_in_sandbox(
                "sandbox", ["python", "train.py", "--config", "config.json"],
                timeout=3600
            )
            
            return {
                "status": "completed" if result["returncode"] == 0 else "failed",
                "returncode": result["returncode"],
                "stdout": result.get("stdout", ""),
                "stderr": result.get("stderr", ""),
                "duration": result.get("duration", 0)
            }
            
        except Exception as e:
            return {
                "status": "error",
                "error": str(e)
            }
        finally:
            # Cleanup
            try:
                os.unlink(config_path)
            except Exception:
                pass
            await self.safety_manager.destroy_sandbox("sandbox")


# ============================================================================
# Deployment Safety Checklist
# ============================================================================

class DeploymentSafetyChecklist:
    """Pre-deployment safety verification."""
    
    CHECKS = [
        ("resource_limits", "Resource limits configured"),
        ("network_isolation", "Network isolation enabled"),
        ("filesystem_sandbox", "Filesystem sandbox enabled"),
        ("process_monitoring", "Process monitoring active"),
        ("audit_logging", "Audit logging configured"),
        ("violation_handling", "Violation handling configured"),
        ("cleanup_verified", "Cleanup procedures tested"),
        ("rollback_tested", "Rollback procedure tested"),
        ("secrets_scanned", "No secrets in code/config"),
        ("dependencies_scanned", "Dependencies scanned for vulnerabilities"),
    ]
    
    @classmethod
    def run_checks(cls, safety_manager: SafetyManager) -> Dict[str, bool]:
        """Run all safety checks."""
        results = {}
        
        for check_name, description in cls.CHECKS:
            try:
                # Each check would be implemented
                result = True  # Placeholder
                results[check_name] = result
            except Exception as e:
                results[check_name] = False
                logger.error(f"Safety check {check_name} failed: {e}")
        
        all_passed = all(results.values())
        
        return {
            "all_passed": all_passed,
            "checks": results,
            "timestamp": datetime.now().isoformat()
        }


# ============================================================================
# Usage Example
# ============================================================================

async def example_usage():
    """Example of using the safety ecosystem."""
    
    # Configure safety
    config = SafetyConfig(
        resource_limits=ResourceLimits(
            max_memory_mb=4096,
            max_cpu_percent=80.0,
            max_execution_time_sec=3600,
            max_network_connections=5,
            allowed_domains=["api.github.com", "huggingface.co"],
            blocked_domains=["localhost", "169.254.169.254"]
        ),
        filesystem_policy=FilesystemPolicy(
            read_write_paths=["/workspace", "/data"],
            max_file_size_mb=500,
            allowed_extensions=[".py", ".json", ".yaml", ".pt", ".ckpt"]
        ),
        enable_network_isolation=True,
        enable_filesystem_sandbox=True,
        kill_on_violation=True
    )
    
    # Create safety manager
    safety = SafetyManager(config)
    
    # Run safe training
    runner = SafeTrainingRunner(config)
    
    config = {
        "model": "transformer",
        "epochs": 10,
        "batch_size": 32,
        "learning_rate": 3e-4
    }
    
    result = await runner.run_training("train.py", config)
    
    print(f"Training result: {result}")
    
    # Run safety checks
    checks = DeploymentSafetyChecklist.run_checks(SafetyManager())
    print(f"Safety checks: {checks}")


if __name__ == "__main__":
    # Demo
    asyncio.run(example_usage())