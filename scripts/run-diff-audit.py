#!/usr/bin/env python3
"""Generate a reproducible cross-repository diff audit for the liuqin port.

The audit deliberately compares file identities and recorded source locks. It
does not copy files or mutate the target checkout. Reference repositories are
expected to be sibling directories under ``audit-sources`` unless overridden
with ``--references``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GIT = ROOT.parent / "portable-git" / "cmd" / "git.exe"
if not GIT.exists():
    GIT = Path("git")
DEFAULT_REFERENCES = {
    "dimerry-unixnu-liuqin": {
        "url": "https://github.com/Dimerry/UniXNU-liuqin.git",
        "branch": "main",
    },
    "liuqin-ipados27": {
        "url": "https://github.com/1696108518/UniXNU-liuqin-ipados27.git",
        "branch": "liuqin-12g-1tb",
    },
    "onepluspad-2pro-macos": {
        "url": "https://github.com/yzddmr6/onepluspad-2pro-macos.git",
        "branch": "main",
    },
    "unixnu-sheng": {
        "url": "https://github.com/UniXNU/UniXNU-sheng.git",
        "branch": "main",
    },
}


def run_git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        [str(GIT), "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def head(repo: Path) -> str:
    return run_git(repo, "rev-parse", "HEAD").strip()


def branch(repo: Path) -> str:
    return run_git(repo, "branch", "--show-current").strip() or "detached"


def tree_files(repo: Path) -> set[str]:
    text = run_git(repo, "ls-tree", "-r", "--name-only", "HEAD")
    return {line for line in text.splitlines() if line}


def content_hash(repo: Path, relative: str) -> str:
    data = (repo / relative).read_bytes()
    return hashlib.sha256(data).hexdigest()


def module(path: str) -> str:
    return path.split("/", 1)[0]


def commits(repo: Path, limit: int) -> list[dict[str, object]]:
    fmt = "%H%x1f%ad%x1f%s%x1e"
    raw = run_git(repo, "log", f"--max-count={limit}", "--date=iso-strict", f"--format={fmt}")
    result = []
    for item in raw.split("\x1e"):
        item = item.strip()
        if not item:
            continue
        sha, date, subject = item.split("\x1f", 2)
        try:
            names = run_git(repo, "show", "--format=", "--name-only", sha)
        except subprocess.CalledProcessError:
            # Partial clones can retain the commit while omitting an older
            # tree. The commit identity and subject remain useful provenance.
            names = ""
        result.append(
            {
                "sha": sha,
                "date": date,
                "subject": subject,
                "files": [line for line in names.splitlines() if line],
            }
        )
    return result


def source_digest(repo: Path) -> dict[str, str | None]:
    result: dict[str, str | None] = {}
    for name in ("board.toml", "feeds.toml", "unixnu.lock", "porting.toml"):
        path = repo / name
        result[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    return result


def module_counts(paths: set[str]) -> Counter[str]:
    return Counter(module(path) for path in paths)


def build_report(target: Path, references: dict[str, dict[str, str]], output: Path) -> dict[str, object]:
    target_files = tree_files(target)
    target_head = head(target)
    target_record = {
        "path": str(target),
        "branch": branch(target),
        "head": target_head,
        "files": len(target_files),
        "source_digest": source_digest(target),
        "recent_commits": commits(target, 12),
    }
    records: dict[str, object] = {}
    for name, metadata in references.items():
        repo = Path(metadata.get("path", ROOT.parent / "audit-sources" / name))
        if not (repo / ".git").exists():
            records[name] = {**metadata, "status": "missing"}
            continue
        ref_files = tree_files(repo)
        shared = target_files & ref_files
        same_content = {path for path in shared if content_hash(target, path) == content_hash(repo, path)}
        changed = shared - same_content
        target_only = target_files - ref_files
        ref_only = ref_files - target_files
        records[name] = {
            **metadata,
            "status": "ready",
            "path": str(repo),
            "branch": branch(repo),
            "head": head(repo),
            "files": len(ref_files),
            "source_digest": source_digest(repo),
            "recent_commits": commits(repo, 18),
            "path_overlap": len(shared),
            "same_content": len(same_content),
            "changed_shared": len(changed),
            "target_only": len(target_only),
            "reference_only": len(ref_only),
            "modules": {
                "target": dict(sorted(module_counts(target_files).items())),
                "reference": dict(sorted(module_counts(ref_files).items())),
                "changed_shared": dict(sorted(module_counts(changed).items())),
                "target_only": dict(sorted(module_counts(target_only).items())),
                "reference_only": dict(sorted(module_counts(ref_only).items())),
            },
            "changed_shared_sample": sorted(changed)[:80],
            "target_only_sample": sorted(target_only)[:40],
            "reference_only_sample": sorted(ref_only)[:40],
        }
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "target": target_record,
        "references": records,
        "audit_rules": [
            "No reference tree is merged wholesale.",
            "Source locks and board configuration are reviewed separately from implementation files.",
            "A path overlap with a content hash mismatch is a review candidate, not an automatic port.",
            "Only a committed, tested, and reversible patch may enter the target branch.",
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_markdown(report, output.with_suffix(".md"))
    return report


def write_markdown(report: dict[str, object], path: Path) -> None:
    target = report["target"]
    lines = [
        "# Cross-repository Diff Audit",
        "",
        f"Generated at {report['generated_at']}",
        "",
        "## Fixed target baseline",
        "",
        f"- Branch `{target['branch']}`",
        f"- Commit `{target['head']}`",
        f"- Tracked files `{target['files']}`",
        "- The audit is source-only and does not include build artifacts or hardware dumps.",
        "",
        "## Reference set",
        "",
        "| Reference | Branch | Commit | Files | Shared paths | Same bytes | Changed shared | Target only | Reference only |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, record in report["references"].items():
        if record.get("status") != "ready":
            lines.append(f"| `{name}` | missing | - | - | - | - | - | - | - |")
            continue
        lines.append(
            f"| `{name}` | `{record['branch']}` | `{record['head'][:12]}` | {record['files']} | "
            f"{record['path_overlap']} | {record['same_content']} | {record['changed_shared']} | "
            f"{record['target_only']} | {record['reference_only']} |"
        )
    lines += [
        "",
        "A shared path with changed bytes is a candidate for review. It carries no merge decision by itself.",
        "",
        "## Module-level gap summary",
        "",
    ]
    for name, record in report["references"].items():
        if record.get("status") != "ready":
            continue
        lines += [f"### `{name}`", "", "| Module | Changed shared | Target only | Reference only |", "| --- | ---: | ---: | ---: |"]
        modules = set(record["modules"]["changed_shared"]) | set(record["modules"]["target_only"]) | set(record["modules"]["reference_only"])
        for mod in sorted(modules):
            lines.append(
                f"| `{mod}` | {record['modules']['changed_shared'].get(mod, 0)} | "
                f"{record['modules']['target_only'].get(mod, 0)} | {record['modules']['reference_only'].get(mod, 0)} |"
            )
        lines.append("")
        lines.append("Changed-path sample")
        lines.append("")
        for item in record["changed_shared_sample"][:20]:
            lines.append(f"- `{item}`")
        lines.append("")
    lines += [
        "## Commit-level trace",
        "",
        "The JSON companion keeps the recent commit list and touched paths for every checkout. Use the upstream SHA as the provenance key in each proposed port record.",
        "",
        "## Review boundary",
        "",
        "- Direct file reuse requires matching hardware scope, ABI, and source lock.",
        "- Shared-layer changes require an adapter or a forward-port patch with a test.",
        "- Board, memory, panel, firmware and kernel-argument changes remain device-local.",
        "- A reference-only path is rejected until its dependency graph and runtime owner are identified.",
        "",
    ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "audits" / "diff-audit-2027-01-01.json")
    parser.add_argument("--references", type=Path, default=ROOT.parent / "audit-sources")
    args = parser.parse_args()
    references = {}
    for name, metadata in DEFAULT_REFERENCES.items():
        references[name] = metadata | {"path": str(args.references / name)}
    report = build_report(ROOT, references, args.output)
    ready = sum(item.get("status") == "ready" for item in report["references"].values())
    print(f"diff audit: target={report['target']['head']} references_ready={ready}/{len(references)} output={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
