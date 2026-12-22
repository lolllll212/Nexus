"""ctypes adapter binding the optional C99 native/nexus_world shared library behind SpatialArenaPort."""

from __future__ import annotations

import ctypes
import logging
import platform
import threading
from pathlib import Path

from nexus.domain.ports.embodiment import (
    SpatialArenaPort,
    SpatialPose,
    SpatialSnapshot,
    VoxelObstacle,
)
from nexus.infrastructure.adapters.spatial.arena_adapter import DeterministicSpatialArena

logger = logging.getLogger("nexus.native_arena")


def default_native_library_path() -> Path:
    root = Path(__file__).resolve().parents[5] / "native" / "nexus_world"
    system = platform.system().lower()
    if system == "windows":
        return root / "nexus_world.dll"
    if system == "darwin":
        return root / "libnexus_world.dylib"
    return root / "libnexus_world.so"


class NativeSpatialArena(SpatialArenaPort):
    """Loads ``nexus_world`` C99 DLL/SO via ctypes; falls back cleanly to pure Python when absent."""

    def __init__(
        self,
        *,
        lib_path: str | Path | None = None,
        max_ray_range: float = 12.0,
        ray_count: int = 8,
        arena_radius: float = 10.0,
    ) -> None:
        self._lock = threading.Lock()
        self._ray_count = max(4, min(64, int(ray_count)))
        self._arena_radius = max(2.0, float(arena_radius))
        self._max_ray_range = max(1.0, float(max_ray_range))
        self._lib: ctypes.CDLL | None = None
        self._world: int | None = None
        self._version: str = ""
        self._fallback: DeterministicSpatialArena | None = None

        candidate = Path(lib_path) if lib_path is not None else default_native_library_path()
        if candidate.is_file():
            try:
                lib = ctypes.CDLL(str(candidate))
                lib.nw_world_version.restype = ctypes.c_char_p
                lib.nw_world_create.argtypes = [ctypes.c_double, ctypes.c_int, ctypes.c_double]
                lib.nw_world_create.restype = ctypes.c_void_p
                lib.nw_world_destroy.argtypes = [ctypes.c_void_p]
                lib.nw_world_add_obstacle.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_double,
                    ctypes.c_double,
                    ctypes.c_double,
                    ctypes.c_double,
                ]
                lib.nw_world_add_obstacle.restype = ctypes.c_int
                lib.nw_world_step.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_double,
                    ctypes.c_double,
                    ctypes.c_double,
                ]
                lib.nw_world_step.restype = ctypes.c_int
                lib.nw_world_get_state.argtypes = [
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.POINTER(ctypes.c_double),
                    ctypes.POINTER(ctypes.c_double),
                    ctypes.c_int,
                ]
                lib.nw_world_get_state.restype = ctypes.c_int
                lib.nw_world_obstacle_count.argtypes = [ctypes.c_void_p]
                lib.nw_world_obstacle_count.restype = ctypes.c_int
                lib.nw_world_get_obstacle.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_int,
                    ctypes.POINTER(ctypes.c_double),
                ]
                lib.nw_world_get_obstacle.restype = ctypes.c_int

                handle = lib.nw_world_create(self._arena_radius, self._ray_count, self._max_ray_range)
                if not handle:
                    raise RuntimeError("nw_world_create returned NULL")
                self._lib = lib
                self._world = handle
                raw_ver = lib.nw_world_version()
                self._version = raw_ver.decode("utf-8") if raw_ver else "c99"
            except Exception as exc:
                logger.warning("Native nexus_world unavailable (%s); using Python fallback", exc)
                self._lib = None
                self._world = None

        if self._lib is None:
            self._fallback = DeterministicSpatialArena(
                max_ray_range=self._max_ray_range,
                ray_count=self._ray_count,
                arena_radius=self._arena_radius,
            )

    @property
    def is_native(self) -> bool:
        return self._lib is not None and self._world is not None

    def close(self) -> None:
        with self._lock:
            if self._lib is not None and self._world is not None:
                self._lib.nw_world_destroy(ctypes.c_void_p(self._world))
                self._world = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def add_obstacle(self, obstacle: VoxelObstacle) -> None:
        with self._lock:
            if self._fallback is not None:
                self._fallback.add_obstacle(obstacle)
                return
            assert self._lib is not None and self._world is not None
            self._lib.nw_world_add_obstacle(
                ctypes.c_void_p(self._world),
                obstacle.x,
                obstacle.y,
                obstacle.z,
                obstacle.radius,
            )

    def _snapshot_locked(self) -> SpatialSnapshot:
        assert self._lib is not None and self._world is not None
        tick = ctypes.c_int(0)
        pose4 = (ctypes.c_double * 4)()
        rays = (ctypes.c_double * self._ray_count)()
        self._lib.nw_world_get_state(
            ctypes.c_void_p(self._world),
            ctypes.byref(tick),
            pose4,
            rays,
            self._ray_count,
        )
        obs_count = int(self._lib.nw_world_obstacle_count(ctypes.c_void_p(self._world)))
        obstacles: list[VoxelObstacle] = []
        obs4 = (ctypes.c_double * 4)()
        for idx in range(obs_count):
            if self._lib.nw_world_get_obstacle(ctypes.c_void_p(self._world), idx, obs4) == 0:
                obstacles.append(VoxelObstacle(x=obs4[0], y=obs4[1], z=obs4[2], radius=obs4[3]))
        return SpatialSnapshot(
            tick=int(tick.value),
            pose=SpatialPose(x=pose4[0], y=pose4[1], z=pose4[2], yaw_rad=pose4[3]),
            rays=tuple(float(rays[i]) for i in range(self._ray_count)),
            obstacles=tuple(obstacles),
            backend=f"native_c99_{self._version}",
            metadata={"arena_radius": self._arena_radius, "ray_count": self._ray_count},
        )

    def step(self, *, linear_vel: float, angular_vel: float, dt_s: float = 0.1) -> SpatialSnapshot:
        with self._lock:
            if self._fallback is not None:
                return self._fallback.step(linear_vel=linear_vel, angular_vel=angular_vel, dt_s=dt_s)
            assert self._lib is not None and self._world is not None
            self._lib.nw_world_step(ctypes.c_void_p(self._world), linear_vel, angular_vel, dt_s)
            return self._snapshot_locked()

    def snapshot(self) -> SpatialSnapshot:
        with self._lock:
            if self._fallback is not None:
                return self._fallback.snapshot()
            return self._snapshot_locked()
