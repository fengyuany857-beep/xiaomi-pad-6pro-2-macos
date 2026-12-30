// SPDX-License-Identifier: BSD-2-Clause-Patent
// The battery as iOS reads it (boot argument battery=1, started by BatteryProbe.cpp; needs adsp=2): an IOPMPowerSource whose
// values come from the battery manager in the audio DSP over the PMIC GLINK channel (ShengBattmgr.c). powerd finds every IOPMPowerSource,
// reads CurrentCapacity/MaxCapacity, IsCharging, ExternalConnected, voltage, amperage and AdapterDetails and listens for the status change
// message updateStatus sends; the status bar, the lock screen's charging state and Settings > Battery follow from that.
//
// Design: everything runs on the service's work loop. The DSP thread's callbacks only copy a message into a small ring and signal an
// IOInterruptEventSource (no provider: a software event), so the DSP thread never waits for this driver. One request is in flight at a
// time; a 2 s timer gives up on an unanswered one. Battery notifications start a refresh at once, and a 60 s timer refreshes in any case
// (the fields that hardly change, every tenth time). 充电及 USB 输入电流由本机固件控制。
#include <IOKit/IOLib.h>
#include <IOKit/IOWorkLoop.h>
#include <IOKit/IOTimerEventSource.h>
#include <IOKit/IOInterruptEventSource.h>
#include <IOKit/IOPlatformExpert.h>
#include <IOKit/pwr_mgt/IOPM.h>
#include <IOKit/pwr_mgt/IOPMPowerSource.h>
#include <IOKit/pwr_mgt/RootDomain.h>
#include <libkern/c++/OSBoolean.h>
#include <libkern/c++/OSDictionary.h>
#include <libkern/c++/OSNumber.h>
#include <libkern/c++/OSSymbol.h>
#include <pexpert/pexpert.h>
#include <libkern/crypto/sha2.h>
#include <sys/random.h>
extern "C" {
#include "ShengAdsp.h"
#include "ShengBattmgr.h"
#include "ShengChargeAuth.h"
#include "LiuqinStatus.h"
}
#include "BatteryReserve.h"

extern "C" void qcom_dwc3_vbus(int) __attribute__((weak_import));
// The USB-C owner (32779) shares this channel: QcomDwc3 asks what is on the cable over UCSI.
extern "C" uint32_t qcom_ucsi_start(uint8_t *) __attribute__((weak_import));
extern "C" uint32_t qcom_ucsi_receive(const uint8_t *, uint32_t, uint8_t *) __attribute__((weak_import));
extern "C" uint32_t qcom_ucsi_tick(uint8_t *) __attribute__((weak_import));
extern "C" bool qcom_ucsi_polling(void) __attribute__((weak_import));
extern "C" uint32_t qcom_ucsi_request_data_host(uint8_t *) __attribute__((weak_import));
extern "C" int qcom_ucsi_data_host(void) __attribute__((weak_import));
extern "C" bool qcom_ucsi_connection(uint32_t *, uint32_t *) __attribute__((weak_import));
extern "C" ShengAdspChannel *sheng_adsp_channel(const char *, uint32_t, uint32_t, int, const ShengAdspClient *, void *) __attribute__((weak_import));
extern "C" int sheng_adsp_send(ShengAdspChannel *, const void *, uint32_t) __attribute__((weak_import));
// [0] stage (1 class up, 2 channel registered, 3 channel up, 4 published; negative: the step that failed), [1] percent, [2] mV,
// [3] mA, [4] temperature (raw), [5] flags (bit 0 present, 1 external, 2 charging, 3 full, 4 notifications enabled), [6] refresh
// cycles, [7] answers, [8] timeouts | errors << 16, [9] notifications, [10] USB type (raw), [11] full mAh, [12] design mAh,
// [13] cycles, [14] messages dropped (ring full) | ignored << 16, [15] send refusals
extern "C" {extern volatile int32_t native_battery_stats[16];}
// The raw readings behind the values: [0] capacity property (hundredths of a percent), [1] gauge 1 remaining, [2] gauge 1 full, [3] gauge 2
// remaining, [4] gauge 2 full, [5] temperature property, [6] current property (uA, discharge positive), [7] valid field bits, [8] the field
// the last timeout skipped (-1 none)
extern "C" {volatile int32_t native_battery_raw[10];}
// The charger as the firmware reports it (-1 no reading): [0] USB online, [1] USB type, [2] adapter type, [3] the board's adapter type,
// [4] input current limit mA, [5] the most the port offers mA, [6] USB mV, [7] USB mA, [8] battery status, [9] charge type, [10] thermal
// level, [11] charge current mA, [12] adapter watts, [13] bits: 0 cell 1 authenticated, 1 cell 2, 2 PD adapter authenticated, 3 input
// suspended (each with bit +8 set when read), [14–15] 保留旧诊断 ABI。
extern "C" {volatile int32_t native_charger_stats[16];}
extern "C" {volatile int32_t native_charger_auth_stats[32];}

