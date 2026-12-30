// Host test of QcomUcsi.h aligned 1:1 with SharkyWoA/QcomAudio qcom_battmgr_mipps.c.
// Build: clang++ -std=c++17 -Wall -Wextra -Werror -fsanitize=address,undefined -I.. ucsi_host.cpp && ./a.out
#include "QcomUcsi.h"
#include <assert.h>
#include <stdio.h>
#include <vector>

struct Ppm {
    uint32_t buffer = 48;
    uint32_t version = 0x0110;
    uint16_t features = 0;
    uint8_t num_connectors = 1;
    uint32_t cci = 0;
    uint32_t status = 0;
    uint32_t conn_cap = 0x00000007u;
    uint64_t last = 0;
    uint64_t ntfy_enabled = 0;
    std::vector<uint64_t> log;
    bool enabled = false;
    bool rejectRole = false;
    bool busyOnce = false;
    int busyRole = 0;           // how many reads say BUSY before the swap is done; -1 for good
    uint16_t error = 0;
    bool strictAckViolation = false;
    bool ccPending = false;
    uint32_t pending = 0;
    uint8_t msg_in[16] = {};

    void write(uint64_t c) {
        last = c;
        log.push_back(c);
        const uint8_t cmd = (uint8_t)(c & 0xffu);
        if (cmd == 0x04) {
            // Strict UCSI 6.5.4: ACK_CC (bit 17) and ACK_CI (bit 16) MUST NOT both be set.
            if ((c & (1ull << 16)) && (c & (1ull << 17))) strictAckViolation = true;
            cci = kUcsiCciAckComplete;
            if (c & (1ull << 17)) ccPending = false;
            if (c & (1ull << 16)) { pending = 0; status &= ~(1u << 14); }
            cci |= pending;
            return;
        }
        if (cmd == 0x01) {
            cci = kUcsiCciResetComplete;
            pending = 0;
            ccPending = false;
            memset(msg_in, 0, sizeof msg_in);
            return;
        }
        if (cmd == 0x02) {
            cci = kUcsiCciCancelComplete;
            ccPending = true;
            busyOnce = false;
            return;
        }
        if (busyOnce && cmd != 0x05) {
            busyOnce = false;
            cci = kUcsiCciBusy;
            return;
        }
        memset(msg_in, 0, sizeof msg_in);
        if (cmd == 0x05) {
            cci = kUcsiCciCommandComplete;
            ntfy_enabled = c & ~0xffffull;
            enabled = (c != kUcsiClearReset);
            ccPending = (c != kUcsiClearReset);
        } else if (cmd == 0x06) {
            cci = kUcsiCciCommandComplete;
            msg_in[4] = num_connectors;
            msg_in[5] = (uint8_t)(features & 0xffu);
            msg_in[6] = (uint8_t)((features >> 8) & 0xffu);
            ccPending = true;
        } else if (cmd == 0x07) {
            cci = kUcsiCciCommandComplete;
            ucsi_put32(msg_in, conn_cap);
            ccPending = true;
        } else if (cmd == 0x12) {
            cci = kUcsiCciCommandComplete;
            ucsi_put32(msg_in, status);
            ccPending = true;
        } else if (cmd == 0x13) {
            cci = kUcsiCciCommandComplete;
            msg_in[0] = (uint8_t)error; msg_in[1] = (uint8_t)(error >> 8);
            ccPending = true;
        } else if (c == kUcsiDataHost) {
            if (busyRole) {cci = kUcsiCciBusy; return;}
            finishRole();
        }
        cci |= pending;
    }

    void finishRole() {
        cci = rejectRole ? kUcsiCciCommandComplete | kUcsiCciError : kUcsiCciCommandComplete;
        if (rejectRole) error = 1u << 9;
        else status = (status & ~(7u << 29)) | ((uint32_t)kUcsiPartnerUfp << 29);
        ccPending = true;
    }

    uint32_t readAnswer(uint8_t *m) {
        if ((cci & kUcsiCciBusy) && last == kUcsiDataHost && busyRole > 0 && !--busyRole) finishRole();
        memset(m, 0, 16 + buffer);
        ucsi_put32(m, QCOM_UCSI_OWNER);
        ucsi_put32(m + 4, 1);
        ucsi_put32(m + 8, kUcsiOpRead);
        ucsi_put32(m + 12 + kUcsiOffVersion, version);
        ucsi_put32(m + 12 + kUcsiOffCci, cci | pending);
        memcpy(m + 12 + kUcsiOffMessageIn, msg_in, sizeof msg_in);
        return 16 + buffer;
    }
};

