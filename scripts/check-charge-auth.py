#!/usr/bin/env python3
"""Host checks for liuqin P1 native fast charging: boot args, build-mac.sh usb=1, and ShengChargeAuth."""
import os
import re
import shlex
import subprocess
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
board = tomllib.loads((ROOT / 'board.toml').read_text(encoding='utf-8'))
args = board['payload']['kernel_args']
assert 'usb=1' in args, 'usb=1 missing from board.toml kernel_args'
assert 'adsp=2' in args and 'battery=1' in args, 'adsp=2 / battery=1 missing'
assert 'charge-auth=1' in args, 'charge-auth=1 missing from board.toml kernel_args'
assert len(' '.join(args).encode()) <= 1000, 'payload kernel_args exceeds 1000 bytes'

build_mac = (ROOT / 'scripts/build-mac.sh').read_text(encoding='utf-8')
pkg_match = re.search(r'package\(\)\s*\{(.*?)\n\}', build_mac, re.S)
assert pkg_match, 'package() not found in scripts/build-mac.sh'
assert 'usb=4' not in pkg_match.group(1), 'package() must not override board.toml usb=1 with usb=4'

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
static int reply_scalar(ShengChargeAuth *a, uint32_t opcode, uint32_t property, uint32_t value, uint32_t result, uint64_t now) {
    uint8_t frame[24] = {0};
    put(frame, 0, 32778u); put(frame, 4, 1); put(frame, 8, opcode); put(frame, 12, property);
    put(frame, 16, value); put(frame, 20, result);
    return sheng_charge_auth_receive(a, frame, sizeof frame, now);
}
static int reply_bytes(ShengChargeAuth *a, uint32_t opcode, uint32_t property, const uint8_t *payload, unsigned len, uint64_t now) {
    uint8_t frame[52] = {0};
    put(frame, 0, 32778u); put(frame, 4, 1); put(frame, 8, opcode); put(frame, 12, property);
    memcpy(frame + 16, payload, len);
    return sheng_charge_auth_receive(a, frame, 16u + len, now);
}
static void drain_diagnostics(ShengChargeAuth *a, uint64_t *now, int with_pumps) {
    uint8_t req[SHENG_CHARGE_REQUEST_BYTES];
    while (a->state == ChargeDiagnostics) {
        uint32_t n = sheng_charge_auth_next(a, *now, req);
        if (!n) break;
        assert(n == 24 && word(req + 8) == 0x50u);
        uint32_t prop = word(req + 16);
        assert(prop != 0xffu && prop != 0xe7u); /* liuqin skips absent pps_ptf */
        uint32_t val = 1;
        if (with_pumps) {
            if (prop == 0x1bu) val = 9000;
            else if (prop == 0x18u) val = 3000;
            else if (prop == 0x19u) val = 2800;
        }
        assert(reply_scalar(a, 0x50u, prop, val, 0, *now) == 1);
    }
    assert(a->state == ChargeDone || a->state == ChargeFailed);
}

