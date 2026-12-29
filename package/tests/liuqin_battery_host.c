/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include <assert.h>
#include <stdio.h>
#include "ShengBattmgr.h"
#include "BatteryReserve.h"
#include "LiuqinStatus.h"

static uint32_t word(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static void put(uint8_t *p, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i) p[i] = (uint8_t)(value >> (8 * i));
}

enum {BATTERY = 0x30, USB = 0x32, BOARD = 0x50};
static const struct {int opcode, id; int32_t value;} profile[BmFields] = {
    [BmStatus] = {BATTERY, 0, 1}, [BmPresent] = {BATTERY, 2, 1}, [BmCapacity] = {BATTERY, 4, 7350},
    [BmVoltage] = {BATTERY, 7, 4100000}, [BmCurrent] = {BATTERY, 9, -500000}, [BmTemperature] = {BATTERY, 13, -120},
    [BmCharge] = {BATTERY, 15, 6300000}, [BmTimeToEmpty] = {BATTERY, 21, 6000}, [BmTimeToFull] = {BATTERY, 20, 1200},
    [BmFull] = {BATTERY, 18, 8600000}, [BmDesign] = {BATTERY, 17, 8600000}, [BmCycles] = {BATTERY, 16, 44},
    [BmChargeType] = {BATTERY, 3, 1}, [BmThermalLevel] = {BATTERY, 10, 2}, [BmChargeCurrent] = {BATTERY, 12, 1000000},
    [BmUsbOnline] = {USB, 0, 1}, [BmUsbType] = {USB, 6, 1}, [BmUsbAdapter] = {USB, 7, 1},
    [BmUsbVoltage] = {USB, 1, 9000000}, [BmUsbCurrent] = {USB, 3, 1000000},
    [BmUsbLimit] = {USB, 5, 500000}, [BmUsbMax] = {USB, 4, 3000000},
    [BmRealType] = {BOARD, 0x06, 8}, [BmPowerMax] = {BOARD, 0x2c, 27}, [BmPdVerified] = {BOARD, 0x13, 0},
    [BmInputSuspend] = {BOARD, 0x25, 0}, [BmAuthentic] = {BOARD, 0x03, 1}, [BmSlaveAuthentic] = {BOARD, 0x8b, 0},
    [BmGauge1Remaining] = {BOARD, 0x78, 1}, [BmGauge1Full] = {BOARD, 0x79, 100},
    [BmGauge2Remaining] = {BOARD, 0x98, 1}, [BmGauge2Full] = {BOARD, 0x99, 100},
};

static void notify(ShengBattmgr *b)
{
    uint8_t frame[16] = {0};
    put(frame, 32778);
    put(frame + 4, 2);
    put(frame + 8, 7);
    put(frame + 12, USB);
    assert(sheng_battmgr_receive(b, frame, 12) == BmIgnored);
    assert(sheng_battmgr_receive(b, frame, sizeof frame) == BmNotified);
}

typedef struct {
    int online, type, adapter, real_type, status, suspended;
    int replace, error, timeout, interrupt;
    int32_t value;
} Supply;

static ShengBatterySnapshot sample(ShengBattmgr *b, Supply v)
{
    uint8_t frame[24];
    const uint32_t prev = b->cycles_done;
    sheng_battmgr_refresh(b, 1);
    while (b->cycles_done == prev) {
        const int field = b->cursor;
        assert(sheng_battmgr_next(b, frame) == sizeof frame);
        assert(word(frame + 8) == (uint32_t)profile[field].opcode);
        assert(word(frame + 16) == (uint32_t)profile[field].id);
        assert(sheng_battmgr_next(b, frame) == 0);
        if (field == v.timeout) {
            sheng_battmgr_timeout(b);
            assert(b->last_timeout == field);
            continue;
        }
        if (field == v.interrupt) notify(b);
        int32_t value = profile[field].value;
        switch (field) {
        case BmUsbOnline: value = v.online; break;
        case BmUsbType: value = v.type; break;
        case BmUsbAdapter: value = v.adapter; break;
        case BmRealType: value = v.real_type; break;
        case BmStatus: value = v.status; break;
        case BmInputSuspend: value = v.suspended; break;
        }
        if (field == v.replace) value = v.value;
        put(frame + 12, word(frame + 16) ^ 0xffu);
        put(frame + 16, (uint32_t)value);
        put(frame + 20, field == v.error);
        assert(sheng_battmgr_receive(b, frame, sizeof frame) == BmIgnored);
        assert(b->in_flight);
        put(frame + 12, (uint32_t)profile[field].id);
        assert(sheng_battmgr_receive(b, frame, sizeof frame - 1) == BmIgnored);
        assert(sheng_battmgr_receive(b, frame, sizeof frame) != BmIgnored);
    }
    if (v.interrupt < 0 && b->cursor >= BmFields) assert(sheng_battmgr_next(b, frame) == 0);
    ShengBatterySnapshot s;
    sheng_battmgr_snapshot(b, &s);
    return s;
}

