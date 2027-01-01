#!/usr/bin/env python3
"""Compare DCVS time-window semantics without changing the kernel policy.

The current C policy stores a fixed number of samples. At a 120 Hz poll this
means a shorter physical history than the comments describe. This oracle
replays the same level rule with explicit window sizes so a later gated change
can be compared against the current behavior before touching hardware code.
"""

from __future__ import annotations

from dataclasses import dataclass, field


MHZ = (0, 220, 285, 324, 364, 439, 515, 580, 645, 710, 765, 815, 862, 900)
TOP = len(MHZ) - 1
FLOOR = 5


def poll_ms(vsync_hz: int) -> int:
    return 8 if vsync_hz >= 120 else 16


@dataclass
class Load:
    span: int
    keep: int
    busy: list[int] = field(default_factory=list)
    elapsed: list[int] = field(default_factory=list)
    work: list[int] = field(default_factory=list)
    need: list[int] = field(default_factory=list)
    at: int = 0
    need_at: int = 0
    down: int = 0
    run_ns: int = 0

    def __post_init__(self) -> None:
        self.busy = [0] * self.span
        self.elapsed = [0] * self.span
        self.work = [0] * self.span
        self.need = [0] * self.keep


def level_for(want: int) -> int:
    level = 1
    while level < TOP and MHZ[level] < want:
        level += 1
    return level


def next_level(state: Load, current: int, busy_ns: int, elapsed_ns: int) -> int:
    state.busy[state.at] = busy_ns
    state.elapsed[state.at] = elapsed_ns
    state.work[state.at] = busy_ns * MHZ[current]
    state.at = (state.at + 1) % state.span
    busy = sum(state.busy)
    total = sum(state.elapsed)
    work = sum(state.work)
    if not total:
        return current
    need = work * 3 // 2 // total
    state.need[state.need_at] = need
    state.need_at = (state.need_at + 1) % state.keep
    peak = max(state.need)
    state.run_ns = state.run_ns + elapsed_ns if busy_ns * 100 >= elapsed_ns * 95 else 0

    wanted = current
    if busy * 100 > total * 85 or state.run_ns >= 50_000_000:
        wanted = TOP
    elif need > MHZ[current]:
        wanted = level_for(need)
    elif current > FLOOR and peak <= MHZ[current - 1]:
        state.down += 1
        if state.down >= 4:
            wanted = current - 1
        else:
            return current
    state.down = 0
    return max(FLOOR, min(TOP, wanted))


def replay(vsync_hz: int, span: int, keep: int, seconds: int = 8) -> dict[str, float | int]:
    step_us = poll_ms(vsync_hz) * 1000
    state = Load(span, keep)
    level = TOP
    changes = 0
    highest = level
    busy_total = 0
    elapsed_total = 0
    mhz_total = 0
    now = 0
    next_job = 0
    remaining = 0.0
    period_us = round(1_000_000 / vsync_hz) if vsync_hz else 16_667
    job_us = 8_100 if vsync_hz >= 120 else 10_000
    end = seconds * 1_000_000
    while now < end:
        used = 0
        for _ in range(0, step_us, 10):
            if now >= next_job:
                remaining += job_us * 900.0
                next_job += period_us
            if remaining > 0:
                remaining -= 10 * MHZ[level]
                used += 10
            now += 10
        elapsed_ns = step_us * 1000
        busy_ns = used * 1000
        wanted = next_level(state, level, busy_ns, elapsed_ns)
        if wanted < FLOOR or wanted > TOP or wanted + 1 < level:
            raise AssertionError("DCVS level invariant violated")
        busy_total += busy_ns
        elapsed_total += elapsed_ns
        mhz_total += MHZ[level] * elapsed_ns
        highest = max(highest, wanted)
        changes += wanted != level
        level = wanted
    return {
        "level": level,
        "highest": highest,
        "changes": changes,
        "busy_pct": round(100 * busy_total / elapsed_total, 2),
        "mean_mhz": round(mhz_total / elapsed_total, 2),
    }


def main() -> None:
    print("vsync mode poll_ms span_ms keep_ms level highest changes busy_pct mean_mhz")
    for hz in (60, 90, 120):
        poll = poll_ms(hz)
        candidate = (6, 32) if poll == 8 else (3, 16)
        modes = (("current", 3, 16), ("candidate", *candidate))
        for name, span, keep in modes:
            result = replay(hz, span, keep)
            span_ms = span * poll
            keep_ms = keep * poll
            print(hz, name, poll, span_ms, keep_ms, result["level"], result["highest"],
                  result["changes"], result["busy_pct"], result["mean_mhz"])
            if hz == 120 and name == "candidate":
                assert span_ms == 48 and keep_ms == 256
            if hz == 120 and name == "current":
                assert span_ms == 24 and keep_ms == 128
    print("PASS: DCVS window oracle and invariants")


if __name__ == "__main__":
    main()
