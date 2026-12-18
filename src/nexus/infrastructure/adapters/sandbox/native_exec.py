"""Loader for the optional C execution helper built by ``scripts/build_native.py``.

Every method degrades to a pure-Python implementation when the shared library
is absent, so the module can be imported on any platform/toolchain. The library
is discovered from ``NEXUS_FAST_EXEC_NATIVE_LIB`` or ``scripts/native/bin``.
"""

from __future__ import annotations

import ctypes
import os
import time
from functools import lru_cache
from pathlib import Path

_LIB_ENV = "NEXUS_FAST_EXEC_NATIVE_LIB"
_LIB_NAMES = (
    "nexus_exec_native.dll",
    "libnexus_exec_native.so",
    "libnexus_exec_native.dylib",
)


def _repo_root() -> Path:
    # src/nexus/infrastructure/adapters/sandbox/native_exec.py -> repo root
    return Path(__file__).resolve().parents[5]


def candidate_library_paths() -> list[Path]:
    """Search order: explicit override, then the conventional build directory."""
    paths: list[Path] = []
    override = os.getenv(_LIB_ENV, "").strip()
    if override:
        paths.append(Path(override).expanduser())
    bin_dir = _repo_root() / "scripts" / "native" / "bin"
    paths.extend(bin_dir / name for name in _LIB_NAMES)
    return paths


class NativeExec:
    """Thin wrapper over the C helper with deterministic Python fallbacks."""

    def __init__(self, library: ctypes.CDLL | None = None, path: Path | None = None) -> None:
        self._lib = library
        self.path = path
        self._bind()

    def _bind(self) -> None:
        if self._lib is None:
            return
        lib = self._lib
        lib.nexus_now_ns.restype = ctypes.c_uint64
        lib.nexus_now_ns.argtypes = []
        lib.nexus_hash64.restype = ctypes.c_uint64
        lib.nexus_hash64.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.nexus_available_parallelism.restype = ctypes.c_int
        lib.nexus_available_parallelism.argtypes = []
        lib.nexus_set_unlimited.restype = ctypes.c_int
        lib.nexus_set_unlimited.argtypes = [ctypes.c_int]
        lib.nexus_unlimited_enabled.restype = ctypes.c_int
        lib.nexus_unlimited_enabled.argtypes = []
        try:
            lib.nexus_native_version.restype = ctypes.c_char_p
            lib.nexus_native_version.argtypes = []
        except AttributeError:
            pass

    @property
    def available(self) -> bool:
        return self._lib is not None

    def now_ns(self) -> int:
        if self._lib is not None:
            value = int(self._lib.nexus_now_ns())
            if value:
                return value
        return time.perf_counter_ns()

    def hash64(self, data: bytes) -> int:
        if self._lib is not None:
            return int(self._lib.nexus_hash64(data, len(data)))
        # FNV-1a, 64-bit - the same algorithm as the C helper.
        value = 14695981039346656037
        for byte in data:
            value ^= byte
            value = (value * 1099511628211) & 0xFFFFFFFFFFFFFFFF
        return value

    def available_parallelism(self) -> int:
        if self._lib is not None:
            value = int(self._lib.nexus_available_parallelism())
            if value > 0:
                return value
        return max(1, os.cpu_count() or 1)

    def set_unlimited(self, enabled: bool) -> bool:
        if self._lib is None:
            return False
        previous = int(self._lib.nexus_set_unlimited(1 if enabled else 0))
        return bool(previous)

    def unlimited_enabled(self) -> bool:
        if self._lib is None:
            return False
        return bool(self._lib.nexus_unlimited_enabled())

    def version(self) -> str:
        if self._lib is not None:
            try:
                raw = self._lib.nexus_native_version()
                if raw:
                    return raw.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001 - optional symbol
                pass
        return "python-fallback"


@lru_cache(maxsize=8)
def _load_from_path(path_text: str) -> NativeExec:
    if not path_text:
        return NativeExec(None, None)
    path = Path(path_text)
    try:
        library = ctypes.CDLL(str(path))
        return NativeExec(library, path)
    except (OSError, AttributeError):
        return NativeExec(None, None)


def load_native_exec() -> NativeExec:
    """Return the loaded C helper, or a Python fallback when unavailable."""
    for path in candidate_library_paths():
        try:
            if path.is_file():
                return _load_from_path(str(path))
        except OSError:
            continue
    return _load_from_path("")


def clear_native_exec_cache() -> None:
    """Drop cached load attempts (used by tests that change the override path)."""
    _load_from_path.cache_clear()