namespace {
// The keyboard thread only writes atomics. This service and its event source live for the platform lifetime.
volatile int gKeyboardAttached = -1;
IOInterruptEventSource *volatile gKeyboardInbox;
volatile int gResumeSupply;
volatile int gWatched;   // someone looks at the power figures (sheng_battery_watch)
constexpr uint32_t kRequestMs = 2000, kRefreshMs = 60000, kSlowEvery = 10, kRing = 16, kMessage = 560;
constexpr uint64_t kWatchMs = 3000;
uint64_t chargeNowMs() {uint64_t ns; absolutetime_to_nanoseconds(mach_absolute_time(), &ns); return ns / 1000000;}
void chargeRandom(void *bytes, uint32_t count) {read_random(bytes, count);}
void chargeHmac(const uint8_t *key, uint32_t keyBytes, const uint8_t *message, uint32_t bytes, uint8_t digest[32]) {
    uint8_t pad[64], inner[32];
    SHA256_CTX sha;
    for (unsigned i = 0; i < sizeof pad; ++i) pad[i] = (i < keyBytes ? key[i] : 0) ^ 0x36;
    SHA256_Init(&sha); SHA256_Update(&sha, pad, sizeof pad); SHA256_Update(&sha, message, bytes); SHA256_Final(inner, &sha);
    for (unsigned i = 0; i < sizeof pad; ++i) pad[i] ^= 0x36 ^ 0x5c;
    SHA256_Init(&sha); SHA256_Update(&sha, pad, sizeof pad); SHA256_Update(&sha, inner, sizeof inner); SHA256_Final(digest, &sha);
    bzero(pad, sizeof pad); bzero(inner, sizeof inner); bzero(&sha, sizeof sha);
}
const ShengChargeCrypto kChargeCrypto = {chargeRandom, chargeHmac};
}

// powerd (27.3) reads the battery by pack and by bank: the pack's BatteryData, then that of its AppleSmartBatteryBank. Without them it
// writes eight errors at each change of the battery and at every fourth second. From yzddmr6/onepluspad-2pro-macos
// drivers/soc/power/PowerSource.cpp (c5dee36), after UniXNU-xiaomipad8pro's Sm8750Battery.cpp by Leo Zhang. Apple's own classes of these
// names are in a driver that this system does not have.
class AppleSmartBatteryPack : public IOService {
    OSDeclareDefaultStructors(AppleSmartBatteryPack)
};
class AppleSmartBatteryBank : public IOService {
    OSDeclareDefaultStructors(AppleSmartBatteryBank)
};

class ShengBattery : public IOPMPowerSource {
    OSDeclareDefaultStructors(ShengBattery)
    AppleSmartBatteryPack *pack = nullptr;
    AppleSmartBatteryBank *bank = nullptr;
    battery_reserve reserve = {};
    bool toldExternal = true, toldCritical = false;
    IOWorkLoop *loop = nullptr;
    IOTimerEventSource *request = nullptr, *refresh = nullptr;
    IOInterruptEventSource *inbox = nullptr;
    IOSimpleLock *ringLock = nullptr;
    struct {uint32_t length; uint8_t data[kMessage];} ring[kRing];
    uint32_t ringHead = 0, ringCount = 0;
    volatile uint32_t channelUp = 0, channelChanged = 0, channelLost = 0;
    bool wasUp = false, published = false;
    uint32_t refreshes = 0;
    uint64_t lastRefreshMs = 0;
    ShengBattmgr bm;
    ShengChargeAuth auth;
    bool chargeAuthEnabled = false;
    bool cableKnown = false, usbDisconnected = false;
    uint32_t cableGeneration = 0;
    IOTimerEventSource *authTimer = nullptr;
    ShengAdspChannel *channel = nullptr;
    IOTimerEventSource *ucsiTimer = nullptr;
    uint8_t ucsiOut[kMessage];
    // Diagnosis (boot argument ucsi-delay, seconds): the first UCSI command (PPM_RESET) waits this long after the channel came up, so the
    // charger rows before it show what the port was doing without the reset.
    uint32_t ucsiDelayMs = 0;
    bool ucsiPending = false;

    int bestChargerType(int fallback) const {
        const int real = ((bm.valid >> BmRealType) & 1) ? bm.value[BmRealType] : 0;
        const int adap = ((bm.valid >> BmUsbAdapter) & 1) ? bm.value[BmUsbAdapter] : 0;
        if (real == 8 || adap == 8) return 8;
        if (fallback == 6 || fallback == 7 || fallback == 8) return fallback;
        return real > 0 ? real : adap > 0 ? adap : fallback;
    }

