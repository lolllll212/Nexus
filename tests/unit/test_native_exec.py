"""The optional C execution helper and its pure-Python fallback."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from nexus.infrastructure.adapters.sandbox.native_exec import (
    NativeExec,
    clear_native_exec_cache,
    load_native_exec,
)

FNV_OFFSET_BASIS = 14695981039346656037
FNV_PRIME = 1099511628211


def _reference_fnv1a64(data: bytes) -> int:
    value = FNV_OFFSET_BASIS
    for byte in data:
        value ^= byte
        value = (value * FNV_PRIME) & 0xFFFFFFFFFFFFFFFF
    return value


@pytest.fixture(autouse=True)
def _clear_cache():
    clear_native_exec_cache()
    yield
    clear_native_exec_cache()


def test_python_fallback_matches_fnv1a_reference() -> None:
    native = NativeExec(None)
    assert native.available is False
    assert native.path is None
    assert native.hash64(b"") == FNV_OFFSET_BASIS
    for payload in (b"a", b"hello", bytes(range(256)), b"\x00\x00\xff"):
        assert native.hash64(payload) == _reference_fnv1a64(payload)
    assert native.now_ns() > 0
    assert native.available_parallelism() >= 1
    assert native.set_unlimited(True) is False
    assert native.unlimited_enabled() is False
    assert native.version() == "python-fallback"


def test_loader_falls_back_when_override_is_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.dll"
    monkeypatch.setenv("NEXUS_FAST_EXEC_NATIVE_LIB", str(missing))
    native = load_native_exec()
    assert native.hash64(b"abc") == _reference_fnv1a64(b"abc")
    assert native.available_parallelism() >= 1


@pytest.mark.skipif(not load_native_exec().available, reason="native C helper not built")
def test_c_helper_matches_python_reference() -> None:
    native = load_native_exec()
    assert native.available is True
    assert native.path is not None and native.path.is_file()
    assert native.version() != "python-fallback"
    for payload in (b"", b"a", b"hello", bytes(range(256)), b"\x00\x00\xff"):
        assert native.hash64(payload) == _reference_fnv1a64(payload)
    first = native.now_ns()
    time.sleep(0.01)
    second = native.now_ns()
    assert second > first
    assert native.available_parallelism() >= 1


@pytest.mark.skipif(not load_native_exec().available, reason="native C helper not built")
def test_c_helper_unlimited_flag_round_trips() -> None:
    native = load_native_exec()
    native.set_unlimited(False)
    try:
        assert native.unlimited_enabled() is False
        assert native.set_unlimited(True) is False
        assert native.unlimited_enabled() is True
        assert native.set_unlimited(False) is True
        assert native.unlimited_enabled() is False
    finally:
        native.set_unlimited(False)
