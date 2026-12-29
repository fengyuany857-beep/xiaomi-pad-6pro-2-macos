/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#include "ShengBattmgr.h"

#ifndef LIUQIN_BATTMGR_REVISION
#define LIUQIN_BATTMGR_REVISION "未标记"
#endif

const char *sheng_battmgr_revision(void) {return LIUQIN_BATTMGR_REVISION;}

/* Battery properties as this board's firmware numbers them (one more after charge control limit max than the common list): status 0,
 * health 1, present 2, charge type 3, capacity 4 (hundredths of a percent), SOH 5, OCV 6, voltage now 7 (uV), voltage max 8, current
 * now 9 (uA), thermal level 10, its max 11, charge current 12 (uA), temperature 13 (hundredths of a degree), technology 14, charge
 * counter 15 (uAh), cycle count 16, full design 17 (uAh), full 18 (uAh), model 19 (a string), time to full 20 (s), time to empty 21 (s).
 * USB: online 0, voltage now 1 (uV), voltage max 2, current now 3 (uA), current max 4, input current limit 5, type 6, adapter type 7.
 * 小米板级属性采用 MiCode 的 liuqin-t-oss 编号。USB 6 不作为充电器分类依据。
 * 电量采用标准电池属性。板级电量计只供诊断，不能假定存在两节电池。 */
static const struct {uint8_t opcode, property, slow;} kFields[BmFields] = {
    [BmStatus] = {SHENG_BATTMGR_OP_BATTERY_GET, 0, 0},
    [BmPresent] = {SHENG_BATTMGR_OP_BATTERY_GET, 2, 0},
    [BmCapacity] = {SHENG_BATTMGR_OP_BATTERY_GET, 4, 0},
    [BmVoltage] = {SHENG_BATTMGR_OP_BATTERY_GET, 7, 0},
    [BmCurrent] = {SHENG_BATTMGR_OP_BATTERY_GET, 9, 0},
    [BmTemperature] = {SHENG_BATTMGR_OP_BATTERY_GET, 13, 0},
    [BmCharge] = {SHENG_BATTMGR_OP_BATTERY_GET, 15, 0},
    [BmUsbOnline] = {SHENG_BATTMGR_OP_USB_GET, 0, 0},
    [BmUsbType] = {SHENG_BATTMGR_OP_USB_GET, 6, 0},
    [BmUsbVoltage] = {SHENG_BATTMGR_OP_USB_GET, 1, 0},
    [BmUsbCurrent] = {SHENG_BATTMGR_OP_USB_GET, 3, 0},
    [BmTimeToEmpty] = {SHENG_BATTMGR_OP_BATTERY_GET, 21, 0},
    [BmTimeToFull] = {SHENG_BATTMGR_OP_BATTERY_GET, 20, 0},
    /* 板级电量计剩余容量常规轮询，避免快充期间 AppleRawCurrentCapacity 滞后冻结；满充容量仍低频轮询。 */
    [BmGauge1Remaining] = {SHENG_BATTMGR_OP_BOARD_GET, 0x78, 0},
    [BmGauge1Full] = {SHENG_BATTMGR_OP_BOARD_GET, 0x79, 1},
    [BmGauge2Remaining] = {SHENG_BATTMGR_OP_BOARD_GET, 0x98, 0},
    [BmGauge2Full] = {SHENG_BATTMGR_OP_BOARD_GET, 0x99, 1},
    [BmFull] = {SHENG_BATTMGR_OP_BATTERY_GET, 18, 1},
    [BmDesign] = {SHENG_BATTMGR_OP_BATTERY_GET, 17, 1},
    [BmCycles] = {SHENG_BATTMGR_OP_BATTERY_GET, 16, 1},
    [BmUsbAdapter] = {SHENG_BATTMGR_OP_USB_GET, 7, 0},
    [BmUsbLimit] = {SHENG_BATTMGR_OP_USB_GET, 5, 0},
    [BmUsbMax] = {SHENG_BATTMGR_OP_USB_GET, 4, 0},
    [BmChargeType] = {SHENG_BATTMGR_OP_BATTERY_GET, 3, 0},
    [BmThermalLevel] = {SHENG_BATTMGR_OP_BATTERY_GET, 10, 0},
    [BmChargeCurrent] = {SHENG_BATTMGR_OP_BATTERY_GET, 12, 0},
    [BmRealType] = {SHENG_BATTMGR_OP_BOARD_GET, 0x06, 0},
    [BmPowerMax] = {SHENG_BATTMGR_OP_BOARD_GET, 0x2c, 0},
    [BmPdVerified] = {SHENG_BATTMGR_OP_BOARD_GET, 0x13, 0},
    [BmAuthentic] = {SHENG_BATTMGR_OP_BOARD_GET, 0x03, 1},
    [BmSlaveAuthentic] = {SHENG_BATTMGR_OP_BOARD_GET, 0x8b, 1},
    [BmInputSuspend] = {SHENG_BATTMGR_OP_BOARD_GET, 0x25, 0},
};
#define NO_CYCLE 0xff

