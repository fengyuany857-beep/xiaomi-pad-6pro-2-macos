#!/usr/bin/env python3
"""Analyze a read-only liuqin 120 Hz evidence bundle.

The report keeps panel timing, GPU handoff and touch HID metrics separate. A
counter or a software `vsync=120` argument never becomes a claim of optical
120 Hz. Input can be a probe directory, a text log, or a samples.csv file.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path
from statistics import median


COUNTER_PATTERNS = {
    "gpu_handoff": re.compile(
        r"\[gpu handoff\]\s+le4_17=(\d+)\s+to8_33=(\d+)\s+to16_67=(\d+)\s+over16_67=(\d+)\s+failed=(\d+)\s+unpaired=(\d+)"
    ),
    "touch_hid": re.compile(r"\[touch hid\]\s+sent=(\d+)\s+stationary=(\d+)\s+failed=(\d+)"),
    "touch_hid_latency": re.compile(
        r"\[touch hid latency\]\s+reports=(\d+)\s+last_us=(\d+)\s+max_us=(\d+)\s+over_8333=(\d+)"
    ),
    "dpu_frame": re.compile(r"\[dpu frame\]\s+period=(\d+)us"),
    "touch_cost": re.compile(
        r"\[touch cost\].*?reads=(\d+)\s+frames=(\d+).*?ms peek=(\d+)\s+read=(\d+)\s+process=(\d+)"
    ),
    "gpu_dcvs": re.compile(
        r"\[gpu dcvs\]\s+level=(\d+)\s+changes=(\d+)\s+failed=(\d+)\s+busy=(\d+)%\s+touch=(\d+)\s+wake=(\d+)"
    ),
}
FRAME_KEYS = re.compile(r"(?:fr/s|sent/s|retires/s|compose|submit_to_start_us|turn_copy_us|avg_us)")
NUMBER = re.compile(r"(?P<key>[A-Za-z][A-Za-z0-9_/-]*)\s*[=:]\s*(?P<value>-?\d+(?:\.\d+)?)")


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    index = (len(values) - 1) * q
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return values[lower]
    return values[lower] + (values[upper] - values[lower]) * (index - lower)


def counter_delta(rows: list[tuple[int, ...]]) -> tuple[int, ...] | None:
    if len(rows) < 2:
        return None
    first, last = rows[0], rows[-1]
    if len(first) != len(last) or any(b < a for a, b in zip(first, last)):
        return None
    return tuple(b - a for a, b in zip(first, last))


def parse_samples(path: Path) -> dict[str, object]:
    intervals: list[float] = []
    rows = 0
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        reader = csv.DictReader(handle)
        previous: int | None = None
        for row in reader:
            rows += 1
            raw = row.get("monotonic_ns") or row.get("elapsed_ms")
            if raw in (None, "", "<unavailable>"):
                continue
            try:
                current = int(float(raw))
            except ValueError:
                continue
            scale = 1_000_000_000 if row.get("monotonic_ns") else 1_000
            if previous is not None and current >= previous:
                intervals.append((current - previous) / scale * 1000)
            previous = current
    return {
        "rows": rows,
        "interval_ms": {
            "p50": percentile(intervals, 0.50),
            "p95": percentile(intervals, 0.95),
            "p99": percentile(intervals, 0.99),
            "count": len(intervals),
        },
    }


def parse_text(text: str) -> dict[str, object]:
    series: dict[str, list[tuple[int, ...]]] = {key: [] for key in COUNTER_PATTERNS}
    frame_fields: dict[str, list[float]] = {}
    for line in text.splitlines():
        for key, pattern in COUNTER_PATTERNS.items():
            match = pattern.search(line)
            if match:
                series[key].append(tuple(int(item) for item in match.groups()))
        if FRAME_KEYS.search(line):
            for match in NUMBER.finditer(line):
                key = match.group("key")
                if key in {"fr/s", "sent/s", "retires/s", "compose", "submit_to_start_us", "turn_copy_us", "avg_us"}:
                    frame_fields.setdefault(key, []).append(float(match.group("value")))
    handoff = counter_delta(series["gpu_handoff"])
    hid = counter_delta(series["touch_hid"])
    latency = counter_delta(series["touch_hid_latency"])
    dpu_periods = [row[0] for row in series["dpu_frame"]]
    touch_cost = counter_delta(series["touch_cost"])
    dcvs = counter_delta(series["gpu_dcvs"])
    handoff_total = sum(handoff[:4]) if handoff else 0
    over_8333 = sum(handoff[2:4]) if handoff else 0
    return {
        "handoff": {
            "delta": handoff,
            "samples": len(series["gpu_handoff"]),
            "over_8333_ratio": over_8333 / handoff_total if handoff_total else None,
            "evidence": "GPU handoff proxy",
        },
        "touch_hid": {
            "delta": hid,
            "latency_delta": latency,
            "max_us": series["touch_hid_latency"][-1][2] if series["touch_hid_latency"] else None,
            "over_8333": series["touch_hid_latency"][-1][3] if series["touch_hid_latency"] else None,
            "evidence": "kernel publication-to-HID proxy",
        },
        "dpu": {
            "period_us": dpu_periods[-1] if dpu_periods else None,
            "rate_hz": 1_000_000 / dpu_periods[-1] if dpu_periods and dpu_periods[-1] else None,
            "samples": len(dpu_periods),
            "evidence": "DPU counter probe, not optical proof",
        },
        "touch_cost": {"delta": touch_cost},
        "gpu_dcvs": {"delta": dcvs},
        "frame_fields": frame_fields,
        "claims": {
            "continuous_120hz": "undetermined",
            "touch_effective_120hz": "undetermined",
            "touch_to_photon": "undetermined",
            "reason": "No paired optical timestamp and touch-to-photon trace was supplied",
        },
    }


def collect(input_path: Path) -> tuple[str, dict[str, object]]:
    text_parts: list[str] = []
    samples: dict[str, object] | None = None
    paths = [input_path] if input_path.is_file() else sorted(input_path.rglob("*"))
    for path in paths:
        if not path.is_file() or path.suffix.lower() not in {".txt", ".log", ".csv"}:
            continue
        if path.name == "samples.csv":
            samples = parse_samples(path)
        else:
            text_parts.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(text_parts), {"samples": samples}


def analyze(input_path: Path) -> dict[str, object]:
    text, sample_info = collect(input_path)
    result = parse_text(text)
    result["input"] = str(input_path)
    result["sample_file"] = sample_info["samples"]
    return result


def self_test() -> None:
    text = """
