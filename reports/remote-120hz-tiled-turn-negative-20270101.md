# 120 Hz live negative result for tiled turn

Date 2027-01-01 16:31 to 16:32 +08:00

Device Xiaomi Pad 6 Pro running macOS 27.3 with installed `VERSION=0.1.18`.

## Purpose

This run tested the private tiled-turn experiment while a real device-side scroll was in progress. The test used `LIUQIN_METAL_FLAGS=0x10`. It was not a fixed synthetic workload, so the result is a scoped live observation and does not establish a universal performance bound.

## Observation

The log contains six complete 120-frame groups, 720 frames total, with no invalid or missing frame records.

| Metric | Observed value |
| --- | ---: |
| `turn_copy_us` | 2506.7 us |
| `submit_to_start_us` | 15760.2 us |
| composition average | 15969.8 us |
| overall late frames | 700 / 720, 97.22% |
| `turn_late` | 0 |
| sampled pass task average | 16250.8 us |

The direct-surface bucket dominated the pass. The log recorded 30 SYSMEM and 18 GMEM modes. The tiled-turn bit did not reduce the composition or submission queue in this run. Copy time was about 2.5 ms, while the submit-to-start interval was about 15.8 ms.

The raw log is `reports/raw/remote-120hz-live-tiled-turn-20270101-1631.log` with SHA-256 `9FED27E184186F920ED6D3310BC44D2EF9EF3AAB8925285DBFEB761798DFD504`.

## Decision

The result is a negative result for bit 4 on this workload. Keep `LIUQIN_METAL_FLAGS=0x10` disabled by default and leave it behind an explicit experiment gate. Do not cherry-pick or enable the tiled-turn path as a general 120 Hz optimization until a fixed workload produces a repeatable win without increasing queue latency.

After capture, the device flag was restored to zero. The live safety state remained `kern.unixnu_ws_priority=0`, `kern.unixnu_ws_bypasses=0`, and `LIUQIN_METAL_FLAGS=0`.

## Next verification

The next useful experiment is a fixed three-phase capture with the same scroll path and identical window layout. Compare flags `0` and `0x8` first because bit 3 is still only inconclusive. Keep bit 4 out of the default candidate set. Capture WindowServer composition, submit-to-start, turn-copy, late-frame ratio, and DCVS level in the same run.