static void put32(uint8_t *p, uint32_t v) {p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);}
static uint32_t le32(const uint8_t *p) {return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;}
static void header(uint8_t *out, uint32_t opcode)
{
    put32(out, SHENG_BATTMGR_OWNER);
    put32(out + 4, SHENG_BATTMGR_TYPE_REQUEST);
    put32(out + 8, opcode);
}

void sheng_battmgr_init(ShengBattmgr *b)
{
    for (unsigned i = 0; i < sizeof *b; ++i) ((uint8_t *)b)[i] = 0;
    b->cursor = NO_CYCLE;
    b->last_timeout = -1;
    b->keyboard_wanted = b->keyboard_acked = b->keyboard_in_flight = -1;
}

void sheng_battmgr_keyboard(ShengBattmgr *b, int attached)
{
    attached = attached != 0;
    if (b->keyboard_wanted == attached) return;
    b->keyboard_wanted = (int8_t)attached;
    b->keyboard_tries = 0;
    sheng_battmgr_refresh(b, 0);
}

uint32_t sheng_battmgr_enable_request(uint8_t out[SHENG_BATTMGR_ENABLE_BYTES])
{
    header(out, SHENG_BATTMGR_OP_REQUEST_NOTIFICATION);
    put32(out + 12, 0);    /* battery 0 */
    put32(out + 16, 0);    /* power state */
    put32(out + 20, 1);    /* low capacity notification threshold, percent */
    put32(out + 24, 100);  /* high */
    return SHENG_BATTMGR_ENABLE_BYTES;
}

static void skip_to_wanted(ShengBattmgr *b)
{
    while (b->cursor < BmFields && kFields[b->cursor].slow && !b->slow_due) b->cursor++;
}

static void advance(ShengBattmgr *b)
{
    b->in_flight = 0;
    b->cursor++;
    skip_to_wanted(b);
}

void sheng_battmgr_refresh(ShengBattmgr *b, int slow)
{
    if (b->cursor != NO_CYCLE) {if (slow || !b->refresh_wanted) b->refresh_wanted = 1 + (slow != 0); return;}
    b->keyboard_tries = 0;  /* periodic cycles retry an unacknowledged state, at most three sends per cycle */
    b->slow_due = slow || !(b->valid & (1u << BmFull));
    b->cursor = 0;
    b->in_flight = 0;
    skip_to_wanted(b);
}

uint32_t sheng_battmgr_next(ShengBattmgr *b, uint8_t out[SHENG_BATTMGR_REQUEST_BYTES])
{
    if (b->in_flight || b->keyboard_in_flight >= 0) return 0;
    if (b->keyboard_wanted >= 0 && b->keyboard_wanted != b->keyboard_acked && b->keyboard_tries < 3) {
        header(out, SHENG_BATTMGR_OP_BOARD_SET);
        put32(out + 12, 0);
        put32(out + 16, SHENG_BATTMGR_KEYBOARD_PLUGIN);
        put32(out + 20, (uint32_t)b->keyboard_wanted);
        b->keyboard_in_flight = b->keyboard_wanted;
        b->keyboard_acked = -1;  /* after a timeout the firmware may still have applied this write */
        b->keyboard_tries++;
        return SHENG_BATTMGR_REQUEST_BYTES;
    }
    if (b->cursor == NO_CYCLE || b->cursor >= BmFields) return 0;
    header(out, kFields[b->cursor].opcode);
    put32(out + 12, 0);
    put32(out + 16, kFields[b->cursor].property);
    put32(out + 20, 0);
    b->in_flight = 1;
    return SHENG_BATTMGR_REQUEST_BYTES;
}