[gpu handoff] le4_17=100 to8_33=50 to16_67=10 over16_67=2 failed=1 unpaired=0
[gpu handoff] le4_17=160 to8_33=90 to16_67=15 over16_67=3 failed=1 unpaired=0
[touch hid] sent=100 stationary=10 failed=1
[touch hid] sent=130 stationary=12 failed=2
[touch hid latency] reports=100 last_us=400 max_us=9000 over_8333=2
[touch hid latency] reports=130 last_us=500 max_us=9500 over_8333=3
[dpu frame] period=8333us hsync=1/2
[gpu dcvs] level=9 changes=4 failed=0 busy=70% touch=2 wake=1
[gpu dcvs] level=10 changes=6 failed=1 busy=75% touch=3 wake=1
"""
    result = parse_text(text)
    assert result["handoff"]["delta"] == (60, 40, 5, 1, 0, 0)
    assert result["handoff"]["over_8333_ratio"] == 6 / 106
    assert result["touch_hid"]["delta"] == (30, 2, 1)
    assert result["dpu"]["rate_hz"] > 119
    print("PASS: 120 Hz evidence parser self-test")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", nargs="?", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    if not args.input:
        parser.error("provide an evidence file or directory")
    result = analyze(args.input)
    output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")


if __name__ == "__main__":
    main()
