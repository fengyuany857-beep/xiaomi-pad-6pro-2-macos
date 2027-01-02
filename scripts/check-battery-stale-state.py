#!/usr/bin/env python3
"""Build the battery-manager host model with both stale-state policies."""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "package"

cc = os.environ.get("CC")
compiler = shutil.which(cc) if cc else None
if compiler is None:
    for candidate in ("cc", "clang", "gcc"):
        compiler = shutil.which(candidate)
        if compiler:
            break
if compiler is None:
    raise SystemExit("BLOCKED: no C compiler in PATH")

sources = [PACKAGE / "ShengBattmgr.c", PACKAGE / "tests" / "liuqin_battery_host.c"]
with tempfile.TemporaryDirectory(prefix="liuqin-battery-state-") as directory:
    root = Path(directory)
    for enabled in (False, True):
        output = root / ("battery-gate.exe" if os.name == "nt" else "battery-gate")
        command = [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(PACKAGE)]
        if enabled:
            command.append("-DLIUQIN_CLEAR_STALE_ONLINE=1")
        command += [str(path) for path in sources] + ["-o", str(output)]
        subprocess.run(command, check=True, capture_output=True, text=True)
        subprocess.run([str(output)], check=True, capture_output=True, text=True)

print("battery stale-state host checks: PASS (default and gated policies)")