static void run(QcomUcsi &u, Ppm &p, uint32_t n, uint8_t *out) {
    uint8_t in[QCOM_UCSI_MAX_MESSAGE];
    for (unsigned guard = 0; (n || (n = ucsi_tick(&u, out))) && guard < 2000; ++guard) {
        if (ucsi_get32(out + 8) == kUcsiOpWrite) {
            uint64_t c = ucsi_get32(out + 12 + kUcsiOffControl) |
                         ((uint64_t)ucsi_get32(out + 12 + kUcsiOffControl + 4) << 32);
            assert(n == 16 + p.buffer);
            p.write(c);
            uint8_t ack[16] = {};
            ucsi_put32(ack, QCOM_UCSI_OWNER);
            ucsi_put32(ack + 4, 1);
            ucsi_put32(ack + 8, kUcsiOpWrite);
            n = ucsi_receive(&u, ack, 16, out);
        } else {
            uint32_t m = p.readAnswer(in);
            n = ucsi_receive(&u, in, m, out);
        }
    }
    assert(!p.strictAckViolation);
}

int main() {
    // 1. Full SharkyWoA init sequence for v1.1 (48B, features=0) and v2.0 (528B, features!=0).
    for (uint32_t buffer : {48u, (uint32_t)QCOM_UCSI_V2_BUFFER})
    for (uint32_t latched : {0u, (uint32_t)kUcsiCciResetComplete}) {
        Ppm p;
        p.buffer = buffer;
        p.version = (buffer == 48u) ? 0x0110u : 0x0200u;
        p.features = (buffer == 48u) ? 0u : (kUcsiCapAltModeDetails | kUcsiCapPdoDetails | kUcsiCapExtSupplyNtfy | kUcsiCapPdReset | kUcsiCapGetAttentionVdo);
        p.num_connectors = (buffer == 48u) ? 1 : 2;
        p.cci = latched;
        p.status = (1u << 19) | (1u << 21) | (3u << 16) | ((uint32_t)kUcsiPartnerDfp << 29);

        QcomUcsi u;
        uint8_t out[QCOM_UCSI_MAX_MESSAGE];
        run(u, p, ucsi_start(&u, out), out);

        assert(u.state == kUcsiReady && u.ready);
        assert(u.status_valid && u.connected && u.usb && u.partner == kUcsiPartnerDfp);
        assert(u.power_op_mode == kUcsiPwrOpModePd && u.power_dir == 0);
        assert(u.version == p.version && p.enabled);
        assert(u.num_connectors == p.num_connectors);
        assert(u.last_conn_cap == 0x00000007u);

        // Exact SharkyWoA init command ordering.
        size_t i = 0;
        if (latched) assert(p.log[i++] == kUcsiClearReset);
        assert(p.log[i++] == kUcsiReset);
        assert(p.log[i++] == kUcsiCmdEnableMin);
        assert(p.log[i++] == kUcsiAckCommand);
        assert(p.log[i++] == kUcsiGetCapability);
        assert(p.log[i++] == kUcsiAckCommand);
        for (uint8_t c = 1; c <= p.num_connectors; ++c) {
            assert(p.log[i++] == (kUcsiCmdGetConnCap | ((uint64_t)c << 16)));
            assert(p.log[i++] == kUcsiAckCommand);
            assert(p.log[i++] == (0x12ull | ((uint64_t)c << 16)));
            assert(p.log[i++] == kUcsiAckCommand);
        }
        const uint64_t expect_ntfy = (buffer == 48u)
            ? 0xdbe70000ull
            : (0xdbe70000ull | (1ull << 32) | (1ull << 19));
        assert(p.ntfy_enabled == expect_ntfy);
        assert(p.log[i++] == (0x05ull | expect_ntfy));
        assert(p.log[i++] == kUcsiAckCommand);
        assert(i == p.log.size());

        // Idle async IND with nothing changed writes nothing.
        uint8_t ind[12];
        ucsi_put32(ind, QCOM_UCSI_OWNER);
        ucsi_put32(ind + 4, 2);
        ucsi_put32(ind + 8, kUcsiOpNotify);
        const size_t cmds = p.log.size();
        run(u, p, ucsi_receive(&u, ind, 12, out), out);
        assert(u.state == kUcsiReady && p.log.size() == cmds && u.changes == 0);

        // Async IND with stale COMMAND_COMPLETE must ACK_CC cleanly.
        p.cci = kUcsiCciCommandComplete;
        run(u, p, ucsi_receive(&u, ind, 12, out), out);
        assert(u.state == kUcsiReady && p.log.back() == kUcsiAckCommand);
        p.cci = 0;

        // Connector change (disconnect): GET_CONNECTOR_STATUS -> ACK_CC -> ACK_CI.
        p.status = 0;
        p.pending = 1u << 1;
        run(u, p, ucsi_receive(&u, ind, 12, out), out);
        assert(u.state == kUcsiReady && !u.connected && u.changes == 1 && p.pending == 0);
        assert(p.log[p.log.size() - 2] == kUcsiAckCommand);
        assert(p.log[p.log.size() - 1] == kUcsiAckChange);
    }

    // 2. BUSY during GET_CAPABILITY triggers UCSI 6.5.2 CANCEL -> ACK_CC -> failure cleanly.
    {
        Ppm p;
        p.buffer = 48;
        p.busyOnce = true;
        QcomUcsi u;
        uint8_t out[QCOM_UCSI_MAX_MESSAGE];
        run(u, p, ucsi_start(&u, out), out);
        assert(u.state == kUcsiFailed && u.errors >= 1);
        bool sawCancel = false;
        for (uint64_t c : p.log) if (c == kUcsiCancel) sawCancel = true;
        assert(sawCancel);
    }

    // 3. version == 0 fails cleanly without issuing PPM_RESET.
    {
        Ppm p;
        p.buffer = 48;
        p.version = 0;
        QcomUcsi u;
        uint8_t in[QCOM_UCSI_MAX_MESSAGE], out[QCOM_UCSI_MAX_MESSAGE];
        ucsi_start(&u, out);
        uint32_t n = ucsi_receive(&u, in, p.readAnswer(in), out);
        assert(n == 0 && u.state == kUcsiFailed && p.log.empty());
    }

    // 4. Polling timeout transitions cleanly to kUcsiFailed.
    {
        Ppm p;
        p.buffer = 48;
        p.cci = 0;
        QcomUcsi u;
        uint8_t in[QCOM_UCSI_MAX_MESSAGE], out[QCOM_UCSI_MAX_MESSAGE];
        ucsi_start(&u, out);
        uint32_t n = ucsi_receive(&u, in, p.readAnswer(in), out);
        assert(n && u.state == kUcsiResetting);
        ucsi_receive(&u, in, p.readAnswer(in), out);
        assert(u.polling);
        for (unsigned i = 0; i < kUcsiPollsPerCommand + 2 && u.state != kUcsiFailed; ++i) {
            u.polling = 1;
            ucsi_tick(&u, out);
        }
        assert(u.state == kUcsiFailed && !u.polling);
    }

    // 5. SET_UOR(DFP) success and rejection paths.
    for (int reject : {0, 1}) {
        Ppm p;
        p.buffer = 48;
        p.rejectRole = (reject != 0);
        p.status = (1u << 19) | (3u << 16) | ((uint32_t)kUcsiPartnerDfp << 29);
        QcomUcsi u;
        uint8_t out[QCOM_UCSI_MAX_MESSAGE];
        run(u, p, ucsi_start(&u, out), out);
        assert(u.state == kUcsiReady && ucsi_data_host(&u) == 0);
        uint32_t n = ucsi_request_data_host(&u, out);
        assert(n > 0);
        run(u, p, n, out);
        assert(u.state == kUcsiReady);
        assert(ucsi_data_host(&u) == (reject ? -95 : 1));
        assert(ucsi_request_data_host(&u, out) == 0);
        assert(u.role_why == (reject ? 1u << 9 : 0u) && u.role_asked == 1);
        if (!reject) continue;
        p.rejectRole = false;       // another try: the refusal is forgotten and the swap asked for anew
        ucsi_data_host_again(&u);
        assert(ucsi_data_host(&u) == 0 && (n = ucsi_request_data_host(&u, out)) > 0);
        run(u, p, n, out);
        assert(ucsi_data_host(&u) == 1 && u.role_asked == 2 && u.role_why == 0);
    }

    // 5b. BUSY during SET_UOR is waited out: a swap is an exchange with the other side. One that never ends is cancelled, the port goes on.
    for (int busy : {2, 40, -1}) {
        Ppm p;
        p.busyRole = busy;
        p.status = (1u << 19) | (3u << 16) | ((uint32_t)kUcsiPartnerDfp << 29);
        QcomUcsi u;
        uint8_t out[QCOM_UCSI_MAX_MESSAGE];
        run(u, p, ucsi_start(&u, out), out);
        run(u, p, ucsi_request_data_host(&u, out), out);
        bool cancelled = false;
        for (uint64_t c : p.log) if (c == kUcsiCancel) cancelled = true;
        assert(u.state == kUcsiReady && cancelled == (busy < 0) && u.role_busy >= 1);
        assert(ucsi_data_host(&u) == (busy < 0 ? -95 : 1) && u.role_why == (busy < 0 ? 1u << 31 : 0u));
        assert(u.role_busy <= kUcsiPollsPerCommand + 1);
    }

    // 5c. The first status came before the PD contract: it is read again, then the role is asked for.
    {
        Ppm p;
        p.status = (1u << 19) | (1u << 16) | ((uint32_t)kUcsiPartnerDfp << 29);
        QcomUcsi u;
        uint8_t out[QCOM_UCSI_MAX_MESSAGE];
        run(u, p, ucsi_start(&u, out), out);
        const uint32_t connection = u.connection_generation;
        run(u, p, ucsi_request_data_host(&u, out), out);
        assert(u.state == kUcsiReady && !u.role_asked && ucsi_data_host(&u) == 0);
        p.status = (1u << 19) | (3u << 16) | ((uint32_t)kUcsiPartnerDfp << 29);
        run(u, p, ucsi_request_data_host(&u, out), out);
        assert(!u.role_asked && u.power_op_mode == kUcsiPwrOpModePd);
        run(u, p, ucsi_request_data_host(&u, out), out);
        assert(u.role_asked == 1 && ucsi_data_host(&u) == 1 && u.connection_generation == connection);
    }

    // 5d. A computer that charges by PD keeps its data role, at every try; the next connection, a charger, gives it up.
    {
        Ppm p;
        p.status = (1u << 19) | (3u << 16) | (1u << 21) | ((uint32_t)kUcsiPartnerDfp << 29);
        QcomUcsi u;
        uint8_t out[QCOM_UCSI_MAX_MESSAGE], ind[12];
        run(u, p, ucsi_start(&u, out), out);
        for (int i = 0; i < 3; ++i) {
            ucsi_data_host_again(&u);
            assert(ucsi_data_host(&u) == 0 && ucsi_request_data_host(&u, out) == 0 && ucsi_data_host(&u) == -95);
        }
        assert(!u.role_asked && u.role_why == 1u << 29 && u.partner == kUcsiPartnerDfp);
        ucsi_put32(ind, QCOM_UCSI_OWNER); ucsi_put32(ind + 4, 2); ucsi_put32(ind + 8, kUcsiOpNotify);
        for (uint32_t status : {0u, (1u << 19) | (3u << 16) | ((uint32_t)kUcsiPartnerDfp << 29)}) {
            p.status = status | 1u << 14; p.pending = 1u << 1;
            run(u, p, ucsi_receive(&u, ind, 12, out), out);
        }
        run(u, p, ucsi_request_data_host(&u, out), out);
        assert(u.role_asked == 1 && ucsi_data_host(&u) == 1 && u.role_why == 0);
    }

    // 6. Supported notification mask matches SharkyWoA bm_ucsi_supported_ntfy() bit-for-bit.
    assert(ucsi_supported_ntfy(0x0110u, 0x0000u) == 0xdbe70000ull);
    assert(ucsi_supported_ntfy(0x0120u, kUcsiCapAltModeDetails) == (0xdbe70000ull & ~((1ull << 22) | (1ull << 21) | (1ull << 17) | (1ull << 23))));
    assert(ucsi_supported_ntfy(0x0200u, kUcsiCapAltModeDetails | kUcsiCapPdoDetails | kUcsiCapExtSupplyNtfy | kUcsiCapPdReset |
                                        kUcsiCapGetAttentionVdo | kUcsiCapFwUpdateReq | kUcsiCapSecurityReq | kUcsiCapSetRetimerMode)
           == (0xdbe70000ull | (1ull << 32) | (1ull << 19) | (1ull << 20) | (1ull << 26) | (1ull << 29)));

    puts("PASS QcomUcsi 1:1 SharkyWoA alignment tests");
    return 0;
}