    bool observeCable() {
        uint32_t generation = 0, status = 0;
        if (!qcom_ucsi_connection || !qcom_ucsi_connection(&generation, &status)) return false;
        const uint64_t now = chargeNowMs();
        if (!cableKnown || generation != cableGeneration) {
            cableKnown = true; cableGeneration = generation; usbDisconnected = false;
            sheng_charge_auth_reconnect(&auth, now);
            authTimer->cancelTimeout();
            sheng_battmgr_supply_changed(&bm, 1);
        }
        const int connected = ((status >> 19) & 1) && !usbDisconnected;
        const int pd_sink = ((status >> 16) & 7) == 3 && !((status >> 20) & 1);
        sheng_charge_auth_observe(&auth, connected, bestChargerType(pd_sink ? 6 : 5), now);
        return true;
    }

    void ucsiSend(uint32_t n) {
        if (n) sheng_adsp_send(channel, ucsiOut, n);
        if (qcom_ucsi_polling && qcom_ucsi_polling()) ucsiTimer->setTimeoutMS(20);
    }
    static void ucsiTick(OSObject *owner, IOTimerEventSource *) {
        ShengBattery *self = OSDynamicCast(ShengBattery, owner);
        if (self && self->wasUp && self->ucsiPending) {
            self->ucsiPending = false;
            if (qcom_ucsi_start) self->ucsiSend(qcom_ucsi_start(self->ucsiOut));
            return;
        }
        if (self && self->wasUp && qcom_ucsi_tick) self->ucsiSend(qcom_ucsi_tick(self->ucsiOut));
    }

    static void dspState(void *context, int up) {
        ShengBattery *self = static_cast<ShengBattery *>(context);
        if (!up) __atomic_store_n(&self->channelLost, 1u, __ATOMIC_RELEASE);
        __atomic_store_n(&self->channelUp, up ? 1u : 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&self->channelChanged, 1u, __ATOMIC_RELEASE);
        self->inbox->interruptOccurred(nullptr, nullptr, 0);
    }
    static void dspReceive(void *context, const uint8_t *data, uint32_t length) {
        ShengBattery *self = static_cast<ShengBattery *>(context);
        IOSimpleLockLock(self->ringLock);
        if (self->ringCount < kRing && length <= kMessage) {
            auto &slot = self->ring[(self->ringHead + self->ringCount) % kRing];
            memcpy(slot.data, data, length);
            slot.length = length;
            self->ringCount++;
        } else {
            native_battery_stats[14] = native_battery_stats[14] + 1;
        }
        IOSimpleLockUnlock(self->ringLock);
        self->inbox->interruptOccurred(nullptr, nullptr, 0);
    }