int main(void) {
    ShengChargeAuth a;
    const ShengChargeCrypto crypto = {test_random, test_hmac};
    uint8_t req[SHENG_CHARGE_REQUEST_BYTES] = {0};
    uint8_t digest[32];
    memset(digest, 0x42, sizeof digest);

    /* 1. Disabled: zero requests */
    sheng_charge_auth_init(&a, NULL);
    sheng_charge_auth_start_boot(&a, 100);
    sheng_charge_auth_observe(&a, 1, 8, 100);
    assert(sheng_charge_auth_next(&a, 100, req) == 0);

    /* 2. Unconditional boot dual-gauge authentication (0x03 master + 0x8b slave) while offline */
    sheng_charge_auth_init(&a, &crypto);
    sheng_charge_auth_start_boot(&a, 100);
    assert(sheng_charge_auth_next(&a, 100, req) == 24);
    assert(word(req + 8) == 0x50u && word(req + 16) == 0x03u); /* XM_PROP_AUTHENTIC */
    assert(reply_scalar(&a, 0x50u, 0x03u, 0, 0, 100) == 1);
    assert(sheng_charge_auth_next(&a, 100, req) == 52);
    assert(word(req + 8) == 0x51u && word(req + 12) == 0x01u && req[48] == 0);
    assert(reply_scalar(&a, 0x51u, 0x01u, 0, 0, 100) == 1);
    assert(sheng_charge_auth_next(&a, 1500, req) == 52);
    assert(word(req + 8) == 0x50u && word(req + 12) == 0x01u && req[48] == 0);
    assert(reply_bytes(&a, 0x50u, 0x01u, digest, 32, 1500) == 1);
    assert(sheng_charge_auth_next(&a, 1500, req) == 24);
    assert(word(req + 8) == 0x51u && word(req + 16) == 0x03u && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x03u, 1, 0, 1500) == 1);
    /* Slave gauge on liuqin-t-oss property 0x8b (NOT sheng 0xa5) */
    assert(sheng_charge_auth_next(&a, 1700, req) == 24);
    assert(word(req + 8) == 0x50u && word(req + 16) == 0x8bu);
    assert(reply_scalar(&a, 0x50u, 0x8bu, 0, 0, 1700) == 1);
    assert(sheng_charge_auth_next(&a, 1700, req) == 52);
    assert(word(req + 8) == 0x51u && word(req + 12) == 0x01u && req[48] == 1);
    assert(reply_scalar(&a, 0x51u, 0x01u, 0, 0, 1700) == 1);
    assert(sheng_charge_auth_next(&a, 3100, req) == 52);
    assert(word(req + 8) == 0x50u && word(req + 12) == 0x01u && req[48] == 1);
    assert(reply_bytes(&a, 0x50u, 0x01u, digest, 32, 3100) == 1);
    assert(sheng_charge_auth_next(&a, 3100, req) == 24);
    assert(word(req + 8) == 0x51u && word(req + 16) == 0x8bu && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x8bu, 1, 0, 3100) == 1);
    assert(a.gauge_verified == 3u && a.state == ChargeIdle);

    /* 3. Xiaomi MiPPS full handshake on liuqin property IDs + 7 -> 6 -> PdVerified(0x13)=1 order */
    uint64_t t = 5000;
    sheng_charge_auth_observe(&a, 1, 8, t);
    /* Fast check of 0x03 & 0x8b (already 1) */
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x03u);
    assert(reply_scalar(&a, 0x50u, 0x03u, 1, 0, t) == 1);
    t += 200;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x8bu);
    assert(reply_scalar(&a, 0x50u, 0x8bu, 1, 0, t) == 1);
    t += 500;
    /* SVID (0x12) & PDO2 (0x14) */
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x12u);
    assert(reply_scalar(&a, 0x50u, 0x12u, 0x2717u, 0, t) == 1);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x14u);
    assert(reply_scalar(&a, 0x50u, 0x14u, 0x12345678u, 0, t) == 1);
    /* Waiting for UCSI host data role */
    assert(sheng_charge_auth_next(&a, t, req) == 0);
    a.host_ready = 1;
    t += 100;
    /* VDM cmd 1..5 at 0x08..0x0c, polling VdmState 0x15 */
    for (uint32_t cmd = 1; cmd <= 5; ++cmd) {
        uint32_t n = sheng_charge_auth_next(&a, t, req);
        assert(n == (cmd <= 3 ? 24u : 32u));
        assert(word(req + 8) == 0x51u);
        assert(word(req + (n == 24 ? 16 : 12)) == 0x07u + cmd);
        assert(reply_scalar(&a, 0x51u, 0x07u + cmd, 0, 0, t) == 1);
        t += (cmd >= 4 ? 500 : 5);
        assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x50u && word(req + 16) == 0x15u);
        assert(reply_scalar(&a, 0x50u, 0x15u, cmd, 0, t) == 1);
    }
    /* VDM digest Get 0x0c (32B), then AdapterId Get 0x11 */
    assert(sheng_charge_auth_next(&a, t, req) == 32 && word(req + 8) == 0x50u && word(req + 12) == 0x0cu);
    assert(reply_bytes(&a, 0x50u, 0x0cu, digest, 16, t) == 1);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x50u && word(req + 16) == 0x11u);
    assert(reply_scalar(&a, 0x50u, 0x11u, 0x0000a661u, 0, t) == 1);
    assert(a.adapter_verified == 1u);
    /* liuqin validated sequence: REMOVE_COMPENSATION (0x0e, cmd 7) BEFORE VERIFIED (0x0d, cmd 6), NO cmd 8 */
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x51u && word(req + 16) == 0x0eu && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x0eu, 1, 0, t) == 1);
    t += 50;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x51u && word(req + 16) == 0x0du && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x0du, 1, 0, t) == 1);
    t += 50;
    /* PdVerified = 0x13 (NOT sheng 0x18) */
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x51u && word(req + 16) == 0x13u && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x13u, 1, 0, t) == 1);
    drain_diagnostics(&a, &t, 1);
    assert(a.state == ChargeDone && a.result == 0);
    int pmv = 0, pma = 0;
    assert(sheng_charge_auth_pump_input(&a, &pmv, &pma) == 1 && pmv == 9000 && pma == 5800);

    /* 4. Disconnect clears PdVerified (0x13) to 0 */
    t += 100;
    sheng_charge_auth_observe(&a, 0, 0, t);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x51u && word(req + 16) == 0x13u && word(req + 20) == 0);
    assert(reply_scalar(&a, 0x51u, 0x13u, 0, 0, t) == 1);
    assert(a.state == ChargeIdle && a.pd_verdict == 0);

    /* 5. Third-party standard PPS (non-Xiaomi SVID, usb_type=8, PDO2!=0) unlocks PdVerified (0x13)=1 */
    t += 100;
    sheng_charge_auth_observe(&a, 1, 8, t);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x03u);
    assert(reply_scalar(&a, 0x50u, 0x03u, 1, 0, t) == 1);
    t += 200;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x8bu);
    assert(reply_scalar(&a, 0x50u, 0x8bu, 1, 0, t) == 1);
    t += 500;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x12u);
    assert(reply_scalar(&a, 0x50u, 0x12u, 0x1234u, 0, t) == 1);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x14u);
    assert(reply_scalar(&a, 0x50u, 0x14u, 0xc819013cu, 0, t) == 1);
    t += 50;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x51u && word(req + 16) == 0x13u && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x13u, 1, 0, t) == 1);
    drain_diagnostics(&a, &t, 0);
    assert(a.state == ChargeDone && a.pd_verdict == 1 && a.adapter_verified == 0);

    /* 6. Fixed PD (usb_type=6, non-Xiaomi) does NOT assert PdVerified, but later PD->PD_PPS upgrade does */
    t += 100;
    sheng_charge_auth_observe(&a, 0, 0, t);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x13u && word(req + 20) == 0);
    assert(reply_scalar(&a, 0x51u, 0x13u, 0, 0, t) == 1);
    t += 100;
    sheng_charge_auth_observe(&a, 1, 6, t);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x03u);
    assert(reply_scalar(&a, 0x50u, 0x03u, 1, 0, t) == 1);
    t += 200;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x8bu);
    assert(reply_scalar(&a, 0x50u, 0x8bu, 1, 0, t) == 1);
    t += 500;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x12u);
    assert(reply_scalar(&a, 0x50u, 0x12u, 0x1234u, 0, t) == 1);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x14u);
    assert(reply_scalar(&a, 0x50u, 0x14u, 0xc819013cu, 0, t) == 1);
    drain_diagnostics(&a, &t, 0);
    assert(a.state == ChargeDone && a.pd_verdict == 0);
    /* Upgrade same attach to PD_PPS (8) */
    t += 100;
    sheng_charge_auth_observe(&a, 1, 8, t);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x03u);
    assert(reply_scalar(&a, 0x50u, 0x03u, 1, 0, t) == 1);
    t += 200;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x8bu);
    assert(reply_scalar(&a, 0x50u, 0x8bu, 1, 0, t) == 1);
    t += 500;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x12u);
    assert(reply_scalar(&a, 0x50u, 0x12u, 0x1234u, 0, t) == 1);
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 16) == 0x14u);
    assert(reply_scalar(&a, 0x50u, 0x14u, 0xc819013cu, 0, t) == 1);
    t += 50;
    assert(sheng_charge_auth_next(&a, t, req) == 24 && word(req + 8) == 0x51u && word(req + 16) == 0x13u && word(req + 20) == 1);
    assert(reply_scalar(&a, 0x51u, 0x13u, 1, 0, t) == 1);
    drain_diagnostics(&a, &t, 0);
    assert(a.state == ChargeDone && a.pd_verdict == 1);

    puts("PASS liuqin P1 charge auth (boot dual-gauge, MiPPS 7->6, standard PPS, disconnect clear, pump telemetry)");
    return 0;
}
"""

cc = shlex.split(os.environ.get('CC', 'cc'), posix=os.name != 'nt')
san = [] if os.name == 'nt' else ['-fsanitize=undefined', '-fno-sanitize-recover=all']
with tempfile.TemporaryDirectory() as folder:
    source = Path(folder, 'charge.c')
    binary = Path(folder, 'charge.exe' if os.name == 'nt' else 'charge')
    source.write_text(MAIN, encoding='utf-8')
    subprocess.run(
        cc + ['-std=c11', '-Wall', '-Wextra', '-Werror'] + san +
        ['-I', str(ROOT / 'package'), str(source), str(ROOT / 'package/ShengChargeAuth.c'), '-o', str(binary)],
        check=True,
    )
    subprocess.run([str(binary)], check=True)
print('PASS board.toml + build-mac.sh + liuqin charge-auth config')