static int valid_value(int field, int32_t value)
{
    switch (field) {
    case BmStatus: return value >= 0 && value <= 4;
    case BmPresent: case BmUsbOnline: case BmPdVerified: case BmInputSuspend:
    case BmAuthentic: case BmSlaveAuthentic: return value == 0 || value == 1;
    case BmCapacity: return value >= 0 && value <= 10000;
    case BmTemperature: return value >= -4000 && value <= 9000;
    case BmVoltage: return value > 0 && value <= 20000000;
    case BmCurrent: return value >= -30000000 && value <= 30000000;
    /* 边界用于识别无效遥测，不能用于设定电流或电压。 */
    case BmUsbVoltage: return value >= 0 && value <= 50000000;
    case BmUsbCurrent: case BmUsbMax: return value >= 0 && value <= 10000000;
    case BmUsbAdapter: case BmRealType: return value >= 0 && value <= 0xff;
    case BmPowerMax: return value >= 0 && value <= 240;
    case BmCharge: return value >= 0 && value <= 30000000;
    case BmFull: case BmDesign: return value > 0 && value <= 30000000;
    default: return value >= 0;
    }
}

void sheng_battmgr_supply_changed(ShengBattmgr *b, int slow)
{
    /* 连接变化可能发生在串行属性读取之间。丢弃本轮电源遥测，下一轮重采。 */
    if (b->cursor != NO_CYCLE) b->supply_changed = 1;
    sheng_battmgr_refresh(b, slow);
}

/* Ends the cycle when the cursor ran past the last field; starts the remembered one. Returns 1 when a cycle ended. */
static int finish(ShengBattmgr *b)
{
    if (b->cursor == NO_CYCLE || b->cursor < BmFields) return 0;
    b->cursor = NO_CYCLE;
    b->cycles_done++;
    b->supply_stale = b->supply_changed;
    b->supply_changed = 0;
    if (b->refresh_wanted) {
        const int slow = b->refresh_wanted == 2;
        b->refresh_wanted = 0;
        sheng_battmgr_refresh(b, slow);
    }
    return 1;
}

void sheng_battmgr_timeout(ShengBattmgr *b)
{
    if (b->keyboard_in_flight >= 0) {b->keyboard_in_flight = -1; b->keyboard_result = -60; b->timeouts++; return;}
    if (b->cursor == NO_CYCLE || !b->in_flight) return;
    b->timeouts++;
    b->last_timeout = b->cursor;
    b->valid &= ~(1u << b->cursor);
    advance(b);
    finish(b);
}

int sheng_battmgr_receive(ShengBattmgr *b, const uint8_t *data, uint32_t length)
{
    if (length < 12 || le32(data) != SHENG_BATTMGR_OWNER) {b->ignored++; return BmIgnored;}
    const uint32_t type = le32(data + 4), opcode = le32(data + 8);
    if (opcode == SHENG_BATTMGR_OP_NOTIFICATION) {
        if (length != 16) {b->ignored++; return BmIgnored;}
        b->notifications++;
        if (le32(data + 12) == SHENG_BATTMGR_OP_USB_GET) sheng_battmgr_supply_changed(b, 0);
        else sheng_battmgr_refresh(b, 0);
        return BmNotified;
    }
    if (type != SHENG_BATTMGR_TYPE_REQUEST) {b->ignored++; return BmIgnored;}
    if (opcode == SHENG_BATTMGR_OP_REQUEST_NOTIFICATION) {b->enabled = 1; return BmEnabled;}
    if (opcode == SHENG_BATTMGR_OP_BOARD_SET) {
        if (b->keyboard_in_flight < 0 || length < 24 || le32(data + 12) != SHENG_BATTMGR_KEYBOARD_PLUGIN) {
            b->ignored++; return BmIgnored;
        }
        b->keyboard_result = (int32_t)le32(data + 20);
        if (!b->keyboard_result) {
            b->keyboard_acked = b->keyboard_in_flight;
            b->keyboard_sets++;
            sheng_battmgr_refresh(b, 0);
        } else b->errors++;
        b->keyboard_in_flight = -1;
        return BmAnswer;
    }
    if (b->cursor == NO_CYCLE || b->cursor >= BmFields || !b->in_flight || length < 24) {b->ignored++; return BmIgnored;}
    const uint32_t property = le32(data + 12), value = le32(data + 16), result = le32(data + 20);
    if (opcode != kFields[b->cursor].opcode || property != kFields[b->cursor].property) {b->ignored++; return BmIgnored;}
    b->responses++;
    if (result || !valid_value(b->cursor, (int32_t)value)) {
        b->errors++;
        b->valid &= ~(1u << b->cursor);
    } else {
        b->value[b->cursor] = (int32_t)value;
        b->valid |= 1u << b->cursor;
    }
    advance(b);
    return finish(b) ? BmCycleDone : BmAnswer;
}

