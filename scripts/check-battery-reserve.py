#!/usr/bin/env python3
"""Host checks of package/BatteryReserve.h: when macOS is told that the tablet runs on its battery, and when it has to sleep."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'package' / 'ShengBattery.cpp'
source_text = SOURCE.read_text()
if 'if (publishRawExternal) flag("AppleRawExternalConnected", s.external);' not in source_text:
    raise SystemExit('battery source is missing AppleRawExternalConnected publication')
if 'bool publishRawExternal = true;' not in source_text or 'PE_parse_boot_argn("battery-raw-external", &rawExternal' not in source_text:
    raise SystemExit('battery source is missing the raw external fallback gate')
print('battery source: AppleRawExternalConnected publication: PASS')
MAIN = r"""
#include <stdio.h>
#include "BatteryReserve.h"
static int failed, checks;
#define CHECK(x) do { ++checks; if (!(x)) { ++failed; printf("FAIL: line %d: %s\n", __LINE__, #x); } } while (0)
static struct battery_state at(bool online, int percent, int ma, int mv) {
    return (struct battery_state){online, online, false, percent, mv, ma, 90, 45};
}
int main(void) {
    struct battery_soc soc = {0};
    CHECK(!battery_soc_update(&soc, true, false, 0));                    /* no first registration */
    CHECK(battery_soc_update(&soc, true, true, 18) && soc.percent == 18);
    CHECK(battery_soc_update(&soc, true, true, 19) && soc.percent == 19); /* charging on AC */
    CHECK(battery_soc_update(&soc, true, false, 0) && soc.percent == 19); /* invalid poll */
    CHECK(battery_soc_update(&soc, true, true, 20) && soc.percent == 20); /* fresh after wake */
    CHECK(battery_soc_update(&soc, true, true, 0) && soc.percent == 0);   /* a real zero */
    struct battery_reserve r = {0};
    /* A charger that carries the load. */
    struct battery_state b = at(true, 50, 2000, 4000);
    struct battery_view v = battery_reserve_next(&r, &b, 1000);
    CHECK(v.external && v.charging && !v.warn && !v.critical && v.remaining_min == 45);
    /* 2026-12-26 at the Mac's port: "charging", 1 A out of the battery. Connected, but not charging, and no time for what is not known. */
    b = at(true, 81, -992, 4168);
    v = battery_reserve_next(&r, &b, 2000);
    CHECK(v.external && !v.charging && v.remaining_min == BATTERY_UNKNOWN_MIN);
    v = battery_reserve_next(&r, &b, 200000);
    CHECK(v.external && !v.warn && !v.critical);
    /* The same down to the first warning: on the battery, whatever is plugged in, and it stays so while the source is weak. */
    b = at(true, 10, -992, 3600);
    v = battery_reserve_next(&r, &b, 260000);
    CHECK(!v.external && v.warn && !v.critical && v.remaining_min == 90);
    b.milliamperes = 0;
    v = battery_reserve_next(&r, &b, 320000);
    CHECK(!v.external);
    b = at(true, 10, 1500, 3700);   /* a real charger ends it */
    v = battery_reserve_next(&r, &b, 330000);
    CHECK(v.external && v.charging && !v.warn);
    /* A charger's negotiation at a low battery is not a drain. */
    r = (struct battery_reserve){0};
    b = at(true, 5, -800, 3500);
    v = battery_reserve_next(&r, &b, 1000); CHECK(v.external && !v.warn);
    v = battery_reserve_next(&r, &b, 1000 + BATTERY_SETTLE_MS - 1); CHECK(v.external);
    v = battery_reserve_next(&r, &b, 1000 + BATTERY_SETTLE_MS); CHECK(!v.external && v.warn);
    /* The critical level: at once without a source, after the drain has settled with a weak one, never at a full cell's voltage. */
    r = (struct battery_reserve){0};
    b = at(false, 2, -1500, 3400); v = battery_reserve_next(&r, &b, 1); CHECK(v.critical && v.warn && !v.external);
    b.percent = 3; v = battery_reserve_next(&r, &b, 2); CHECK(!v.critical && v.warn);
    b = at(true, 1, -800, 3400); v = battery_reserve_next(&r, &b, 1000); CHECK(!v.critical);
    v = battery_reserve_next(&r, &b, 1000 + BATTERY_SETTLE_MS); CHECK(v.critical && !v.external);
    b = at(true, 1, 2000, 3400); v = battery_reserve_next(&r, &b, 50000); CHECK(!v.critical && v.charging);
    b = at(false, 0, -1500, 4168); v = battery_reserve_next(&r, &b, 60000); CHECK(!v.critical);   /* a misread percentage */
    b = at(false, 0, -1500, 0); v = battery_reserve_next(&r, &b, 60001); CHECK(!v.critical);      /* no voltage read */
    /* Full. */
    b = at(true, 100, 0, 4400); b.full = true; v = battery_reserve_next(&r, &b, 70000); CHECK(v.external && !v.charging);
    b = at(false, 60, -500, 3900); b.to_empty_min = -1; v = battery_reserve_next(&r, &b, 80000);
    CHECK(!v.external && !v.warn && v.remaining_min == BATTERY_UNKNOWN_MIN);
    if (!failed) printf("battery reserve: PASS (%d checks)\n", checks);
    return failed != 0;
}
"""

with tempfile.TemporaryDirectory() as folder:
    source, binary = Path(folder, 'main.c'), Path(folder, 't')
    source.write_text(MAIN)
    subprocess.run([os.environ.get('CC') or 'cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-I',
                    str(ROOT / 'package'), str(source), '-o', str(binary)], check=True)
    raise SystemExit(subprocess.run([str(binary)]).returncode)
