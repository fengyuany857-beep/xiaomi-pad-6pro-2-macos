// SPDX-License-Identifier: BSD-2-Clause-Patent
// The arithmetic of LiuqinStatus.cpp and of the battery's PowerTelemetryData, apart from the kernel (scripts/check-status.py).
#ifndef LIUQIN_STATUS_H
#define LIUQIN_STATUS_H
#ifndef LIUQIN_STATUS_TYPES
#include <stdint.h>
#endif

// What flows through the tablet, in mW. A zero is a reading only when its validity bit is set.
struct lq_power {int64_t in_mw, battery_mw, load_mw; int input_valid, battery_valid, load_valid;};
static inline struct lq_power lq_power_flow(int external_known, int external, int usb_valid, int usb_mv, int usb_ma,
                                           int battery_valid, int battery_mv, int battery_ma) {
    struct lq_power p = {0, 0, 0, 0, 0, 0};
    p.battery_valid = battery_valid && battery_mv > 0;
    if (p.battery_valid) p.battery_mw = (int64_t)battery_mv * battery_ma / 1000;
    if (!external_known) return p;
    if (!external) p.input_valid = 1;   // confirmed unplugged, not a stale port reading
    else if (usb_valid && usb_mv > 0 && usb_ma >= 0) {
        p.in_mw = (int64_t)usb_mv * usb_ma / 1000;
        // A zero while charging, or less input than the cells take, is not a usable input sample.
        p.input_valid = (usb_ma > 0 || p.battery_valid) && (!p.battery_valid || p.in_mw >= p.battery_mw);
    }
    if (p.input_valid && p.battery_valid && p.in_mw >= p.battery_mw) {
        p.load_mw = p.in_mw - p.battery_mw;
        p.load_valid = 1;
    }
    return p;
}

// A coherent read of the two pump input currents followed by their bus voltage.
// The result is an estimate of pump input, separate from USB and system load.
enum { LQ_PUMP_SAMPLE_WINDOW_MS = 2000, LQ_PUMP_MAX_AGE_MS = 15000 };
struct lq_pump_sample {
    uint64_t start_ms, sampled_ms;
    int first_ma, second_ma, next;
    int64_t power_mw;
};

static inline void lq_pump_read(struct lq_pump_sample *s, int field, int value, uint64_t now) {
    if (field == 0) {
        s->start_ms = now;
        s->next = 0;
    }
    const int in_range = field < 2 ? value >= 0 && value < 10000 : value >= 4000 && value <= 22000;
    if (field != s->next || !in_range || now < s->start_ms || now - s->start_ms > LQ_PUMP_SAMPLE_WINDOW_MS) {
        s->next = -1;
        s->power_mw = 0;
        return;
    }
    if (field == 0) s->first_ma = value;
    if (field == 1) s->second_ma = value;
    if (field == 2) {
        const int running = s->first_ma >= 200 || s->second_ma >= 200;
        s->power_mw = running ? (int64_t)value * (s->first_ma + s->second_ma) / 1000 : 0;
        s->sampled_ms = s->start_ms;  // age from the oldest value
    }
    ++s->next;
}

static inline int64_t lq_pump_power(const struct lq_pump_sample *s, int online, uint64_t now) {
    return online && now >= s->sampled_ms && now - s->sampled_ms < LQ_PUMP_MAX_AGE_MS ? s->power_mw : 0;
}

// The mean clock of a time: two readings of a sum of MHz x ns and of the ns it covers. 0 when no time passed between them.
static inline uint32_t lq_mean_mhz(uint64_t sum_before, uint64_t sum_now, uint64_t ns_before, uint64_t ns_now) {
    return ns_now > ns_before && sum_now >= sum_before ? (uint32_t)((sum_now - sum_before) / (ns_now - ns_before)) : 0;
}

// Where the next restart goes, as asked for by name: 0 as usual, 1 the bootloader (fastboot), 2 the installer, which looks for a new
// version; -1 not a name this board knows.
static inline int lq_restart_target(const char *name) {
    static const char *const names[3] = {"none", "fastboot", "update"};
    for (int i = 0; name && i < 3; ++i) {
        const char *a = name, *b = names[i];
        while (*a && *a == *b) {++a; ++b;}
        if (*a == *b) return i;
    }
    return -1;
}
#endif
