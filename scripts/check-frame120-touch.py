#!/usr/bin/env python3
"""Host-side static checks for the 120 Hz touch pipeline changes."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


touch = read("package/TouchProbe.cpp")
hid = read("drivers/ShengHidInput/NativeHidInput.cpp")
boot = read("package/BootLog.c")
policy = read("drivers/LiuqinAdreno/GpuLevelPolicy.h")
platform = read("drivers/LiuqinAdreno/PongAdrenoPlatform.cpp")
probe = read("tools/Liuqin120HzProbe/Sources/Liuqin120HzProbe/main.swift")

assert touch.count("native_touch_published_ticks;") == 1
assert touch.count("native_touch_hid_latency[4];") == 1
assert touch.index("native_touch_published_ticks, touchTicks()") < touch.index("native_touch_seq = native_touch_seq + 1;")
assert hid.count("recordTouchHidLatency();") == 1
assert hid.index("if(result==kIOReturnSuccess)") < hid.index("recordTouchHidLatency();")
assert "[touch hid latency] reports=%u last_us=%u max_us=%u over_8333=%u" in boot
assert "return vsync_hz >= 120 ? 8u : 16u;" in policy
assert "unsigned poll_ms = lq_gpu_dcvs_poll_ms(hz);" in platform
assert "PE_parse_boot_argn(\"gpu-dcvs-poll-ms\"" in platform
assert "PE_parse_boot_argn(\"gpu-touch-mhz\"" in platform
assert "if (t < touch_end) least = touch_mhz;" in platform
assert "if (poll_ms < 4) poll_ms = 4;" in platform
assert "if (poll_ms > 50) poll_ms = 50;" in platform
assert "IOSleep(poll_ms);" in platform
assert "monotonic_ns" in probe
assert "mach_absolute_time()" in probe
print("PASS: frame120 touch source checks")
