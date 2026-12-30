/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* Linux's cfg80211, mac80211 and ath11k (PCI/MHI) behind Ath12kWifi's board interface (nw_abi.h): what its src/nw_wifi.c is for
 * ath12k. Starting and stopping, one round of work, the station's address, and what ath11k knows of the link. */
#include "lx_pci.h"
#include "lx_plat.h"
#include "nw_board.h"
#include "nw_wifi.h"
#include "nw_mainline.h"
#include "nw_awdl_bridge.h"
#include "nw_control_endpoint.h"
#include "nw_qrtr.h"
#include <net/mac80211.h>
#include "core.h"
#include "debug.h"
#include "dp_tx.h"
#include "peer.h"
#include "pong_counts.h"
#include "pong_recovery.h"
#include "pong_reorder.h"
#include <linux/mhi.h>

int pong_ath11k_pci_init(void);
void pong_ath11k_pci_exit(void);
int mhi_init_hook(void);
int nw_qrtr_mhi_register(void);
void nw_qrtr_mhi_unregister(void);
int lx_init_cfg80211_init(void);
int lx_init_ieee80211_init(void);
void lx_exit_cfg80211_exit(void);
void lx_exit_ieee80211_exit(void);
extern const struct bus_type mhi_bus_type;

struct nw_wifi_stats nw_wifi_stats;
static struct ieee80211_hw *g_hw;
static bool cfg_started, mac_started, mhi_started, qrtr_started, pci_started;
/* From nw_mainline.c, once the station interface exists. */
void nw_wifi_hw_ready(struct ieee80211_hw *hw) { g_hw = hw; }

/* The station's address is the one of en0 (wlan_mac.bin of the board's fw_get): the firmware makes up another at every start, and the
 * frames the system sends carry the address of its interface. ath11k asks for it where Linux reads the device tree (PongCompat.h). */
int pong_board_mac(u8 *address)
{
    const u8 *data; size_t bytes, start = 0;
    unsigned count = 0;
    memset(address, 0, ETH_ALEN);
    if (lx_plat->fw_get("wlan_mac.bin", &data, &bytes)) return -ENODEV;
    for (size_t i = 0; i < bytes; i++) if (data[i] == '=') start = i + 1;
    for (size_t i = start; i < bytes && count < 12; i++) {
        const u8 c = data[i];
        const int value = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (value < 0) { if (count) break; continue; }
        address[count / 2] = (u8)(address[count / 2] << 4 | value); count++;
    }
    if (count == 12 && is_valid_ether_addr(address)) return 0;
    memset(address, 0, ETH_ALEN);
    return -EINVAL;
}

int nw_wifi_start(const struct lx_platform *p, const struct nw_board *b)
{
    if (!p || !b || b->device_id != 0x1103 || !b->bar || b->bar_len < 0x200000) return -EINVAL;
    lx_plat = p; nw_board = b;
    /* Of the board's 64 MiB window; the receive ring's buffers alone are 10 MiB. */
    nw_wifi_buffer_pool_configure(12 * 1024 * 1024);
    /* Ethernet frames both ways, 802.11 headers by the firmware: the mode this tablet's firmware is known to carry traffic in. */
    ath11k_frame_mode = ATH11K_HW_TXRX_ETHERNET;
    lx_root_init(); nw_qrtr_init();
    int r = nw_mainline_init(); if (r) goto fail;
    r = lx_init_cfg80211_init(); if (r) goto fail;
    cfg_started = true;
    r = lx_init_ieee80211_init(); if (r) goto fail;
    mac_started = true;
    r = mhi_init_hook(); if (r) goto fail;
    mhi_started = true;
    r = nw_qrtr_mhi_register(); if (r) goto fail;
    qrtr_started = true;
    nw_wifi_stats.stage = 1;
    r = pong_ath11k_pci_init(); if (r) goto fail;
    pci_started = true; nw_wifi_stats.stage = 2;
    return 0;
fail:
    nw_wifi_stats.last_err = r; nw_wifi_stop();
    lx_log(3, "wifi: driver start failed: %d", r);
    return r;
}
void nw_wifi_stop(void)
{
    nw_mainline_shutdown(); nw_wifi_control_shutdown();
    if (pci_started) { pong_ath11k_pci_exit(); pci_started = false; }
    if (qrtr_started) { nw_qrtr_mhi_unregister(); qrtr_started = false; }
    if (mhi_started) { bus_unregister(&mhi_bus_type); mhi_started = false; }
    if (mac_started) { lx_exit_ieee80211_exit(); mac_started = false; }
    if (cfg_started) { lx_exit_cfg80211_exit(); cfg_started = false; }
    g_hw = NULL; nw_wifi_buffer_pool_configure(0);
}

