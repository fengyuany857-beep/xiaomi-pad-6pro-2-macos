#!/usr/bin/env python3
"""Exercise the USB input-limit policy with simulated battery-manager replies."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN = r"""
#include <assert.h>
#include <stdio.h>
#include "ShengBattmgr.h"

static uint32_t word(const uint8_t *frame, unsigned at) {
    return (uint32_t)frame[at] | (uint32_t)frame[at + 1] << 8 |
           (uint32_t)frame[at + 2] << 16 | (uint32_t)frame[at + 3] << 24;
}

static void put(uint8_t *frame, unsigned at, uint32_t value) {
    for (unsigned byte = 0; byte < 4; ++byte)
        frame[at + byte] = (uint8_t)(value >> (8 * byte));
}

static void notify(ShengBattmgr *b) {
    uint8_t frame[12] = {0};
    put(frame, 0, SHENG_BATTMGR_OWNER);
    put(frame, 4, SHENG_BATTMGR_TYPE_NOTIFY);
    put(frame, 8, SHENG_BATTMGR_OP_NOTIFICATION);
    assert(sheng_battmgr_receive(b, frame, sizeof frame) == BmNotified);
}

/* Reply to a refresh. A negative field models a firmware read failure. */
static void read_supply(ShengBattmgr *b, int online, int usb_type, int adapter, int interrupt) {
    uint8_t frame[SHENG_BATTMGR_REQUEST_BYTES];
    uint32_t cycle = b->cycles_done;
    if (b->cursor >= BmFields) sheng_battmgr_refresh(b, 1);
    while (b->cycles_done == cycle) {
        assert(sheng_battmgr_next(b, frame) == sizeof frame);
        assert(word(frame, 8) != SHENG_BATTMGR_OP_USB_SET);
        int value = 0;
        if (word(frame, 8) == SHENG_BATTMGR_OP_USB_GET) {
            switch (word(frame, 16)) {
                case 0: value = online; break;
                case 5: value = 500000; break;
                case 6:
                    value = usb_type;
                    if (interrupt) notify(b);
                    break;
                case 7: value = adapter; break;
            }
        }
        put(frame, 12, word(frame, 16));
        put(frame, 16, value < 0 ? 0 : (uint32_t)value);
        put(frame, 20, value < 0 ? 1 : 0);
        assert(sheng_battmgr_receive(b, frame, sizeof frame) != BmIgnored);
    }
}

int main(void) {
    ShengBattmgr b;
    uint8_t frame[SHENG_BATTMGR_REQUEST_BYTES] = {0};
    sheng_battmgr_init(&b);
    read_supply(&b, 1, 1, 1, 0);   /* Confirmed SDP still gets the existing limit. */
    assert(sheng_battmgr_next(&b, frame) == sizeof frame);
    assert(word(frame, 8) == SHENG_BATTMGR_OP_USB_SET && word(frame, 20) == 900000);
    sheng_battmgr_init(&b);
    read_supply(&b, 1, 3, 3, 0);
    assert(sheng_battmgr_next(&b, frame) == sizeof frame);
    assert(word(frame, 8) == SHENG_BATTMGR_OP_USB_SET && word(frame, 20) == 1500000);

    sheng_battmgr_init(&b);
    for (int type = 5; type <= 8; ++type) {
        read_supply(&b, 1, type, 1, 0);   /* Stale SDP detection on a Type-C/PD supply. */
        assert(b.limit_due == 0);
    }
    read_supply(&b, 0, 1, 1, 0);
    assert(b.limit_due == 0);
    read_supply(&b, -1, 1, 1, 0);
    assert(b.limit_due == 0);
    read_supply(&b, 1, -1, 1, 0);
    assert(b.limit_due == 0);
    read_supply(&b, 1, 0, 1, 0);
    assert(b.limit_due == 0);
    read_supply(&b, 1, 1, 3, 0);
    assert(b.limit_due == 0);
    read_supply(&b, 1, 1, 1, 1);
    assert(b.limit_due == 0);    /* An event during the refresh makes the result stale. */
    read_supply(&b, 1, 1, -1, 0);   /* A valid USB type is enough if the optional field is absent. */
    assert(b.limit_due == 900000);

    notify(&b);
    assert(b.limit_due == 0);
    assert(sheng_battmgr_next(&b, frame) == sizeof frame);
    assert(word(frame, 8) != SHENG_BATTMGR_OP_USB_SET);
    puts("USB input limit: PASS");
    return 0;
}
"""

with tempfile.TemporaryDirectory() as folder:
    source = Path(folder, "limit.c")
    binary = source.with_suffix("")
    source.write_text(MAIN)
    subprocess.run(
        [os.environ.get("CC", "cc"), "-std=c11", "-Wall", "-Wextra", "-Werror",
         "-fsanitize=address,undefined", "-I", ROOT / "package", source,
         ROOT / "package/ShengBattmgr.c", "-o", binary],
        check=True,
    )
    subprocess.run([binary], check=True)
