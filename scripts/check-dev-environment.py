#!/usr/bin/env python3
"""Report the reproducible host and macOS probe build environment.

The Windows host can run the repository's static and host regression checks,
but it cannot provide a macOS SDK or a real macOS display/input stack.  Use
--strict-macos on a Mac or a macOS CI runner when Swift and Xcode are required.
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def command_path(name: str, candidates: list[Path]) -> Path | None:
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    located = shutil.which(name)
    return Path(located) if located else None


def version_line(path: Path | None) -> str:
    if path is None:
        return "missing"
    try:
        result = subprocess.run(
            [str(path), "--version"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"unreadable ({exc.__class__.__name__})"
    output = (result.stdout or result.stderr).splitlines()
    return output[0].strip() if output else f"exit={result.returncode}"


def report(strict_macos: bool) -> int:
    system = platform.system()
    print(f"platform={system} {platform.release()} {platform.machine()}")
    print(f"python={sys.version.split()[0]} ({sys.executable})")
    print(f"repo={ROOT}")

    git = command_path(
        "git",
        [
            ROOT / "portable-git" / "cmd" / "git.exe",
            ROOT.parent / "portable-git" / "cmd" / "git.exe",
        ],
    )
    clang = command_path(
        "clang",
        [
            ROOT / "llvm18" / "bin" / "clang.exe",
            ROOT.parent / "llvm18" / "bin" / "clang.exe",
            ROOT / "winlibs-gcc13-clang18" / "mingw64" / "bin" / "clang.exe",
            ROOT.parent / "winlibs-gcc13-clang18" / "mingw64" / "bin" / "clang.exe",
        ],
    )
    clangxx = command_path(
        "clang++",
        [
            ROOT / "llvm18" / "bin" / "clang++.exe",
            ROOT.parent / "llvm18" / "bin" / "clang++.exe",
            ROOT / "winlibs-gcc13-clang18" / "mingw64" / "bin" / "clang++.exe",
            ROOT.parent / "winlibs-gcc13-clang18" / "mingw64" / "bin" / "clang++.exe",
        ],
    )
    gcc = command_path(
        "gcc",
        [
            ROOT / "winlibs-gcc13-clang18" / "mingw64" / "bin" / "gcc.exe",
            ROOT.parent / "winlibs-gcc13-clang18" / "mingw64" / "bin" / "gcc.exe",
        ],
    )
    swift = command_path("swift", [])
    swiftc = command_path("swiftc", [])
    xcodebuild = command_path("xcodebuild", [])
    python_ok = sys.version_info >= (3, 11)

    for label, path in (
        ("git", git),
        ("clang", clang),
        ("clang++", clangxx),
        ("gcc", gcc),
        ("swift", swift),
        ("swiftc", swiftc),
        ("xcodebuild", xcodebuild),
    ):
        detail = version_line(path) if label not in {"xcodebuild"} else (str(path) if path else "missing")
        print(f"{label}={path or 'missing'} [{detail}]")

    package = ROOT / "tools" / "Liuqin120HzProbe" / "Package.swift"
    workflow = ROOT / ".github" / "workflows" / "liuqin-120hz-probe.yml"
    plist = ROOT / "tools" / "Liuqin120HzProbe" / "Resources" / "Info.plist"
    print(f"probe_package={'present' if package.is_file() else 'missing'}")
    print(f"probe_bundle_info={'present' if plist.is_file() else 'missing'}")
    print(f"macos_ci_workflow={'present' if workflow.is_file() else 'missing'}")

    failures: list[str] = []
    if not python_ok:
        failures.append("Python 3.11 or newer is required")
    if git is None:
        failures.append("Git is required")
    if clang is None or clangxx is None or gcc is None:
        failures.append("host C/C++ compiler set is incomplete")
    if not package.is_file() or not plist.is_file() or not workflow.is_file():
        failures.append("macOS probe source, bundle metadata, or CI workflow is missing")

    macos_ready = system == "Darwin" and swift is not None and swiftc is not None and xcodebuild is not None
    if strict_macos and not macos_ready:
        failures.append("--strict-macos requires Darwin with swift, swiftc, and xcodebuild")
    elif not macos_ready:
        print("macos_toolchain=deferred (use the macOS CI workflow or a Mac for Swift/Xcode)")
    else:
        print("macos_toolchain=ready")

    if failures:
        print("FAIL: " + "; ".join(failures))
        return 2
    print("PASS: reproducible development environment is ready for this host")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--strict-macos", action="store_true", help="require a local macOS Swift/Xcode toolchain")
    args = parser.parse_args()
    return report(args.strict_macos)


if __name__ == "__main__":
    raise SystemExit(main())
