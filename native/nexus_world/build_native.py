"""Cross-platform zero-dependency builder for native/nexus_world (cl, gcc, or clang)."""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "nexus_world.c"


def output_library_path() -> Path:
    system = platform.system().lower()
    if system == "windows":
        return HERE / "nexus_world.dll"
    if system == "darwin":
        return HERE / "libnexus_world.dylib"
    return HERE / "libnexus_world.so"


def build() -> Path:
    out = output_library_path()
    system = platform.system().lower()

    if shutil.which("cl") and system == "windows":
        cmd = ["cl", "/nologo", "/O2", "/LD", str(SRC), f"/Fe:{out}"]
    elif shutil.which("gcc"):
        cmd = ["gcc", "-std=c99", "-O2", "-Wall", "-Wextra", "-shared"]
        if system != "windows":
            cmd.append("-fPIC")
        cmd.extend([str(SRC), "-o", str(out), "-lm"])
    elif shutil.which("clang"):
        cmd = ["clang", "-std=c99", "-O2", "-Wall", "-Wextra", "-shared"]
        if system != "windows":
            cmd.append("-fPIC")
        cmd.extend([str(SRC), "-o", str(out), "-lm"])
    else:
        raise RuntimeError("No C compiler found (tried cl, gcc, clang).")

    subprocess.run(cmd, cwd=str(HERE), check=True)
    return out


if __name__ == "__main__":
    try:
        built = build()
        print(f"Built {built}")
    except Exception as exc:
        print(f"Build failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
