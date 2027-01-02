#!/usr/bin/env python3
"""Host proof for the GPU ring-depth parser and its safe fallback."""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HEADER = ROOT / "drivers" / "LiuqinGpu" / "core" / "GpuRingDepth.h"
SCHEDULER = ROOT / "drivers" / "LiuqinGpu" / "core" / "GpuScheduler.cpp"

header = HEADER.read_text(encoding="utf-8")
scheduler = SCHEDULER.read_text(encoding="utf-8")
if "gpuRingDepthFromBootArg" not in scheduler:
    raise SystemExit("GPU scheduler does not use the pure ring-depth policy")
if "ringDepth_=gpuRingDepthFromBootArg(present,requested);" not in scheduler:
    raise SystemExit("GPU scheduler does not apply the policy after parsing")

cxx = os.environ.get("CXX")
compiler = shutil.which(cxx) if cxx else None
if compiler is None:
    for candidate in ("c++", "clang++", "g++"):
        compiler = shutil.which(candidate)
        if compiler:
            break
if compiler is None:
    raise SystemExit("BLOCKED: no C++ compiler in PATH")

source = r"""
#include <cstdint>
#include "GpuRingDepth.h"
int main() {
    if (gpuRingDepthFromBootArg(false, 3) != 2) return 1;
    if (gpuRingDepthFromBootArg(true, 0) != 2) return 2;
    if (gpuRingDepthFromBootArg(true, 1) != 1) return 3;
    if (gpuRingDepthFromBootArg(true, 2) != 2) return 4;
    if (gpuRingDepthFromBootArg(true, 3) != 3) return 5;
    if (gpuRingDepthFromBootArg(true, 4) != 4) return 6;
    if (gpuRingDepthFromBootArg(true, 5) != 2) return 7;
    if (gpuRingDepthFromBootArg(true, UINT32_MAX) != 2) return 8;
    return 0;
}
"""

with tempfile.TemporaryDirectory(prefix="liuqin-ring-depth-") as directory:
    root = Path(directory)
    cpp = root / "test.cpp"
    exe = root / ("test.exe" if os.name == "nt" else "test")
    cpp.write_text(source, encoding="utf-8")
    command = [compiler, "-std=c++17", "-I", str(HEADER.parent), str(cpp), "-o", str(exe)]
    subprocess.run(command, check=True, capture_output=True, text=True)
    subprocess.run([str(exe)], check=True, capture_output=True, text=True)

print("GPU ring-depth host checks: PASS")