    void pump() {
        if (!wasUp) return;
        if (auth.pending || bm.in_flight || bm.keyboard_in_flight >= 0) return;
        uint8_t out[SHENG_CHARGE_REQUEST_BYTES];
        uint32_t n = sheng_battmgr_next(&bm, out);
        if (!n) {
            if (auth.state == ChargeHostRole) {
                auth.host_ready = qcom_ucsi_data_host ? qcom_ucsi_data_host() : -95;
                if (!auth.host_ready && qcom_ucsi_request_data_host) ucsiSend(qcom_ucsi_request_data_host(ucsiOut));
            }
            n = sheng_charge_auth_next(&auth, chargeNowMs(), out);
        }
        if (!n) {
            const uint32_t delay = sheng_charge_auth_wait_ms(&auth, chargeNowMs());
            if (delay) authTimer->setTimeoutMS(delay);
            return;
        }
        if (sheng_adsp_send(channel, out, n)) native_battery_stats[15] = native_battery_stats[15] + 1;  // the timer skips the field
        request->setTimeoutMS(kRequestMs);
    }
    void number(const char *key, int64_t value) {
        const OSSymbol *symbol = OSSymbol::withCString(key);
        OSNumber *n = OSNumber::withNumber((unsigned long long)value, 32);
        if (symbol && n) setPSProperty(symbol, n);
        OSSafeReleaseNULL(n); OSSafeReleaseNULL(symbol);
    }
    void flag(const char *key, bool value) {
        const OSSymbol *symbol = OSSymbol::withCString(key);
        if (symbol) setPSProperty(symbol, value ? kOSBooleanTrue : kOSBooleanFalse);
        OSSafeReleaseNULL(symbol);
    }
    // 输入、电池净功率和估算功耗分别发布。双电荷泵快充时优先合成 BQ2597X 总线输入。缺失的样本不写进字典。
    void telemetry(const ShengBatterySnapshot &s) {
        const bool battery = !bm.supply_stale && s.voltage_known && s.current_known;
        int input_known = s.input_known, input_mv = s.input_mv, input_ma = s.input_ma;
        int pump_mv = 0, pump_ma = 0;
        if (s.external && sheng_charge_auth_pump_input(&auth, &pump_mv, &pump_ma)) {
            const int64_t usb_mw = input_known ? ((int64_t)input_mv * input_ma) / 1000 : 0;
            const int64_t pump_mw = ((int64_t)pump_mv * pump_ma) / 1000;
            if (!input_known || pump_mw > usb_mw) {
                input_known = 1;
                input_mv = pump_mv;
                input_ma = pump_ma;
            }
        }
        const lq_power p = lq_power_flow(s.external, input_mv, input_ma, s.voltage_mv, s.current_ma);
        const bool load = s.external_known && battery && (!s.external || input_known) && p.in_mw >= p.battery_mw;
        const struct {const char *key; bool known; int64_t value;} rows[] = {
            {"SystemVoltageIn", input_known != 0, input_mv}, {"SystemCurrentIn", input_known != 0, input_ma},
            {"SystemPowerIn", input_known != 0, p.in_mw}, {"BatteryPower", battery, p.battery_mw},
            {"SystemLoad", load, p.load_mw}};
        OSDictionary *values = OSDictionary::withCapacity(5);
        const OSSymbol *key = OSSymbol::withCString("PowerTelemetryData");
        if (values) for (const auto &row : rows) {
            if (!row.known) continue;
            OSNumber *n = OSNumber::withNumber((unsigned long long)row.value, 64);
            if (n) {values->setObject(row.key, n); n->release();}
        }
        if (values && key) setPSProperty(key, values);
        OSSafeReleaseNULL(values); OSSafeReleaseNULL(key);
    }
    // What powerd keeps of a pack's health, under one name for the one pack there is: the firmware tells no serial number.
    void packData(const ShengBatterySnapshot &s) {
        const struct {const char *key; bool known; int64_t value;} rows[] = {
            {"Temperature", s.temperature_valid != 0, s.temperature}, {"VirtualTemperature", s.temperature_valid != 0, s.temperature},
            {"Voltage", s.voltage_known != 0, s.voltage_mv}, {"StateOfCharge", s.charge_known != 0, s.percent}, {"DesignCapacity", s.design_mah > 0, s.design_mah},
            {"FullChargeCapacity", s.full_mah > 0, s.full_mah}, {"MaxCapacity", s.full_mah > 0, s.full_mah},
            {"NominalChargeCapacity", s.full_mah > 0, s.full_mah}, {"AppleRawMaxCapacity", s.full_mah > 0, s.full_mah},
            {"RemainingCapacity", s.raw_mah > 0, s.raw_mah}, {"AppleRawCurrentCapacity", s.raw_mah > 0, s.raw_mah},
            {"AverageCurrent", s.current_known != 0, s.current_ma}, {"InstantAmperage", s.current_known != 0, s.current_ma},
            {"FullyCharged", s.status_known && s.external_known, s.fully_charged},
            {"CycleCount", s.cycles > 0, s.cycles}};
        OSDictionary *data = OSDictionary::withCapacity(16);
        OSString *serial = OSString::withCString("LIUQIN-BATTERY-BUILTIN");   // 22 letters: no manufacture date is read out of it
        if (data && serial) {
            data->setObject("Serial", serial);
            for (const auto &row : rows) {
                OSNumber *n = row.known ? OSNumber::withNumber((unsigned long long)row.value, 64) : nullptr;
                if (n) {data->setObject(row.key, n); n->release();}
            }
            const OSSymbol *key = OSSymbol::withCString("Serial");
            if (key) setPSProperty(key, serial);
            OSSafeReleaseNULL(key);
            if (pack) {
                pack->setProperty("BatteryData", data);
                bank->setProperty("BatteryData", data);
            } else if (s.design_mah > 0 && s.full_mah > 0 && s.cycles > 0) {
                AppleSmartBatteryPack *newPack = OSTypeAlloc(AppleSmartBatteryPack);
                AppleSmartBatteryBank *newBank = OSTypeAlloc(AppleSmartBatteryBank);
                if (newPack && newPack->init() && newBank && newBank->init() && newPack->setProperty("ID", 0ull, 32) &&
                    newPack->setProperty("BankCount", 1ull, 32) && newPack->setProperty("BatteryData", data) &&
                    newBank->setProperty("ID", 0ull, 32) && newBank->setProperty("BatteryData", data) && newBank->attach(newPack) &&
                    newPack->attach(this)) {
                    pack = newPack;
                    bank = newBank;
                    pack->registerService(kIOServiceSynchronous);
                    bank->registerService(kIOServiceSynchronous);
                } else {
                    OSSafeReleaseNULL(newBank);
                    OSSafeReleaseNULL(newPack);
                }
            }
        }
        OSSafeReleaseNULL(serial);
        OSSafeReleaseNULL(data);
        // 固件暂停位与 macOS 原因码使用不同协议。只有明确在充电或已充满时发布无故障。
        OSDictionary *charger = OSDictionary::withCapacity(1);
        OSNumber *none = OSNumber::withNumber(0ull, 64);
        const OSSymbol *key = OSSymbol::withCString("ChargerData");
        if (charger && key) {
            if (none && (s.charging || s.fully_charged)) charger->setObject("NotChargingReason", none);
            setPSProperty(key, charger);
        }
        OSSafeReleaseNULL(key); OSSafeReleaseNULL(none); OSSafeReleaseNULL(charger);
    }
    void recordRaw() {
        static const int fields[8] = {BmCapacity, BmGauge1Remaining, BmGauge1Full, BmGauge2Remaining, BmGauge2Full, BmTemperature, BmCurrent, -1};
        for (unsigned i = 0; i < 7; ++i) native_battery_raw[i] = (bm.valid >> fields[i]) & 1 ? bm.value[fields[i]] : -999999;
        native_battery_raw[7] = (int32_t)bm.valid;
        native_battery_raw[8] = bm.last_timeout;
        static const int charger[13] = {BmUsbOnline, BmUsbType, BmUsbAdapter, BmRealType, BmUsbLimit, BmUsbMax, BmUsbVoltage, BmUsbCurrent,
                                        BmStatus, BmChargeType, BmThermalLevel, BmChargeCurrent, BmPowerMax};
        static const int milli[13] = {0, 0, 0, 0, 1, 1, 1, 1, 0, 0, 0, 1, 0};
        if (qcom_dwc3_vbus && !bm.supply_stale && (bm.valid >> BmUsbOnline) & 1) qcom_dwc3_vbus(bm.value[BmUsbOnline]);
        for (unsigned i = 0; i < 13; ++i)
            native_charger_stats[i] = (bm.valid >> charger[i]) & 1 ? (milli[i] ? bm.value[charger[i]] / 1000 : bm.value[charger[i]]) : -1;
        static const int bits[4] = {BmAuthentic, BmSlaveAuthentic, BmPdVerified, BmInputSuspend};
        int32_t flags = 0;
        for (unsigned i = 0; i < 4; ++i)
            if ((bm.valid >> bits[i]) & 1) flags |= (bm.value[bits[i]] != 0) << i | 1 << (i + 8);
        native_charger_stats[13] = flags;
        native_charger_stats[14] = 0;
        native_charger_stats[15] = 0;
        native_battery_raw[9] = bm.supply_stale;
    }
    void publish() {
        ShengBatterySnapshot s;
        sheng_battmgr_snapshot(&bm, &s);
        if (s.present_known) setBatteryInstalled(s.present);
        const battery_state state = {s.external != 0, s.charging != 0, s.fully_charged != 0, s.percent, s.voltage_mv, s.current_ma,
                                     s.time_to_empty_min, s.time_to_full_min};
        const bool known = s.present && s.charge_known && s.external_known && s.voltage_known &&
                           (!s.external || s.current_known);
        battery_view view = {s.external && !reserve.drawn, s.charging && !s.fully_charged && s.current_ma > 0,
                             false, false, BATTERY_UNKNOWN_MIN};
        if (known) view = battery_reserve_next(&reserve, &state, chargeNowMs());
        if (s.external_known) {
            setExternalConnected(view.external);
            flag("AppleRawExternalConnected", s.external);
            setExternalChargeCapable(s.external && !s.input_suspended);
        }
        setIsCharging(view.charging);
        if (known) {
            setAtWarnLevel(view.warn);
            setAtCriticalLevel(view.critical);
        }
        flag("LiuqinBatterySOCValid", s.charge_known);
        flag("LiuqinBatteryElectricalValid", s.voltage_known && s.current_known && !bm.supply_stale);
        flag("LiuqinBatteryTemperatureValid", s.temperature_valid);
        flag("LiuqinBatteryExternalValid", s.external_known);
        flag("LiuqinBatteryChargingValid", s.external_known && (!s.external || (s.status_known && s.current_known)));
#ifdef LIUQIN_POWER_REVISION
        setProperty("LiuqinPowerRevision", LIUQIN_POWER_REVISION);
        setProperty("LiuqinBattmgrRevision", sheng_battmgr_revision());
        setProperty("LiuqinChargeAuthRevision", sheng_charge_auth_revision());
#endif
        if (s.charge_known) setCurrentCapacity((unsigned)s.percent);
        setMaxCapacity(100);
        if (s.voltage_known) setVoltage((unsigned)s.voltage_mv);
        if (s.current_known) setAmperage(s.current_ma);
        if (s.cycles > 0) setCycleCount((unsigned)s.cycles);
        setTimeRemaining(view.remaining_min);
        if (s.external_known && s.status_known) flag("FullyCharged", s.fully_charged);
        if (s.current_known) number("InstantAmperage", s.current_ma);
        if (s.temperature_valid) number("Temperature", s.temperature);
        if (s.raw_mah > 0) number("AppleRawCurrentCapacity", s.raw_mah);
        if (s.full_mah > 0) {number("AppleRawMaxCapacity", s.full_mah); number("NominalChargeCapacity", s.full_mah);}
        if (s.design_mah > 0) number("DesignCapacity", s.design_mah);
        OSDictionary *adapter = OSDictionary::withCapacity(5);
        if (adapter) {
            OSNumber *family = OSNumber::withNumber(s.adapter_family, 32);
            if (family) {adapter->setObject(kIOPMPSAdapterDetailsFamilyKey, family); family->release();}
            if (s.external) {
                const struct {const char *key; int value;} rows[] = {
                    {kIOPMPSAdapterDetailsWattsKey, s.adapter_watts}, {kIOPMPSAdapterDetailsAmperageKey, s.adapter_ma}};
                for (const auto &row : rows) {
                    OSNumber *n = row.value > 0 ? OSNumber::withNumber((unsigned)row.value, 32) : nullptr;
                    if (n) {adapter->setObject(row.key, n); n->release();}
                }
            }
            const OSSymbol *key = OSSymbol::withCString(kIOPMPSAdapterDetailsKey);
            if (key) setPSProperty(key, adapter);
            OSSafeReleaseNULL(key);
            adapter->release();
        }
        telemetry(s);
        native_battery_stats[1] = s.percent; native_battery_stats[2] = s.voltage_mv; native_battery_stats[3] = s.current_ma;
        native_battery_stats[4] = s.temperature;
        native_battery_stats[5] = s.present | s.external << 1 | s.charging << 2 | s.fully_charged << 3 | bm.enabled << 4;
        native_battery_stats[10] = (bm.valid >> BmUsbType) & 1 ? bm.value[BmUsbType] : -1;
        native_battery_stats[11] = s.full_mah; native_battery_stats[12] = s.design_mah; native_battery_stats[13] = s.cycles;
        recordRaw();
        if (!published && !s.charge_known) return;  // no charge reading yet: 0 % would read as an empty battery
        if (!published) {
            // The properties are in place before anyone finds the service.
            published = true;
            registerService();
            native_battery_stats[0] = 4;
        }
        packData(s);
        updateStatus();
        if (known && (view.external != toldExternal || view.critical != toldCritical))
            IOLog("liuqin battery: %d %%, %d mA, %d mV: %s%s\n", s.percent, s.current_ma, s.voltage_mv,
                  view.external ? "external power" : s.external ? "on the battery, the source does not carry the load" : "on the battery",
                  view.critical ? ", critical: emergency sleep" : "");
        if (known) {toldExternal = view.external; toldCritical = view.critical;}
        // As Apple's driver does each time it reads the battery at the critical level: the root domain drops the repeats.
        if (view.critical)
            if (IOPMrootDomain *root = getPMRootDomain()) root->receivePowerNotification(kIOPMPowerEmergency);
    }
    void counters() {
        native_battery_stats[6] = (int32_t)bm.cycles_done;
        native_battery_stats[7] = (int32_t)bm.responses;
        native_battery_stats[8] = (int32_t)(bm.timeouts | bm.errors << 16);
        native_battery_stats[9] = (int32_t)bm.notifications;
        native_battery_stats[14] = (native_battery_stats[14] & 0xffff) | (int32_t)(bm.ignored << 16);
        native_charger_auth_stats[0] = (int32_t)auth.state;
        native_charger_auth_stats[1] = (int32_t)auth.generation;
        native_charger_auth_stats[2] = auth.result; native_charger_auth_stats[3] = auth.last_result;
        native_charger_auth_stats[4] = (int32_t)auth.gauge_verified; native_charger_auth_stats[5] = (int32_t)auth.adapter_verified;
        native_charger_auth_stats[6] = auth.pending ? (int32_t)(auth.opcode | auth.property << 8) : 0;
        native_charger_auth_stats[7] = (int32_t)auth.reads; native_charger_auth_stats[8] = (int32_t)auth.writes;
        native_charger_auth_stats[9] = (int32_t)auth.errors; native_charger_auth_stats[10] = (int32_t)auth.timeouts;
        native_charger_auth_stats[11] = (int32_t)auth.retries; native_charger_auth_stats[12] = auth.host_ready;
        native_charger_auth_stats[13] = (int32_t)auth.diagnostic_valid;
        for (unsigned i = 0; i < ChargeDiagnosticCount; ++i)
            native_charger_auth_stats[14+i] = (auth.diagnostic_valid >> i) & 1 ? auth.diagnostic[i] : -1;
    }
    void handle(int result) {
        if (result == BmCycleDone) {
            publish();
            if (!observeCable() && !bm.supply_stale && (bm.valid >> BmUsbOnline) & 1) {
                const int type = ((bm.valid >> BmRealType) & 1) && bm.value[BmRealType] ? bm.value[BmRealType] :
                                 ((bm.valid >> BmUsbAdapter) & 1) ? bm.value[BmUsbAdapter] : 0;
                sheng_charge_auth_observe(&auth, bm.value[BmUsbOnline], type, chargeNowMs());
            }
        }
        pump();
        counters();
    }

