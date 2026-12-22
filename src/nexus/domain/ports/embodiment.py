"""Hexagonal ports for embodied spatial simulation (SpatialArenaPort) & hardware watchdogs (EmbodimentPort)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SpatialPose:
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    yaw_rad: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "z": round(self.z, 4),
            "yaw_rad": round(self.yaw_rad, 4),
        }


@dataclass(frozen=True)
class VoxelObstacle:
    x: float
    y: float
    z: float
    radius: float = 0.5

    def as_dict(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "z": self.z, "radius": self.radius}


@dataclass(frozen=True)
class SpatialSnapshot:
    tick: int
    pose: SpatialPose
    rays: tuple[float, ...]
    obstacles: tuple[VoxelObstacle, ...]
    backend: str = "python_ref"
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "tick": self.tick,
            "backend": self.backend,
            "pose": self.pose.as_dict(),
            "rays": [round(r, 3) for r in self.rays],
            "obstacles": [o.as_dict() for o in self.obstacles],
            "metadata": dict(self.metadata),
        }


class SpatialArenaPort(ABC):
    """Port implemented by pure-Python reference engine or native C99/C++17 ``nexus_world``."""

    @abstractmethod
    def step(self, *, linear_vel: float, angular_vel: float, dt_s: float = 0.1) -> SpatialSnapshot: ...

    @abstractmethod
    def snapshot(self) -> SpatialSnapshot: ...

    @abstractmethod
    def add_obstacle(self, obstacle: VoxelObstacle) -> None: ...


@dataclass(frozen=True)
class ActuatorCommand:
    linear_vel: float
    angular_vel: float
    source: str = "cortex"


@dataclass(frozen=True)
class WatchdogResult:
    accepted: bool
    clamped_linear_vel: float
    clamped_angular_vel: float
    reason: str
    estop_engaged: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "clamped_linear_vel": round(self.clamped_linear_vel, 4),
            "clamped_angular_vel": round(self.clamped_angular_vel, 4),
            "reason": self.reason,
            "estop_engaged": self.estop_engaged,
        }


class EmbodimentPort(ABC):
    """Hardware-safety boundary enforcing velocity bounds & dead-man watchdog fallback."""

    @abstractmethod
    def apply_command(self, cmd: ActuatorCommand) -> WatchdogResult: ...

    @abstractmethod
    def check_deadman(self) -> WatchdogResult: ...

    @abstractmethod
    def status(self) -> dict[str, Any]: ...