static u8 rate_phy_mode(const struct rate_info *r, u32 mhz)
{
    if (r->flags & RATE_INFO_FLAGS_HE_MCS) return NW_PHY_11AX;
    if (r->flags & RATE_INFO_FLAGS_VHT_MCS) return NW_PHY_11AC;
    if (r->flags & RATE_INFO_FLAGS_MCS) return NW_PHY_11N;
    if (r->legacy) return mhz >= 4900 ? NW_PHY_11A : r->legacy <= 110 ? NW_PHY_11B : NW_PHY_11G;
    return NW_PHY_NONE;
}
static u8 rate_bandwidth(u8 bw)
{
    switch (bw) {
    case RATE_INFO_BW_20: return NW_BW_20;
    case RATE_INFO_BW_40: return NW_BW_40;
    case RATE_INFO_BW_80: return NW_BW_80;
    case RATE_INFO_BW_160: return NW_BW_160;
    default: return NW_BW_UNKNOWN;
    }
}
/* The transmit rate and signal ath11k keeps of the joined access point, as ath11k_mac_op_sta_statistics reports them; without a data
 * frame's signal, mac80211's average of the beacons. */
void nw_wifi_link_state(char *text, int size)
{
    struct nw_wifi_status state; nw_wifi_status_get(&state);
    text[0] = 0;
    if (!g_hw || state.state != NW_STA_UP) return;
    struct ath11k *ar = g_hw->priv;
    struct rate_info tx = {};
    struct ieee80211_vif *vif = NULL;
    int signal = 0;
    spin_lock_bh(&ar->ab->base_lock);
    struct ath11k_peer *peer = ath11k_peer_find_by_addr(ar->ab, state.bssid);
    if (peer && peer->sta) {
        struct ath11k_sta *arsta = ath11k_sta_to_arsta(peer->sta);
        tx = arsta->txrate; signal = arsta->rssi_comb; vif = arsta->arvif->vif;
    }
    spin_unlock_bh(&ar->ab->base_lock);
    if (!vif) return;
    if (signal && !test_bit(WMI_TLV_SERVICE_HW_DB2DBM_CONVERSION_SUPPORT, ar->ab->wmi_ab.svc_map)) signal += ATH11K_DEFAULT_NOISE_FLOOR;
    if (!signal) signal = ieee80211_ave_rssi(vif, -1);
    const u32 rate = cfg80211_calculate_bitrate(&tx);
    const u8 nss = tx.nss ? tx.nss : tx.flags & RATE_INFO_FLAGS_MCS ? tx.mcs / 8 + 1 : 0;
    if (rate) nw_mainline_link_info_update(state.bssid, rate, rate_phy_mode(&tx, state.freq_mhz), tx.mcs, nss, rate_bandwidth(tx.bw));
    if (signal < 0) nw_mainline_signal_update(state.bssid, signal);
    snprintf(text, size, "freq %u rssi %d tx %u.%u Mbps mcs %u nss %u bw-code %u", state.freq_mhz, signal, rate / 10, rate % 10,
             tx.mcs, nss, tx.bw);
}

/* The country and channels as last seen by the worker, for the threads that ask. */
static spinlock_t info_lock;
static char info_country[3] = "XX", info_summary[160];
static void info_refresh(void)
{
    struct ath11k *ar = g_hw->priv;
    const struct ieee80211_regdomain *domain = rcu_dereference_rtnl(g_hw->wiphy->regd);
    const char *name = domain ? (const char *)domain->alpha2 : (const char *)ar->alpha2;
    char country[3] = "XX", text[sizeof info_summary];
    if (name[0] >= 'A' && name[0] <= 'Z' && name[1] >= 'A' && name[1] <= 'Z') { country[0] = name[0]; country[1] = name[1]; }
    unsigned usable[NUM_NL80211_BANDS] = {0};
    for (int b = 0; b < NUM_NL80211_BANDS; b++) {
        const struct ieee80211_supported_band *band = g_hw->wiphy->bands[b];
        for (int i = 0; band && i < band->n_channels; i++) usable[b] += !(band->channels[i].flags & IEEE80211_CHAN_DISABLED);
    }
    snprintf(text, sizeof text, "regd: %s 11d=%d board_id=0x%x\nchans: 2g=%u 5g=%u 6g=%u\n", country, ar->state_11d,
             ar->ab->qmi.target.board_id, usable[NL80211_BAND_2GHZ], usable[NL80211_BAND_5GHZ], usable[NL80211_BAND_6GHZ]);
    lx_shared_spin_lock(&info_lock);
    memcpy(info_country, country, sizeof country); memcpy(info_summary, text, sizeof text);
    lx_shared_spin_unlock(&info_lock);
    nw_awdl_bridge_notify_country(country);
}
size_t nw_wifi_diag_summary(char *text, size_t size)
{
    if (!text || !size) return 0;
    lx_shared_spin_lock(&info_lock); snprintf(text, size, "%s", info_summary); lx_shared_spin_unlock(&info_lock);
    return strlen(text);
}
void nw_wifi_country_get(char cc[3])
{
    lx_shared_spin_lock(&info_lock); memcpy(cc, info_country, sizeof info_country); lx_shared_spin_unlock(&info_lock);
}