/* POWER_SUPPLY_USB_TYPE (unknown 0, SDP 1, DCP 2, CDP 3, ACA 4, C 5, PD 6, PD_DRP 7, PD_PPS 8) to the kIOPSFamilyCode values (the
 * USB family's error space, 0xe0004000 + n: host 0, dedicated charging port 4, downstream charging port 5, unknown 7, Type-C 9, PD 10). */
static uint32_t family(int type)
{
    switch (type) {
    case 1: return 0xe0004000u;
    case 2: return 0xe0004004u;
    case 3: return 0xe0004005u;
    case 5: return 0xe0004009u;
    case 6: case 7: case 8: return 0xe000400au;
    default: return 0xe0004007u;
    }
}

void sheng_battmgr_snapshot(const ShengBattmgr *b, ShengBatterySnapshot *s)
{
#define HAS(f) ((b->valid >> (f)) & 1u)
#define V(f) (b->value[(f)])
    *s = (ShengBatterySnapshot){0};
    s->present_known = HAS(BmPresent) || HAS(BmCapacity);
    s->present = HAS(BmPresent) ? V(BmPresent) == 1 : HAS(BmCapacity);
    s->external_known = !b->supply_stale && HAS(BmUsbOnline);
    s->status_known = !b->supply_stale && HAS(BmStatus) && V(BmStatus) != 0;
    s->external = s->external_known && V(BmUsbOnline) == 1;
    s->charge_known = HAS(BmCapacity);
    if (s->charge_known) s->percent = (V(BmCapacity) + 50) / 100;
    s->suspend_known = s->external && HAS(BmInputSuspend);
    s->input_suspended = s->suspend_known && V(BmInputSuspend) == 1;
    s->charging = s->external && s->status_known && V(BmStatus) == 1 && !s->input_suspended;
    s->fully_charged = s->external && s->status_known && V(BmStatus) == 4;
    s->voltage_known = HAS(BmVoltage);
    s->current_known = HAS(BmCurrent);
    if (s->voltage_known) s->voltage_mv = V(BmVoltage) / 1000;
    if (s->current_known) s->current_ma = -(V(BmCurrent) / 1000);
    s->temperature_valid = HAS(BmTemperature);
    if (s->temperature_valid) s->temperature = V(BmTemperature);
    s->raw_mah = HAS(BmCharge) ? V(BmCharge) / 1000 : 0;
    s->full_mah = HAS(BmFull) ? V(BmFull) / 1000 : 0;
    if (s->charge_known && s->percent >= 5 && s->raw_mah <= 10) {
        int gauge_mah = 0;
        if (HAS(BmGauge1Remaining) && V(BmGauge1Remaining) > 0) gauge_mah += V(BmGauge1Remaining) / 1000;
        if (HAS(BmGauge2Remaining) && V(BmGauge2Remaining) > 0) gauge_mah += V(BmGauge2Remaining) / 1000;
        if (gauge_mah > 10 && (s->full_mah <= 0 || gauge_mah <= s->full_mah + 500))
            s->raw_mah = gauge_mah;
        else if (s->full_mah > 0)
            s->raw_mah = (s->full_mah * s->percent + 50) / 100;
    }
    s->design_mah = HAS(BmDesign) ? V(BmDesign) / 1000 : 0;
    s->cycles = HAS(BmCycles) ? V(BmCycles) : 0;
    s->time_to_empty_min = HAS(BmTimeToEmpty) && V(BmTimeToEmpty) > 0 && V(BmTimeToEmpty) < 100 * 3600 ? V(BmTimeToEmpty) / 60 : -1;
    s->time_to_full_min = HAS(BmTimeToFull) && V(BmTimeToFull) > 0 && V(BmTimeToFull) < 100 * 3600 &&
                          (!s->charge_known || s->percent > 95 || V(BmTimeToFull) >= 180) ? V(BmTimeToFull) / 60 : -1;
    if (s->external) {
        const int type = HAS(BmRealType) && V(BmRealType) > 0 ? V(BmRealType) :
                         HAS(BmUsbAdapter) ? V(BmUsbAdapter) : 0;
        s->adapter_family = family(type);
        s->input_known = HAS(BmUsbVoltage) && V(BmUsbVoltage) > 0 && HAS(BmUsbCurrent);
        if (s->input_known) {
            s->input_mv = V(BmUsbVoltage) / 1000;
            s->input_ma = V(BmUsbCurrent) / 1000;
        }
        s->adapter_ma = HAS(BmUsbMax) ? V(BmUsbMax) / 1000 : 0;
        s->adapter_watts = HAS(BmPowerMax) ? V(BmPowerMax) : 0;
    }
#undef HAS
#undef V
}