    static void inboxAction(OSObject *owner, IOInterruptEventSource *, int) {
        ShengBattery *self = OSDynamicCast(ShengBattery, owner);
        if (!self || !self->channel) return;
        if (__atomic_exchange_n(&self->channelChanged, 0u, __ATOMIC_ACQ_REL)) {
            const bool up = __atomic_load_n(&self->channelUp, __ATOMIC_ACQUIRE) != 0;
            // A down/up pair may coalesce into one event. Remember the loss so the latest cover state is always replayed.
            if (__atomic_exchange_n(&self->channelLost, 0u, __ATOMIC_ACQ_REL)) {
                self->request->cancelTimeout();
                self->authTimer->cancelTimeout();
                sheng_battmgr_init(&self->bm);
                sheng_charge_auth_init(&self->auth, self->chargeAuthEnabled ? &kChargeCrypto : nullptr);
                self->cableKnown = self->usbDisconnected = false;
                self->ucsiTimer->cancelTimeout();
                self->ucsiPending = false;
                if (self->published) self->publish();
                self->wasUp = false;
            }
            const bool before = self->wasUp;
            self->wasUp = up;
            if (up && !before) {
                const int attached = __atomic_load_n(&gKeyboardAttached, __ATOMIC_ACQUIRE);
                if (attached >= 0) sheng_battmgr_keyboard(&self->bm, attached);
                native_battery_stats[0] = self->published ? 4 : 3;
                uint8_t enable[SHENG_BATTMGR_ENABLE_BYTES];
                sheng_adsp_send(self->channel, enable, sheng_battmgr_enable_request(enable));
                if (qcom_ucsi_start && self->ucsiDelayMs) {self->ucsiPending = true; self->ucsiTimer->setTimeoutMS(self->ucsiDelayMs);}
                else if (qcom_ucsi_start) self->ucsiSend(qcom_ucsi_start(self->ucsiOut));
                sheng_charge_auth_start_boot(&self->auth, chargeNowMs());
                sheng_battmgr_refresh(&self->bm, 1);
                self->pump();
                self->refresh->setTimeoutMS(kRefreshMs);
            }
        }
        const int attached = __atomic_load_n(&gKeyboardAttached, __ATOMIC_ACQUIRE);
        if (self->wasUp && attached >= 0) {
            sheng_battmgr_keyboard(&self->bm, attached);
            self->pump();
        }
        // A charger may have changed while the work loop was stopped. Queue a
        // full refresh behind any current request without resetting authentication.
        const bool resumed = __atomic_exchange_n(&gResumeSupply, 0, __ATOMIC_ACQ_REL);
        const bool watched = __atomic_exchange_n(&gWatched, 0, __ATOMIC_ACQ_REL);
        if (self->wasUp && (resumed || (watched && chargeNowMs() - self->lastRefreshMs >= kWatchMs))) {
            self->lastRefreshMs = chargeNowMs();
            sheng_battmgr_refresh(&self->bm, resumed ? 1 : 0);
            self->pump();
        }
        for (;;) {
            uint8_t data[kMessage];
            uint32_t length = 0;
            IOSimpleLockLock(self->ringLock);
            if (self->ringCount) {
                auto &slot = self->ring[self->ringHead];
                length = slot.length;
                memcpy(data, slot.data, length);
                self->ringHead = (self->ringHead + 1) % kRing;
                self->ringCount--;
            }
            IOSimpleLockUnlock(self->ringLock);
            if (!length) break;
            if (!self->wasUp) continue;
            if (qcom_ucsi_receive && length >= 4 && (data[0] | data[1] << 8 | data[2] << 16 | (uint32_t)data[3] << 24) == 32779u) {
                self->ucsiSend(qcom_ucsi_receive(data, length, self->ucsiOut));
                self->observeCable();
                self->pump();
                continue;
            }
            if (sheng_charge_auth_receive(&self->auth, data, length, chargeNowMs())) {
                self->request->cancelTimeout();
                if (self->auth.state == ChargeDiagnostics && !self->auth.diagnostic_cursor)
                    sheng_battmgr_refresh(&self->bm, 1);
                self->handle(BmAnswer);
                continue;
            }
            const bool onlineReply = self->bm.in_flight && self->bm.cursor == BmUsbOnline;
            const int result = sheng_battmgr_receive(&self->bm, data, length);
            if (onlineReply && (result == BmAnswer || result == BmCycleDone) && (self->bm.valid >> BmUsbOnline) & 1) {
                self->usbDisconnected = self->bm.value[BmUsbOnline] == 0;
                if (self->usbDisconnected) {
                    sheng_charge_auth_observe(&self->auth, 0, 0, chargeNowMs());
                    self->authTimer->cancelTimeout();
                }
            }
            if (result == BmAnswer || result == BmCycleDone) self->request->cancelTimeout();
            self->handle(result);
        }
    }
    static void requestAction(OSObject *owner, IOTimerEventSource *) {
        ShengBattery *self = OSDynamicCast(ShengBattery, owner);
        if (!self || !self->wasUp) return;
        if (self->auth.pending) {
            sheng_charge_auth_timeout(&self->auth, chargeNowMs()); self->handle(BmAnswer); return;
        }
        const uint32_t before = self->bm.cycles_done;
        sheng_battmgr_timeout(&self->bm);
        self->handle(self->bm.cycles_done != before ? BmCycleDone : BmAnswer);
    }
    static void refreshAction(OSObject *owner, IOTimerEventSource *sender) {
        ShengBattery *self = OSDynamicCast(ShengBattery, owner);
        if (!self || !self->wasUp) return;
        sheng_battmgr_refresh(&self->bm, ++self->refreshes % kSlowEvery == 0);
        self->handle(BmAnswer);
        sender->setTimeoutMS(kRefreshMs);
    }
    static void authAction(OSObject *owner, IOTimerEventSource *) {
        ShengBattery *self = OSDynamicCast(ShengBattery, owner);
        if (self && self->wasUp) self->handle(BmAnswer);
    }

public:
    bool startBattery() {
        sheng_battmgr_init(&bm);
        // liuqin enables dual-cell + Xiaomi MiPPS / standard PPS charge auth with charge-auth=1 in board.toml.
        uint32_t authentication = 0;
        PE_parse_boot_argn("charge-auth", &authentication, sizeof authentication);
        chargeAuthEnabled = authentication != 0;
        sheng_charge_auth_init(&auth, chargeAuthEnabled ? &kChargeCrypto : nullptr);
        uint32_t delay = 0;
        if (PE_parse_boot_argn("ucsi-delay", &delay, sizeof delay)) ucsiDelayMs = delay > 600 ? 600000u : delay * 1000u;
        loop = IOWorkLoop::workLoop();
        ringLock = IOSimpleLockAlloc();
        inbox = IOInterruptEventSource::interruptEventSource(this, &ShengBattery::inboxAction);
        request = IOTimerEventSource::timerEventSource(this, &ShengBattery::requestAction);
        refresh = IOTimerEventSource::timerEventSource(this, &ShengBattery::refreshAction);
        ucsiTimer = IOTimerEventSource::timerEventSource(this, &ShengBattery::ucsiTick);
        authTimer = IOTimerEventSource::timerEventSource(this, &ShengBattery::authAction);
        if (!loop || !ringLock || !inbox || !request || !refresh || !ucsiTimer || !authTimer || loop->addEventSource(inbox) != kIOReturnSuccess ||
            loop->addEventSource(request) != kIOReturnSuccess || loop->addEventSource(refresh) != kIOReturnSuccess ||
            loop->addEventSource(ucsiTimer) != kIOReturnSuccess || loop->addEventSource(authTimer) != kIOReturnSuccess)
            return false;
        native_battery_stats[0] = 1;
        const ShengAdspClient client = {&ShengBattery::dspState, &ShengBattery::dspReceive};
        channel = sheng_adsp_channel ? sheng_adsp_channel("PMIC_RTR_ADSP_APPS", 1024, 4, 0, &client, this) : nullptr;
        if (!channel) return false;
        native_battery_stats[0] = 2;
        __atomic_store_n(&gKeyboardInbox, inbox, __ATOMIC_RELEASE);
        inbox->interruptOccurred(nullptr, nullptr, 0);  // replay a cover state received before this service started
        return true;
    }
};
OSDefineMetaClassAndStructors(ShengBattery, IOPMPowerSource)
OSDefineMetaClassAndStructors(AppleSmartBatteryPack, IOService)
OSDefineMetaClassAndStructors(AppleSmartBatteryBank, IOService)