/* Once a minute while joined the firmware is asked for its receive statistics (reorder/pong_counts.h); the answer comes on its own. */
static void ask_counts(void)
{
    static u64 next;
    struct nw_wifi_status state; nw_wifi_status_get(&state);
    if (state.state != NW_STA_UP || lx_now_ms() < next) return;
    next = lx_now_ms() + PONG_COUNTS_EVERY_MS;
    struct htt_ext_stats_cfg_params none = {};
    ath11k_dp_tx_htt_h2t_ext_stats_req(g_hw->priv, PONG_COUNTS_ASK, &none, 0);
}

int nw_wifi_step(void)
{
    static unsigned last_frames;
    static u64 next_look;
    nw_wifi_control_poll(); lx_pump();
    pong_recovery_step(g_hw ? ((struct ath11k *)g_hw->priv)->ab : NULL);
    nw_mainline_run();
    if (g_hw && lx_now_ms() >= next_look) {
        next_look = lx_now_ms() + 1000;
        char link[128]; nw_wifi_link_state(link, sizeof link);
        info_refresh();
        ask_counts();
    }
    const unsigned frames = nw_wifi_stats.frames;
    const bool moved = frames != last_frames;
    last_frames = frames;
    return moved || nw_mainline_pending() || nw_wifi_control_pending() || lx_next_wait_ms(1000) == 0;
}
void nw_wifi_poll(void) { nw_mainline_poll(); nw_wifi_control_poll(); }
void nw_wifi_irq_mode(int delivered) { lx_irq_polling(!delivered); }
void nw_wifi_irq_pending(uint32_t vectors)
{
    while (nw_board && vectors) {
        lx_irq_raise(nw_board->irq_base + __builtin_ctz(vectors));
        vectors &= vectors - 1;
    }
}
unsigned nw_wifi_wait_ms(unsigned maximum)
{
    if (nw_mainline_pending() || nw_wifi_control_pending()) return 0;
    const unsigned bounded = nw_mainline_next_wait_ms(maximum);
    return bounded ? lx_next_wait_ms(bounded) : 0;
}
void nw_wifi_set_platform(const struct lx_platform *p) { lx_plat = p; }

/* No suspend of the MHI link across a platform sleep. */
int nw_wifi_m3_request(int enter) { (void)enter; return -EOPNOTSUPP; }
int nw_wifi_m3_state(void) { return NW_M3_AWAKE; }

/* ath11k's transmit and receive counters, as text. */
void nw_wifi_tx_reasons(char *out, int n)
{
    out[0] = 0;
    if (!g_hw) return;
    struct ath11k *ar = g_hw->priv;
    const struct ath11k_soc_dp_stats *s = &ar->ab->soc_stats;
    snprintf(out, n, "tx_pend=%d mgmt_pend=%d desc_na=%u/%u/%u misc_fail=%d", atomic_read(&ar->dp.num_tx_pending),
             atomic_read(&ar->num_pending_mgmt_tx), s->tx_err.desc_na[0], s->tx_err.desc_na[1], s->tx_err.desc_na[2],
             atomic_read(&s->tx_err.misc_fail));
}
/* What the chip refused to hand over (reorder/reorder_rx.inc). */
void nw_wifi_rx_refused(char *out, int n)
{
    out[0] = 0;
    if (g_hw) pong_reorder_state(((struct ath11k *)g_hw->priv)->ab, out, n);
}
/* Frames to a group, as the chip gave them and as its firmware counts them (reorder/pong_counts.h). */
void nw_wifi_rx_groups(char *out, int n) { pong_counts_text(out, n); }
void nw_wifi_rx_state(char *out, int n)
{
    out[0] = 0;
    if (!g_hw) return;
    const struct ath11k_soc_dp_stats *s = &((struct ath11k *)g_hw->priv)->ab->soc_stats;
    u32 errors = 0;
    for (int i = 0; i < DP_REO_DST_RING_MAX; i++) errors += s->hal_reo_error[i];
    snprintf(out, n, "frames=%u dropped=%u err_ring=%u inv_rbm=%u hal_reo=%u", nw_wifi_stats.frames, nw_rx_dropped(),
             s->err_ring_pkts, s->invalid_rbm, errors);
}

static void says(int level, const char *format, va_list args)
{
    char line[256]; vsnprintf(line, sizeof line, format, args);
    lx_log(level, "ath11k: %s", line);
}
void ath11k_info(struct ath11k_base *ab, const char *format, ...)
{ (void)ab; va_list a; va_start(a, format); says(6, format, a); va_end(a); }
void ath11k_warn(struct ath11k_base *ab, const char *format, ...)
{ (void)ab; va_list a; va_start(a, format); says(4, format, a); va_end(a); }
void ath11k_err(struct ath11k_base *ab, const char *format, ...)
{ (void)ab; va_list a; va_start(a, format); says(3, format, a); va_end(a); }