int main(void)
{
    ShengBattmgr b;
    sheng_battmgr_init(&b);
    Supply pd = {1, 1, 1, 8, 1, 0, -1, -1, -1, -1, 0};
    ShengBatterySnapshot s = sample(&b, pd);
    assert(s.percent == 74 && s.charge_known && s.charging && !s.fully_charged);
    assert(s.voltage_mv == 4100 && s.current_ma == 500 && s.temperature == -120);
    assert(s.raw_mah == 6300 && s.full_mah == 8600 && s.time_to_full_min == 20);
    assert(s.adapter_family == 0xe000400a && s.adapter_watts == 27 && s.adapter_ma == 3000);
    assert(s.input_known && s.input_ma == 1000);
    struct lq_power p = lq_power_flow(s.external, s.input_mv, s.input_ma, s.voltage_mv, s.current_ma);
    assert(p.in_mw == 9000 && p.battery_mw == 2050 && p.load_mw == 6950);

    const uint32_t families[] = {0xe0004007, 0xe0004000, 0xe0004004, 0xe0004005, 0xe0004007,
                                 0xe0004009, 0xe000400a, 0xe000400a, 0xe000400a};
    for (int i = 0; i < 9; ++i) {
        Supply cable = pd;
        cable.real_type = 0;
        cable.adapter = i;
        assert(sample(&b, cable).adapter_family == families[i]);
    }
    Supply bad = pd;
    bad.timeout = BmUsbCurrent;
    s = sample(&b, bad);
    assert(!s.input_known && s.adapter_watts == 27 && s.charging);
    bad.timeout = -1;
    bad.error = BmCapacity;
    s = sample(&b, bad);
    assert(!s.charge_known); /* 不回退到 1% 的板级电量计。 */
    bad.error = -1;
    bad.replace = BmCapacity;
    bad.value = 10100;
    assert(!sample(&b, bad).charge_known);
    bad.replace = BmCurrent;
    bad.value = INT32_MIN;
    assert(!sample(&b, bad).current_known);
    bad.replace = BmUsbOnline;
    assert(!sample(&b, bad).external_known);
    bad.replace = BmUsbCurrent;
    assert(!sample(&b, bad).input_known);
    bad.replace = BmCapacity;
    bad.value = 100;
    assert(sample(&b, bad).percent == 1);
    bad.value = 10000;
    assert(!sample(&b, bad).fully_charged);
    bad.status = 4;
    assert(sample(&b, bad).fully_charged);
    bad = pd;
    bad.replace = BmUsbCurrent;
    s = sample(&b, bad);
    assert(s.input_known && s.input_ma == 0 && s.adapter_watts == 27);

    Supply disconnected = pd;
    disconnected.online = 0;
    disconnected.interrupt = BmUsbVoltage;
    s = sample(&b, disconnected);
    assert(!s.external_known && !s.input_known && !s.charging);
    disconnected.interrupt = -1;
    s = sample(&b, disconnected);
    assert(s.external_known && !s.external && !s.charging && !s.adapter_watts);
    Supply protection = pd;
    protection.suspended = 1;
    s = sample(&b, protection);
    assert(s.external && s.input_suspended && !s.charging);
    assert(sample(&b, pd).charging);
    /* Real liuqin firmware reports BmCharge ~1 mAh while SOC=25%; fall back to full*pct/100 or g1+g2. */
    Supply tiny_charge = pd;
    tiny_charge.replace = BmCharge;
    tiny_charge.value = 1000;
    s = sample(&b, tiny_charge);
    assert(s.percent == 74 && s.raw_mah == 6364);
    /* Filter bogus short ADSP TimeToFull (<180s) during mid-charge pump ramp, keep legitimate near-full estimate. */
    Supply bogus_ttf = pd;
    bogus_ttf.replace = BmTimeToFull;
    bogus_ttf.value = 60;
    s = sample(&b, bogus_ttf);
    assert(s.percent == 74 && s.time_to_full_min == -1);
    bogus_ttf.replace = BmCapacity;
    bogus_ttf.value = 9600;
    /* Set BmTimeToFull=60 via a quick non-slow refresh and confirm g1/g2 remaining are also polled on fast refresh. */
    b.value[BmTimeToFull] = 60;
    s = sample(&b, bogus_ttf);
    assert(s.percent == 96 && s.time_to_full_min == 20);
    b.value[BmTimeToFull] = 60;
    sheng_battmgr_snapshot(&b, &s);
    assert(s.percent == 96 && s.time_to_full_min == 1);
    /* Non-slow refresh must include BmGauge1Remaining and BmGauge2Remaining so g1+g2 updates live. */
    {
        uint8_t frame[24];
        int saw_g1 = 0, saw_g2 = 0;
        const uint32_t prev = b.cycles_done;
        sheng_battmgr_refresh(&b, 0);
        while (b.cycles_done == prev) {
            const int field = b.cursor;
            assert(sheng_battmgr_next(&b, frame) == sizeof frame);
            int32_t val = profile[field].value;
            if (field == BmCharge) val = 1000;
            if (field == BmGauge1Remaining) { val = 2000000; saw_g1 = 1; }
            if (field == BmGauge2Remaining) { val = 2100000; saw_g2 = 1; }
            put(frame + 12, (uint32_t)profile[field].id);
            put(frame + 16, (uint32_t)val);
            put(frame + 20, 0);
            assert(sheng_battmgr_receive(&b, frame, sizeof frame) != BmIgnored);
        }
        assert(saw_g1 && saw_g2);
        sheng_battmgr_snapshot(&b, &s);
        assert(s.raw_mah == 4100);
    }
    sheng_battmgr_init(&b);
    sheng_battmgr_snapshot(&b, &s);
    assert(!s.charge_known && !s.external_known && !s.input_known);
    puts("PASS 充电器分类、固件属性请求、遥测换算、无效回复、超时、连接变化与输入暂停");
}
