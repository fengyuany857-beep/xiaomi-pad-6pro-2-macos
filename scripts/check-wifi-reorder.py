#!/usr/bin/env python3
"""Host test of drivers/LiuqinWifi/ath11k/reorder: when a refused queue gets a new start, which refused frames go up all the same, and
that the patch hooks what reorder_rx.inc offers."""
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REORDER = ROOT / 'drivers/LiuqinWifi/ath11k/reorder'
TEST = r"""
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "pong_reorder.h"
#include "pong_counts.h"

static unsigned after(unsigned first, unsigned step, unsigned every_ms, unsigned most)
{
    struct pong_reorder_queue q = {0};
    for (unsigned i = 0; i < most; i++)
        if (pong_reorder_refused(&q, 1, (first + i * step) & 0xfff, 1000 + i * every_ms)) return i + 1;
    return 0;
}
static unsigned frame(unsigned char *e, unsigned type)
{
    memset(e, 0, 128); e[12] = type >> 8; e[13] = type; return 60;
}

int main(void)
{
    /* The router answers one request a second, from numbers the chip does not look at: a new start with the third. */
    assert(after(3000, 1, 1000, 10) == 3);
    assert(after(4094, 1, 1000, 10) == 3);              /* the numbers come round */
    assert(after(3000, 5, 1000, 10) == 3);              /* others of its frames got lost */
    /* Late repetitions of a running stream: together within milliseconds, or hundreds of numbers apart. */
    assert(after(100, 1, 1, 60) == 0);
    assert(after(100, 700, 1000, 60) == 0);
    /* One frame repeated, and one in a while. */
    assert(after(100, 0, 1000, 60) == 0);
    assert(after(100, 1, 11000, 60) == 0);
    {   /* a repetition in between neither counts nor starts over; another peer does; after a new start the count begins again */
        struct pong_reorder_queue q = {0};
        assert(!pong_reorder_refused(&q, 1, 10, 0) && !pong_reorder_refused(&q, 1, 11, 1000) && !pong_reorder_refused(&q, 1, 11, 1001));
        assert(pong_reorder_refused(&q, 1, 12, 2000));
        assert(!pong_reorder_refused(&q, 1, 13, 3000) && !pong_reorder_refused(&q, 1, 14, 4000) && !pong_reorder_refused(&q, 2, 15, 5000));
        assert(!pong_reorder_refused(&q, 2, 16, 6000) && pong_reorder_refused(&q, 2, 17, 7000));
    }

    unsigned char e[128];
    unsigned n = frame(e, 0x0806); assert(pong_reorder_vital(e, n) && !pong_reorder_vital(e, 13));
    n = frame(e, 0x888e); assert(pong_reorder_vital(e, n));
    n = frame(e, 0x0800); e[14] = 0x45; e[23] = 17; e[35] = 67; e[37] = 68; assert(pong_reorder_vital(e, n));
    assert(!pong_reorder_vital(e, 37));                 /* cut short */
    e[21] = 8; assert(!pong_reorder_vital(e, n)); e[21] = 0;   /* a later fragment */
    e[37] = 53; assert(!pong_reorder_vital(e, n)); e[37] = 68;
    e[23] = 6; assert(!pong_reorder_vital(e, n));       /* TCP */
    n = frame(e, 0x0800); e[14] = 0x46; e[23] = 17; e[39] = 67; e[41] = 68; assert(pong_reorder_vital(e, n));   /* with options */
    n = frame(e, 0x86dd); e[20] = 58; e[54] = 136; assert(pong_reorder_vital(e, n));
    e[54] = 128; assert(!pong_reorder_vital(e, n));     /* a ping */
    n = frame(e, 0x86dd); e[20] = 17; e[54] = 2; e[55] = 0x23; e[56] = 2; e[57] = 0x22; assert(pong_reorder_vital(e, n));   /* 547 to 546 */
    e[57] = 0x24; assert(!pong_reorder_vital(e, n));
    assert(!pong_reorder_vital(e, 57));
    puts("reorder: 24 cases pass");

    {   /* the firmware's answer: another block first, then the one with the counts, each word its own number */
        unsigned char a[4 + 8 + 4 + 4 * 60]; struct pong_firmware_counts c = {0};
        memset(a, 0xee, sizeof a);
        a[0] = 27; a[1] = 8 << 4; a[2] = a[3] = 0;                          /* tag 27, 8 bytes */
        a[12] = PONG_COUNTS_BLOCK; a[13] = (240 & 15) << 4; a[14] = 240 >> 4; a[15] = 0;
        for (unsigned i = 0; i < 60; i++) {a[16 + 4 * i] = i; a[17 + 4 * i] = 1; a[18 + 4 * i] = a[19 + 4 * i] = 0;}
        assert(pong_counts_read(a, sizeof a, &c));
        assert(c.whole == 256 + 2 && c.broken == 256 + 3 && c.group == 256 + 41 && c.all == 256 + 42 && c.single == 256 + 43 &&
               c.dropped == 256 + 45 && c.kept == 256 + 46);
        assert(!pong_counts_read(a, sizeof a - 1, &c) && !pong_counts_read(a, 12, &c) && !pong_counts_read(a, 3, &c));
        a[13] = 8 << 4; a[14] = 0;                                          /* too short a block is not read */
        assert(!pong_counts_read(a, 24, &c));
    }
    puts("counts: 6 cases pass");
}
"""

with tempfile.TemporaryDirectory() as folder:
    source, program = Path(folder, 'test.c'), Path(folder, 'test')
    source.write_text(TEST)
    subprocess.run(['cc', '-std=gnu11', '-O1', '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    '-I', str(REORDER), str(source), '-o', str(program)], check=True)
    subprocess.run([str(program)], check=True)

patch, code = (REORDER / 'ath11k-reorder.patch').read_text(), (REORDER / 'reorder_rx.inc').read_text()
added = '\n'.join(line[1:] for line in patch.splitlines() if line.startswith('+') and not line.startswith('+++'))
for name in re.findall(r'^static bool (pong_reorder_(?:entry|keep))|^static void (pong_reorder_finish)', code, re.M):
    name = next(filter(None, name))
    assert added.count(name + '(') == 1, f'{name} is not called exactly once'
# A frame refused for its packet number may be an old one sent again by somebody else.
assert 'PN_CHECK_FAILED' not in code and 'PN_ERR_FLAG_SET' not in code
print('reorder: the patch calls what it adds')
for call in ('pong_counts_answer(ab, skb);', 'pong_counts_group(msdu->data, is_decrypted, err_bitmap);', '#include "counts_rx.inc"'):
    assert added.count(call) == 1, f'{call} is not there exactly once'
print('counts: the patch takes both')
