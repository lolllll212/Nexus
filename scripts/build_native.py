#!/usr/bin/env python3
"""Build the NEXUS native fast-execution artifacts.

The Rust daemon has zero external crates and the C helper uses only the OS
runtime, so this script works offline with the local toolchain:

* Rust daemon  -> ``scripts/native/bin/nexus-fast-exec(.exe)``
* C helper     -> ``scripts/native/bin/nexus_exec_native.dll`` (Windows) or
                  ``libnexus_exec_native.so`` / ``.dylib`` (POSIX)

Both outputs are gitignored. Python discovers them automatically through
``nexus.infrastructure.adapters.sandbox.native_exec`` and ``fast_sandbox``;
set ``NEXUS_FAST_EXEC_BIN`` / ``NEXUS_FAST_EXEC_NATIVE_LIB`` to override.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NATIVE_DIR = ROOT / "scripts" / "native"
BIN_DIR = NATIVE_DIR / "bin"
RUST_DIR = NATIVE_DIR / "nexus_fast_exec"
RUST_MANIFEST = RUST_DIR / "Cargo.toml"
RUST_CORE_DIR = NATIVE_DIR / "nexus_native_core"
RUST_CORE_MANIFEST = RUST_CORE_DIR / "Cargo.toml"
C_SOURCE = NATIVE_DIR / "nexus_exec_native" / "nexus_exec_native.c"
IS_WINDOWS = os.name == "nt"
IS_MACOS = sys.platform == "darwin"


def _find_cargo() -> str | None:
    found = shutil.which("cargo")
    if found:
        return found
    candidate = Path.home() / ".cargo" / "bin" / ("cargo.exe" if IS_WINDOWS else "cargo")
    return str(candidate) if candidate.exists() else None


def _find_c_compiler() -> str | None:
    names = ["gcc", "clang", "cc"]
    if IS_WINDOWS:
        names = ["gcc", "clang", "cc"]
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    if IS_WINDOWS:
        for candidate in (
            Path(r"C:\msys64\ucrt64\bin\gcc.exe"),
            Path(r"C:\msys64\mingw64\bin\gcc.exe"),
            Path(r"C:\Program Files\LLVM\bin\clang.exe"),
        ):
            if candidate.exists():
                return str(candidate)
    return None


def build_rust(*, release: bool, best_effort: bool) -> Path | None:
    cargo = _find_cargo()
    if not cargo:
        message = "cargo not found on PATH; install Rust or skip with --c-only"
        if best_effort:
            print(f"[native] skip rust: {message}")
            return None
        raise SystemExit(f"[native] {message}")
    command = [cargo, "build", "--manifest-path", str(RUST_MANIFEST)]
    if release:
        command.append("--release")
    print("[native] " + " ".join(command))
    result = subprocess.run(command, cwd=str(ROOT))
    if result.returncode != 0:
        raise SystemExit(f"[native] cargo build failed with {result.returncode}")
    profile = "release" if release else "debug"
    exe_name = "nexus-fast-exec.exe" if IS_WINDOWS else "nexus-fast-exec"
    source = RUST_DIR / "target" / profile / exe_name
    if not source.exists():
        raise SystemExit(f"[native] built binary not found: {source}")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / exe_name
    shutil.copy2(source, target)
    print(f"[native] rust daemon -> {target}")
    return target


def _core_lib_name() -> str:
    if IS_WINDOWS:
        return "nexus_native_core.dll"
    if IS_MACOS:
        return "libnexus_native_core.dylib"
    return "libnexus_native_core.so"


def build_rust_core(*, release: bool, best_effort: bool) -> Path | None:
    cargo = _find_cargo()
    if not cargo:
        message = "cargo not found on PATH; skip rust core"
        if best_effort:
            print(f"[native] skip rust core: {message}")
            return None
        raise SystemExit(f"[native] {message}")
    if not RUST_CORE_MANIFEST.exists():
        return None
    command = [cargo, "build", "--offline", "--manifest-path", str(RUST_CORE_MANIFEST)]
    if release:
        command.append("--release")
    print("[native] " + " ".join(command))
    result = subprocess.run(command, cwd=str(ROOT))
    if result.returncode != 0:
        raise SystemExit(f"[native] cargo core build failed with {result.returncode}")
    profile = "release" if release else "debug"
    lib_name = _core_lib_name()
    source = RUST_CORE_DIR / "target" / profile / lib_name
    if not source.exists():
        raise SystemExit(f"[native] built core library not found: {source}")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    target = BIN_DIR / lib_name
    shutil.copy2(source, target)
    print(f"[native] rust core library -> {target}")
    return target


def _c_output_name() -> str:
    if IS_WINDOWS:
        return "nexus_exec_native.dll"
    if IS_MACOS:
        return "libnexus_exec_native.dylib"
    return "libnexus_exec_native.so"


def build_c(*, best_effort: bool) -> Path | None:
    compiler = _find_c_compiler()
    if not compiler:
        message = "no C compiler (gcc/clang/cc) found on PATH; skip with --rust-only"
        if best_effort:
            print(f"[native] skip c: {message}")
            return None
        raise SystemExit(f"[native] {message}")
    if not C_SOURCE.exists():
        raise SystemExit(f"[native] C source not found: {C_SOURCE}")
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    output = BIN_DIR / _c_output_name()
    if IS_WINDOWS:
        command = [compiler, "-O3", "-shared", "-static-libgcc", "-o", str(output), str(C_SOURCE)]
    elif IS_MACOS:
        command = [compiler, "-O3", "-dynamiclib", "-o", str(output), str(C_SOURCE)]
    else:
        command = [compiler, "-O3", "-fPIC", "-shared", "-o", str(output), str(C_SOURCE)]
    print("[native] " + " ".join(command))
    result = subprocess.run(command, cwd=str(ROOT))
    if result.returncode != 0:
        raise SystemExit(f"[native] C build failed with {result.returncode}")
    print(f"[native] c helper -> {output}")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust-only", action="store_true", help="build only the Rust daemon")
    parser.add_argument("--c-only", action="store_true", help="build only the C helper")
    parser.add_argument("--debug", action="store_true", help="build the Rust daemon in debug mode")
    parser.add_argument(
        "--best-effort",
        action="store_true",
        help="skip a component whose toolchain is missing instead of failing",
    )
    args = parser.parse_args()
    if args.rust_only and args.c_only:
        parser.error("--rust-only and --c-only are mutually exclusive")

    outputs: list[Path | None] = []
    if not args.c_only:
        outputs.append(build_rust(release=not args.debug, best_effort=args.best_effort))
        outputs.append(build_rust_core(release=not args.debug, best_effort=args.best_effort))
    if not args.rust_only:
        outputs.append(build_c(best_effort=args.best_effort))
    built = [path for path in outputs if path is not None]
    if not built:
        print("[native] nothing built", file=sys.stderr)
        return 1
    print(f"[native] built {len(built)} artifact(s) in {BIN_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
