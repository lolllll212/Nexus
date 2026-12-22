"""Deterministic reference SpatialArenaPort & SafetyWatchdogEmbodiment adapters."""

from __future__ import annotations

import math
import threading
import time
from typing import Any

from nexus.domain.ports.embodiment import (
    ActuatorCommand,
    EmbodimentPort,
    SpatialArenaPort,
    SpatialPose,
    SpatialSnapshot,
    VoxelObstacle,
    WatchdogResult,
)


class DeterministicSpatialArena(SpatialArenaPort):
    """Zero-dependency SDF raycast arena mirroring the future native C99/C++17 ``nexus_world`` core."""

    def __init__(
        self,
        *,
        max_ray_range: float = 12.0,
        ray_count: int = 8,
        arena_radius: float = 10.0,
    ) -> None:
        self._lock = threading.Lock()
        self._tick = 0
        self._pose = SpatialPose()
        self._max_ray_range = max(1.0, float(max_ray_range))
        self._ray_count = max(4, min(64, int(ray_count)))
        self._arena_radius = max(2.0, float(arena_radius))
        self._obstacles: list[VoxelObstacle] = [
            VoxelObstacle(x=4.0, y=0.0, z=0.0, radius=0.8),
            VoxelObstacle(x=-3.5, y=2.5, z=0.0, radius=1.0),
        ]

    def add_obstacle(self, obstacle: VoxelObstacle) -> None:
        with self._lock:
            self._obstacles.append(obstacle)

    def _raycast_distance(self, ox: float, oy: float, angle: float) -> float:
        dx = math.cos(angle)
        dy = math.sin(angle)
        best = self._max_ray_range
        # Check circular arena boundary wall.
        b = ox * dx + oy * dy
        c = ox * ox + oy * oy - self._arena_radius * self._arena_radius
        disc = b * b - c
        if disc >= 0.0:
            t_wall = -b + math.sqrt(disc)
            if 0.0 <= t_wall < best:
                best = t_wall
        # Check spherical obstacles (2D projection onto ground plane).
        for obs in self._obstacles:
            fx = ox - obs.x
            fy = oy - obs.y
            ob = fx * dx + fy * dy
            oc = fx * fx + fy * fy - obs.radius * obs.radius
            odisc = ob * ob - oc
            if odisc >= 0.0:
                t_hit = -ob - math.sqrt(odisc)
                if 0.0 <= t_hit < best:
                    best = t_hit
        return max(0.0, best)

    def _snapshot_locked(self) -> SpatialSnapshot:
        rays = tuple(
            self._raycast_distance(
                self._pose.x,
                self._pose.y,
                self._pose.yaw_rad + (2.0 * math.pi * i / self._ray_count),
            )
            for i in range(self._ray_count)
        )
        return SpatialSnapshot(
            tick=self._tick,
            pose=self._pose,
            rays=rays,
            obstacles=tuple(self._obstacles),
            backend="python_sdf_ref",
            metadata={"arena_radius": self._arena_radius, "ray_count": self._ray_count},
        )

    def step(self, *, linear_vel: float, angular_vel: float, dt_s: float = 0.1) -> SpatialSnapshot:
        dt = max(0.01, min(1.0, float(dt_s)))
        with self._lock:
            yaw = self._pose.yaw_rad + angular_vel * dt
            nx = self._pose.x + math.cos(yaw) * linear_vel * dt
            ny = self._pose.y + math.sin(yaw) * linear_vel * dt
            # Clamp softly inside arena boundary.
            dist = math.hypot(nx, ny)
            limit = self._arena_radius - 0.5
            if dist > limit and dist > 0.0:
                nx = nx * (limit / dist)
                ny = ny * (limit / dist)
            self._pose = SpatialPose(x=nx, y=ny, z=self._pose.z, yaw_rad=yaw)
            self._tick += 1
            return self._snapshot_locked()

    def snapshot(self) -> SpatialSnapshot:
        with self._lock:
            return self._snapshot_locked()


class SafetyWatchdogEmbodiment(EmbodimentPort):
    """Deterministic actuator guard with velocity clamping, E-stop, and dead-man switch."""

    def __init__(
        self,
        *,
        max_linear_vel: float = 1.5,
        max_angular_vel: float = 2.0,
        deadman_timeout_s: float = 2.5,
    ) -> None:
        self._lock = threading.Lock()
        self._max_linear = max(0.05, float(max_linear_vel))
        self._max_angular = max(0.05, float(max_angular_vel))
        self._deadman_timeout_s = max(0.1, float(deadman_timeout_s))
        self._last_cmd_mono: float | None = None
        self._estop = False
        self._last_linear = 0.0
        self._last_angular = 0.0

    def engage_estop(self) -> None:
        with self._lock:
            self._estop = True
            self._last_linear = 0.0
            self._last_angular = 0.0

    def reset_estop(self) -> None:
        with self._lock:
            self._estop = False

    def apply_command(self, cmd: ActuatorCommand) -> WatchdogResult:
        with self._lock:
            if self._estop:
                return WatchdogResult(
                    accepted=False,
                    clamped_linear_vel=0.0,
                    clamped_angular_vel=0.0,
                    reason="estop_engaged",
                    estop_engaged=True,
                )
            clamped_lin = max(-self._max_linear, min(self._max_linear, float(cmd.linear_vel)))
            clamped_ang = max(-self._max_angular, min(self._max_angular, float(cmd.angular_vel)))
            clamped = (clamped_lin != cmd.linear_vel) or (clamped_ang != cmd.angular_vel)
            self._last_linear = clamped_lin
            self._last_angular = clamped_ang
            self._last_cmd_mono = time.monotonic()
            return WatchdogResult(
                accepted=True,
                clamped_linear_vel=clamped_lin,
                clamped_angular_vel=clamped_ang,
                reason="clamped_to_bounds" if clamped else "ok",
                estop_engaged=False,
            )

    def check_deadman(self) -> WatchdogResult:
        with self._lock:
            if self._estop:
                return WatchdogResult(False, 0.0, 0.0, "estop_engaged", estop_engaged=True)
            if self._last_cmd_mono is None:
                return WatchdogResult(True, 0.0, 0.0, "idle_no_command", estop_engaged=False)
            elapsed = time.monotonic() - self._last_cmd_mono
            if elapsed > self._deadman_timeout_s:
                self._last_linear = 0.0
                self._last_angular = 0.0
                return WatchdogResult(
                    accepted=False,
                    clamped_linear_vel=0.0,
                    clamped_angular_vel=0.0,
                    reason=f"deadman_timeout_{elapsed:.2f}s",
                    estop_engaged=False,
                )
            return WatchdogResult(
                accepted=True,
                clamped_linear_vel=self._last_linear,
                clamped_angular_vel=self._last_angular,
                reason="ok",
                estop_engaged=False,
            )

    def status(self) -> dict[str, Any]:
        with self._lock:
            age = (time.monotonic() - self._last_cmd_mono) if self._last_cmd_mono is not None else None
            return {
                "estop_engaged": self._estop,
                "max_linear_vel": self._max_linear,
                "max_angular_vel": self._max_angular,
                "deadman_timeout_s": self._deadman_timeout_s,
                "last_command_age_s": round(age, 3) if age is not None else None,
                "last_linear_vel": round(self._last_linear, 4),
                "last_angular_vel": round(self._last_angular, 4),
            }
