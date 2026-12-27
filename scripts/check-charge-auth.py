#!/usr/bin/env python3
"""Host checks for the 67 W charging enablement: board arguments and ShengChargeAuth basic flow."""
import os
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
board = tomllib.loads((ROOT / 'board.toml').read_text())
args = board['payload']['kernel_args']
assert 'charge-auth=1' in args, 'charge-auth=1 missing from board.toml kernel_args'
assert 'vsync=120' in args and 'vsync-fixed=1' in args
extra = ['usb=4', 'exec-log=1', 'build-tag=a', 'gpu-turnip=1']
override_keys = {item.split('=', 1)[0] for item in extra}
line = ' '.join(extra + [item for item in args if item.split('=', 1)[0] not in override_keys])
assert len(line.encode()) <= 1000, f'final kernel command line is {len(line)} bytes; limit 1000'

MAIN = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "ShengChargeAuth.h"

static uint32_t word(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void put(uint8_t *p, unsigned at, uint32_t v) {
    p[at] = (uint8_t)v; p[at + 1] = (uint8_t)(v >> 8); p[at + 2] = (uint8_t)(v >> 16); p[at + 3] = (uint8_t)(v >> 24);
}
static void test_random(void *bytes, uint32_t count) {
    for (uint32_t i = 0; i < count; ++i) ((uint8_t *)bytes)[i] = (uint8_t)(0x5a + i);
}
static void test_hmac(const uint8_t *key, uint32_t keyBytes, const uint8_t *message, uint32_t bytes, uint8_t digest[32]) {
    (void)key; (void)keyBytes; (void)message; (void)bytes;
    memset(digest, 0x42, 32);
}
static int reply(ShengChargeAuth *a, uint32_t opcode, uint32_t property, uint32_t value, uint32_t result, uint64_t now) {
    uint8_t frame[24] = {0};
    put(frame, 0, 32778u); put(frame, 4, 1); put(frame, 8, opcode); put(frame, 12, property);
    put(frame, 16, value); put(frame, 20, result);
    return sheng_charge_auth_receive(a, frame, sizeof frame, now);
}

int main(void) {
    ShengChargeAuth a;
    const ShengChargeCrypto crypto = {test_random, test_hmac};
    uint8_t request[SHENG_CHARGE_REQUEST_BYTES] = {0};

    sheng_charge_auth_init(&a, NULL);
    sheng_charge_auth_observe(&a, 1, 6, 100);
    assert(sheng_charge_auth_next(&a, 100, request) == 0);   /* disabled: no requests */

    sheng_charge_auth_init(&a, &crypto);
    assert(a.enabled);
    sheng_charge_auth_observe(&a, 1, 6, 100);                /* PD sink */
    assert(sheng_charge_auth_next(&a, 100, request) == 24);
    assert(word(request + 8) == 0x50u && word(request + 16) == 0x03u);
    assert(reply(&a, 0x50u, 0x03u, 1, 0, 100) == 1);          /* cell 1 authenticated */
    assert(sheng_charge_auth_next(&a, 600, request) == 24);
    assert(word(request + 8) == 0x50u && word(request + 16) == 0xa5u);
    assert(reply(&a, 0x50u, 0xa5u, 1, 0, 600) == 1);          /* cell 2 authenticated */
    assert(sheng_charge_auth_next(&a, 1100, request) == 24);
    assert(word(request + 8) == 0x50u && word(request + 16) == 0x17u);
    assert(reply(&a, 0x50u, 0x17u, 0x2717u, 0, 1100) == 1);   /* Xiaomi SVID */
    assert(sheng_charge_auth_next(&a, 1100, request) == 24);
    assert(word(request + 16) == 0x19u);
    assert(reply(&a, 0x50u, 0x19u, 1, 0, 1100) == 1);         /* PDO2 present */
    assert(sheng_charge_auth_next(&a, 1100, request) == 0);   /* waiting for host data role */
    a.host_ready = 1;
    assert(sheng_charge_auth_next(&a, 1200, request) == 24);
    assert(word(request + 8) == 0x51u && word(request + 16) == 0x0du);

    sheng_charge_auth_init(&a, &crypto);
    sheng_charge_auth_observe(&a, 1, 5, 100);                 /* Type-C current, not PD */
    assert(sheng_charge_auth_next(&a, 100, request) == 0);
    puts("charge auth: PASS");
    return 0;
}
"""

with tempfile.TemporaryDirectory() as folder:
    source = Path(folder, 'charge.c')
    binary = source.with_suffix('')
    source.write_text(MAIN.replace('    ShengBattmgr_dummy: ;\n', ''))
    subprocess.run([os.environ.get('CC') or 'cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-I', str(ROOT / 'package'), str(source),
                    str(ROOT / 'package/ShengChargeAuth.c'), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
print('charge-auth config: PASS (charge-auth=1)')