// The readings are a minute old at most. While someone looks (LiuqinStatus.cpp calls this with each look), they are at most three seconds
// old: a refresh is asked for here and done on the work loop.
extern "C" void sheng_battery_watch(void) {
    IOInterruptEventSource *inbox = __atomic_load_n(&gKeyboardInbox, __ATOMIC_ACQUIRE);
    if (!inbox || __atomic_exchange_n(&gWatched, 1, __ATOMIC_ACQ_REL)) return;
    inbox->interruptOccurred(nullptr, nullptr, 0);
}

extern "C" void liuqin_battery_after_sleep(void) {
    IOInterruptEventSource *inbox = __atomic_load_n(&gKeyboardInbox, __ATOMIC_ACQUIRE);
    if (inbox && !__atomic_exchange_n(&gResumeSupply, 1, __ATOMIC_ACQ_REL))
        inbox->interruptOccurred(nullptr, nullptr, 0);
}

// Called by BatteryProbe.cpp once this file's classes are registered.
extern "C" void sheng_battery_start(void) {
    ShengBattery *battery = OSTypeAlloc(ShengBattery);
    if (!battery || !battery->init() || !battery->attach(IOService::getPlatform())) {
        if (battery) battery->release();
        native_battery_stats[0] = -1;
        return;
    }
    if (!battery->startBattery()) {
        native_battery_stats[0] = native_battery_stats[0] > 0 ? -native_battery_stats[0] - 1 : -1;
        battery->detach(IOService::getPlatform());
        battery->release();
        return;
    }
    battery->release();  // the platform's attachment keeps it
}

// Nonblocking handoff; PMIC requests stay on the battery work loop and share its one-request queue.
extern "C" void sheng_battery_keyboard_attached(int attached) {
    __atomic_store_n(&gKeyboardAttached, attached ? 1 : 0, __ATOMIC_RELEASE);
    IOInterruptEventSource *event = __atomic_load_n(&gKeyboardInbox, __ATOMIC_ACQUIRE);
    if (event) event->interruptOccurred(nullptr, nullptr, 0);
}
