#!/usr/bin/env python3
"""Build the Wi-Fi of the Xiaomi Pad 6 Pro (liuqin, SM8475, QCA6490): Linux v7.0.14's ath11k, MHI, mac80211 and cfg80211 on the
kernel interface of UniXNU/Ath12kWifi, as one relocatable object for the kernel target of this build (kernel_target.py).

Ath12kWifi is written for the WCN7850: its general part (tools/sources.txt without the ath12k files) is used as it is, and ath11k
with drivers/LiuqinWifi/ath11k/PongAth11k.c takes the place of ath12k and src/nw_wifi.c. Passwords are not handled here: networks
are joined by the supplicant in user space (build-wifi-userspace.py), over the control socket of WifiControlSocket.cpp.

The public source trees are fetched at pinned commits (liuqin_wifi_sources.py); they are never part of this repository.
Also generates build/liuqin-wifi/PongWifiInputs.h from configs/liuqin-wifi-sm8475.json.

The driver's preparation is from jcs66/unixnu-liuqin-ipados27 (scripts/build-liuqin-ath11k.py), where it was run on this tablet model.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from kernel_target import TRIPLE
from liuqin_wifi_sources import CACHE, prepare_shared

ROOT = Path(__file__).resolve().parents[1]


def find_tool(name):
    for cand in (
        f'/opt/homebrew/opt/llvm/bin/{name}',
        f'/usr/local/opt/llvm/bin/{name}',
        shutil.which(name) or '',
    ):
        if cand and Path(cand).is_file():
            return cand
    return subprocess.check_output(['xcrun', '-f', name], text=True).strip()


def generate_inputs_header(profile_path, out_header):
    profile = json.loads(profile_path.read_text())
    if profile['soc'] != 'SM8475' or profile['pci']['device'] != 0x1103:
        raise RuntimeError('SM8475 QCA6490 profile required')
    header = (
        'struct PongWifiPhyEntry {unsigned off,value,delay;};\n'
        'static constexpr PongWifiPhyEntry kPongWifiPhy[]={\n'
        + ''.join('{%d,%d,%d},\n' % tuple(e) for e in profile['pcie']['phy_sequence'])
        + '};\n'
        'struct PongWifiRail {const char *name;unsigned mv,maxMv,ppid,type,subtype;};\n'
        'static constexpr PongWifiRail kPongWifiRails[]={\n'
    )
    # Use the exact 5 WLAN supplies from liuqin-mainline.dts wcn6855-pmu + 2 PCIe0 PHY LDOs.
    liuqin_rails = {'smpe2', 'smpb11', 'smpb10', 'smpc1', 'smpb12'}
    for e in profile['rails']:
        if e['resource'] not in liuqin_rails:
            continue
        physical = e.get('physical', {})
        ppid = (physical.get('spmi_slave', 0) << 8) | physical.get('peripheral', 0)
        header += '{%s,%d,%d,%d,%d,%d},\n' % (
            json.dumps(e['resource']),
            (e['request'][0] + 999) // 1000,
            e['request'][1] // 1000,
            ppid,
            physical.get('type', 0),
            physical.get('subtype', 0),
        )
    for e in profile['pcie']['analogue_rails']:
        header += '{%s,%d,%d,0,0,0},\n' % (
            json.dumps(e['resource']),
            (e['microvolts'] + 999) // 1000,
            e['microvolts'] // 1000,
        )
    header += '};\n'
    domain = profile['pcie']['power_domain']
    header += 'static constexpr unsigned kPongPcieCollapseVote=%du,kPongPcieCollapseMask=%du;\n' % (
        domain['collapse_vote'] - 0x100000,
        1 << domain['collapse_bit'],
    )
    pcie = profile['pcie']
    for name, value in (
        ('kPongPciePhyStatus', pcie['phy_status_offset']),
        ('kPongPciePhyStatusMask', 1 << pcie['phy_status_bit']),
        ('kPongPciePhyPowerDown', pcie['phy_power_down_offset']),
        ('kPongPcieAuxMhz', pcie['aux_clock_mhz']),
        ('kPongPcieEpLatencyMs', pcie['endpoint_latency_ms']),
        ('kPongPcieTargetSpeed', pcie['target_link_speed']),
        ('kPongPciePerstDelayUs', pcie['perst_delay_us']),
    ):
        header += f'static constexpr unsigned {name}={value}u;\n'
    out_header.write_text(header)


def general_jobs(shared, mhi, out, changed):
    """(source, object, options) of everything in Ath12kWifi's tools/sources.txt that is not for the WCN7850; CHANGED has the
    files that take the place of Ath12kWifi's."""
    wcn7850 = {'src/nw_wifi.c', 'src/nw_debug.c', 'src/nw_mhi.c'}
    options = {name: ['-I', str(shared / 'out' / name)] for name in ('mac80211', 'cfg80211')}
    options.update({'': [], 'mhi': ['-I', str(mhi)], 'qmi': ['-I', str(shared / 'out/os-src')], 'generated': options['cfg80211'],
                    'crypto': ['-I', str(shared / 'shim/crypto'), '-I', str(shared / 'out/crypto')]})
    directories = {'': shared, 'mhi': mhi, 'qmi': shared / 'out/os-src', 'generated': shared / 'out'}
    jobs = []
    for line in (shared / 'tools/sources.txt').read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        tree, name = line.split(':', 1) if ':' in line else ('', line)
        if tree == 'ath12k' or name in wcn7850:
            continue
        extra = options[tree]
        if name.startswith('src/nw_cfg80211_') or name == 'src/nw_awdl_bridge.c':
            extra = options['cfg80211']
        elif name == 'src/nw_fils.c':
            extra = options['mac80211']
        elif name == 'src/nw_crypto_mac80211.c':
            extra = options['crypto'] + options['mac80211']
        elif (tree, name) == ('crypto', 'aes-siv.c'):
            extra = [*extra, '-Daes_siv_encrypt=nw_aes_siv_encrypt', '-Daes_siv_decrypt=nw_aes_siv_decrypt']
        directory = changed if (changed / name).is_file() else directories.get(tree, shared / 'out' / tree)
        jobs.append((directory / name, out / f'{tree or "shared"}_{Path(name).stem}.o', extra))
    return jobs


def patched(shared, patch, out):
    """Copies of the files of Ath12kWifi's src that PATCH changes, with its changes, in OUT/src."""
    source = out / 'src'
    shutil.rmtree(out, ignore_errors=True)
    source.mkdir(parents=True)
    for name in re.findall(r'^\+\+\+ b/(\S+)$', patch.read_text(), re.M):
        shutil.copyfile(shared / 'src' / name, source / name)
    subprocess.run(['patch', '-s', '-p1', '-F', '0', '-i', str(patch)], cwd=source, check=True)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output-dir', type=Path, default=None)
    p.add_argument('--jobs', type=int, default=4)
    a = p.parse_args()

    device = Path(os.environ.get('UNIXNU_DEVICE') or ROOT).resolve()
    out = (a.output_dir or (ROOT / 'build/liuqin-wifi')).resolve()
    out.mkdir(parents=True, exist_ok=True)
    generate_inputs_header(device / 'configs/liuqin-wifi-sm8475.json', out / 'PongWifiInputs.h')

    shared = prepare_shared()
    linux = CACHE / 'linux'

    source = linux / 'drivers/net/wireless/ath/ath11k'
    gen = out / 'ath11k'
    gen.mkdir(exist_ok=True)
    for f in source.glob('*'):
        if f.suffix not in ('.c', '.h') or f.name == 'trace.h':
            continue
        target = gen / f.name
        if target.exists() or target.is_symlink():
            target.unlink()
        target.symlink_to(f)
    traces = sorted({v for f in source.glob('*.[ch]') for v in re.findall(r'\btrace_ath11k_[a-z0-9_]+', f.read_text())})
    (gen / 'trace.h').write_text(
        '\n'.join('#define ' + n + '(...) ' + ('0' if n.endswith('_enabled') else '((void)0)') for n in traces) + '\n'
    )
    spectral = out / 'spectral_common.h'
    if spectral.exists() or spectral.is_symlink():
        spectral.unlink()
    spectral.symlink_to(source.parent / 'spectral_common.h')

    for name in ('core.h', 'dp_rx.c'):
        content = (source / name).read_text().replace('unsigned long jiffies;', 'unsigned long bp_jiffies;').replace(
            'bp_stats->jiffies', 'bp_stats->bp_jiffies'
        )
        (gen / name).unlink()
        (gen / name).write_text(content)

    pc = (source / 'pci.c').read_text()
    for old, new in (
        ('static int ath11k_pci_init(void)', 'int pong_ath11k_pci_init(void)'),
        ('static void ath11k_pci_exit(void)', 'void pong_ath11k_pci_exit(void)'),
        ('module_exit(ath11k_pci_exit);', 'module_exit(pong_ath11k_pci_exit);'),
    ):
        if pc.count(old) != 1:
            raise RuntimeError('Linux PCI entry differs: ' + old)
        pc = pc.replace(old, new)
    (gen / 'pci.c').unlink()
    (gen / 'pci.c').write_text(pc)

    # Select board data file by actual QMI chip/board ID (matches Xiaomi/Qualcomm modem image/qca6490/bdwlan*).
    core = (gen / 'core.c').read_text()
    needle = '\tbd->fw = ath11k_core_firmware_request(ab, name);'
    replacement = r"""    char pong_bdf[48];
    if (!strcmp(name, ATH11K_DEFAULT_BOARD_FILE)) {
        u32 id = ab->qmi.target.board_id;
        const char *prefix = (ab->qmi.target.chip_id & 0x10) ? "bdwlang" : "bdwlan";
        if (id == 0xff) snprintf(pong_bdf, sizeof pong_bdf, "%s.elf", prefix);
        else if (id < 0xff) snprintf(pong_bdf, sizeof pong_bdf, "%s.e%02x", prefix, id);
        else snprintf(pong_bdf, sizeof pong_bdf, "bdwlan%02x.e%02x", (id >> 8) & 255, id & 255);
        name = pong_bdf;
        ath11k_info(ab, "liuqin: actual QMI board firmware %s\n", name);
    }
""" + needle
    if core.count(needle) != 1:
        raise RuntimeError('ath11k BDF request ABI differs')
    core = core.replace(needle, replacement)
    # Without the firmware's country scan (below), Ath12kWifi takes the country from the networks a scan found and hands it over here.
    country_marker = 'void ath11k_core_pre_reconfigure_recovery(struct ath11k_base *ab)'
    country_helper = r"""void ath12k_nw_apply_country(struct ieee80211_hw *hw, const u8 alpha2[2]);
void ath12k_nw_apply_country(struct ieee80211_hw *hw, const u8 alpha2[2])
{
	struct ath11k *ar = hw->priv;
	struct ath11k_base *ab = ar->ab;
	bool same;

	spin_lock_bh(&ab->base_lock);
	same = !memcmp(ab->new_alpha2, alpha2, 2);
	memcpy(ab->new_alpha2, alpha2, 2);
	spin_unlock_bh(&ab->base_lock);
	if (same)
		return;
	ath11k_info(ab, "country %c%c from the networks around\n", alpha2[0], alpha2[1]);
	queue_work(ab->workqueue, &ab->update_11d_work);
}

"""
    if core.count(country_marker) != 1:
        raise RuntimeError(f'ath11k core.c country marker differs (count={core.count(country_marker)})')
    core = core.replace(country_marker, country_helper + country_marker, 1)
    (gen / 'core.c').unlink()
    (gen / 'core.c').write_text(core)

    # Route all WCN6855 REO hash buckets to SW1 (reo_dst_ring[0]) so single-queue
    # polling never delivers one TCP flow out of order across 4 REO rings.
    hw_src = (source / 'hw.c').read_text()
    reo_old = (
        'static void ath11k_hw_wcn6855_reo_setup(struct ath11k_base *ab)\n'
        '{\n'
        '\tu32 reo_base = HAL_SEQ_WCSS_UMAC_REO_REG;\n'
        '\tu32 val;\n'
        '\t/* Each hash entry uses four bits to map to a particular ring. */\n'
        '\tu32 ring_hash_map = HAL_HASH_ROUTING_RING_SW1 << 0 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW2 << 4 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW3 << 8 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW4 << 12 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 16 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW2 << 20 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW3 << 24 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW4 << 28;'
    )
    reo_new = (
        'static void ath11k_hw_wcn6855_reo_setup(struct ath11k_base *ab)\n'
        '{\n'
        '\tu32 reo_base = HAL_SEQ_WCSS_UMAC_REO_REG;\n'
        '\tu32 val;\n'
        '\t/* Route all 16 REO hash buckets to SW1 (reo_dst_ring[0]) to prevent cross-ring TCP reordering. */\n'
        '\tu32 ring_hash_map = HAL_HASH_ROUTING_RING_SW1 << 0 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 4 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 8 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 12 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 16 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 20 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 24 |\n'
        '\t\tHAL_HASH_ROUTING_RING_SW1 << 28;'
    )
    if hw_src.count(reo_old) != 1:
        raise RuntimeError(f'ath11k WCN6855 REO hash map ABI differs (count={hw_src.count(reo_old)})')
    (gen / 'hw.c').unlink()
    (gen / 'hw.c').write_text(hw_src.replace(reo_old, reo_new))

    # Clear cached ar->hw_rate_code on disassoc / early vdev stop and guard
    # start_vdev_delay against applying a stale 2.4 GHz CCK management rate
    # to a 5/6 GHz vdev (which triggers QCA6490 MHI_CB_EE_RDDM on 5 GHz Auth TX
    # after a 2.4 GHz -> 5 GHz reconnect).
    mac_src = (source / 'mac.c').read_text()
    disassoc_old = '\tarvif->is_up = false;\n\n\tmemset(&arvif->rekey_data, 0, sizeof(arvif->rekey_data));'
    disassoc_new = '\tarvif->is_up = false;\n\tar->hw_rate_code = 0;\n\n\tmemset(&arvif->rekey_data, 0, sizeof(arvif->rekey_data));'
    if mac_src.count(disassoc_old) != 1:
        raise RuntimeError(f'ath11k mac.c disassoc marker differs (count={mac_src.count(disassoc_old)})')
    mac_src = mac_src.replace(disassoc_old, disassoc_new, 1)

    stop_old = '\tarvif->is_started = false;\n\n\t/* TODO: Setup ps and cts/rts protection */\n\treturn 0;\n}'
    stop_new = '\tarvif->is_started = false;\n\tar->hw_rate_code = 0;\n\n\t/* TODO: Setup ps and cts/rts protection */\n\treturn 0;\n}'
    if mac_src.count(stop_old) != 1:
        raise RuntimeError(f'ath11k mac.c stop_vdev_early marker differs (count={mac_src.count(stop_old)})')
    mac_src = mac_src.replace(stop_old, stop_new, 1)

    rate_old = (
        '\t/* Reconfigure hardware rate code since it is cleared by firmware.\n'
        '\t */\n'
        '\tif (ar->hw_rate_code > 0) {\n'
        '\t\tu32 vdev_param = WMI_VDEV_PARAM_MGMT_RATE;'
    )
    rate_new = (
        '\t/* Reconfigure hardware rate code since it is cleared by firmware,\n'
        '\t * but never apply a stale 2.4 GHz CCK rate on a 5/6 GHz vdev.\n'
        '\t */\n'
        '\tif (ar->hw_rate_code > 0 &&\n'
        '\t    arvif->chanctx.def.chan &&\n'
        '\t    arvif->chanctx.def.chan->band != NL80211_BAND_2GHZ &&\n'
        '\t    (((ar->hw_rate_code >> ATH11K_RC_PREAMBLE_OFFSET) & 0x7) == WMI_RATE_PREAMBLE_CCK))\n'
        '\t\tar->hw_rate_code = 0;\n'
        '\tif (ar->hw_rate_code > 0) {\n'
        '\t\tu32 vdev_param = WMI_VDEV_PARAM_MGMT_RATE;'
    )
    if mac_src.count(rate_old) != 1:
        raise RuntimeError(f'ath11k mac.c start_vdev_delay rate marker differs (count={mac_src.count(rate_old)})')
    mac_src = mac_src.replace(rate_old, rate_new, 1)
    # mac80211 asks for a flush with its lock held, and Ath12kWifi's one dispatcher does not start ordinary work then: the frames
    # queued for wmi_mgmt_tx_work (a deauthentication, say) would keep the flush waiting for its whole time limit. Send them first.
    flush_old = '\tif (drop)\n\t\treturn;\n\n\tath11k_mac_flush_tx_complete(ar);\n}'
    flush_new = '\tif (drop)\n\t\treturn;\n\n\tflush_work(&ar->wmi_mgmt_tx_work);\n\tath11k_mac_flush_tx_complete(ar);\n}'
    if mac_src.count(flush_old) != 1:
        raise RuntimeError(f'ath11k mac.c flush marker differs (count={mac_src.count(flush_old)})')
    mac_src = mac_src.replace(flush_old, flush_new, 1)

    # The interface runs in the Ethernet frame mode (PongAth11k.c), and mac80211 still hands over the key handshake's frames with an
    # 802.11 header. Send them as Ethernet frames like all others: that is how they are known to leave with this tablet's firmware.
    tx_marker = 'static void ath11k_mac_op_tx(struct ieee80211_hw *hw,'
    tx_helper = r"""/* 802.11 header, LLC/SNAP and EtherType to an Ethernet header. */
static bool pong_eapol_to_ethernet(struct sk_buff *skb)
{
	struct ieee80211_hdr *hdr = (struct ieee80211_hdr *)skb->data;
	unsigned int remove = ieee80211_hdrlen(hdr->frame_control) + sizeof(rfc1042_header) + sizeof(__be16);
	struct ethhdr eth;

	if (!ieee80211_is_data_present(hdr->frame_control) || skb_headlen(skb) < remove ||
	    memcmp(skb->data + remove - sizeof(__be16) - sizeof(rfc1042_header), rfc1042_header, sizeof(rfc1042_header)))
		return false;
	ether_addr_copy(eth.h_dest, ieee80211_get_DA(hdr));
	ether_addr_copy(eth.h_source, ieee80211_get_SA(hdr));
	eth.h_proto = cpu_to_be16(ETH_P_PAE);
	memcpy(skb->data + remove - ETH_HLEN, &eth, ETH_HLEN);
	skb_pull(skb, remove - ETH_HLEN);
	return true;
}

"""
    tx_old = '\tif (info_flags & IEEE80211_TX_CTL_HW_80211_ENCAP) {\n\t\tskb_cb->flags |= ATH11K_SKB_HW_80211_ENCAP;'
    tx_new = ('\tif (!(info_flags & IEEE80211_TX_CTL_HW_80211_ENCAP) &&\n'
              '\t    skb->protocol == cpu_to_be16(ETH_P_PAE) &&\n'
              '\t    (vif->offload_flags & IEEE80211_OFFLOAD_ENCAP_ENABLED) &&\n'
              '\t    pong_eapol_to_ethernet(skb)) {\n'
              '\t\tinfo->flags |= IEEE80211_TX_CTL_HW_80211_ENCAP;\n'
              '\t\tinfo_flags = info->flags;\n'
              '\t}\n\n') + tx_old
    if mac_src.count(tx_marker) != 1 or mac_src.count(tx_old) != 1:
        raise RuntimeError(f'ath11k mac.c transmit marker differs (count={mac_src.count(tx_marker)}/{mac_src.count(tx_old)})')
    mac_src = mac_src.replace(tx_marker, tx_helper + tx_marker, 1).replace(tx_old, tx_new, 1)

    # No country scan by the firmware. Opening the interface queues the channel list for the firmware, and its worker first waits up to
    # 20 s for a country scan that begins with the first ordinary scan; Ath12kWifi's one dispatcher cannot start that scan meanwhile.
    # Every join reopens the interface, and macOS gives a join 10 s (start 14). The country comes from ath12k_nw_apply_country instead.
    scan_edits = [
        ('\t\tif (test_bit(WMI_TLV_SERVICE_11D_OFFLOAD, ab->wmi_ab.svc_map)) {\n'
         '\t\t\treinit_completion(&ar->completed_11d_scan);\n'
         '\t\t\tar->state_11d = ATH11K_11D_PREPARING;\n'
         '\t\t}\n', ''),
        ('\tif (ar->regdom_set_by_user)\n\t\tgoto fin;\n\n\tif (ar->vdev_id_11d_scan != ATH11K_11D_INVALID_VDEV_ID)',
         '\t/* liuqin: never, see build-liuqin-ath11k.py */\n\tif (true)\n\t\tgoto fin;\n\n'
         '\tif (ar->vdev_id_11d_scan != ATH11K_11D_INVALID_VDEV_ID)'),
        # That scan was also why a scan's start was given 10 s.
        ('\tif (test_bit(WMI_TLV_SERVICE_11D_OFFLOAD, ar->ab->wmi_ab.svc_map)) {\n'
         '\t\ttimeout = 5 * HZ;\n\n'
         '\t\tif (ar->supports_6ghz)\n'
         '\t\t\ttimeout += 5 * HZ;\n'
         '\t}\n', '\ttimeout = 3 * HZ;\n'),
        # A scan of several bands visits 6 GHz's other channels only where a 2.4 or 5 GHz network announces one there, as Linux's
        # user space asks for: 59 of the 98 channels are in that band.
        ('\tif (req->n_channels) {\n\t\targ->num_chan = req->n_channels;',
         '\tfor (i = 0; i < req->n_channels; i++)\n'
         '\t\tif (req->channels[i]->band != NL80211_BAND_6GHZ)\n'
         '\t\t\tpong_lower_band = true;\n\n'
         '\tif (req->n_channels) {\n\t\targ->num_chan = req->n_channels;'),
        ('\t\t\t\t    req->flags & NL80211_SCAN_FLAG_COLOCATED_6GHZ &&\n',
         '\t\t\t\t    (pong_lower_band || req->flags & NL80211_SCAN_FLAG_COLOCATED_6GHZ) &&\n'),
        ('\tstruct scan_req_params *arg = NULL;\n\tint ret = 0;\n\tint i;\n\tu32 scan_timeout;\n',
         '\tstruct scan_req_params *arg = NULL;\n\tbool pong_lower_band = false;\n\tint ret = 0;\n\tint i;\n\tu32 scan_timeout;\n'),
        # How long scans take, in the log.
        ('\tret = ath11k_start_scan(ar, arg);\n\tif (ret) {\n\t\tath11k_warn(ar->ab, "failed to start hw scan: %d\\n", ret);',
         '\tpong_scan_since = jiffies;\n\tpong_scan_channels = arg->num_chan;\n'
         '\tret = ath11k_start_scan(ar, arg);\n\tif (ret) {\n\t\tath11k_warn(ar->ab, "failed to start hw scan: %d\\n", ret);'),
        ('\t\t\tieee80211_scan_completed(ar->hw, &info);\n',
         '\t\t\tath11k_info(ar->ab, "scan of %u channels %s after %u ms\\n", pong_scan_channels,\n'
         '\t\t\t\t    info.aborted ? "ended early" : "done", jiffies_to_msecs(jiffies - pong_scan_since));\n'
         '\t\t\tieee80211_scan_completed(ar->hw, &info);\n'),
        ('void __ath11k_mac_scan_finish(struct ath11k *ar)\n{',
         '/* One radio and one scan at a time. */\n'
         'static unsigned long pong_scan_since;\nstatic unsigned int pong_scan_channels;\n\n'
         'void __ath11k_mac_scan_finish(struct ath11k *ar)\n{'),
    ]
    for scan_old, scan_new in scan_edits:
        if mac_src.count(scan_old) != 1:
            raise RuntimeError(f'ath11k mac.c scan marker differs (count={mac_src.count(scan_old)}): {scan_old!r}')
        mac_src = mac_src.replace(scan_old, scan_new, 1)
    (gen / 'mac.c').unlink()
    (gen / 'mac.c').write_text(mac_src)

    # Shorter stays per channel: Ath12kWifi's values for the same kind of chip (ath12k-fast-scan-no-11d.patch).
    wmi_src = (source / 'wmi.c').read_text()
    for wmi_old, wmi_new in (
        ('\targ->dwell_time_active = 50;\n', '\targ->dwell_time_active = 30;\n'),
        ('\targ->dwell_time_passive = 150;\n', '\targ->dwell_time_passive = 105;\n'),
        ('\targ->min_rest_time = 50;\n', '\targ->min_rest_time = 25;\n'),
        ('\targ->max_rest_time = 500;\n', '\targ->max_rest_time = 100;\n\targ->adaptive_dwell_time_mode = SCAN_DWELL_MODE_CONSERVATIVE;\n'),
    ):
        if wmi_src.count(wmi_old) != 1:
            raise RuntimeError(f'ath11k wmi.c scan marker differs (count={wmi_src.count(wmi_old)}): {wmi_old!r}')
        wmi_src = wmi_src.replace(wmi_old, wmi_new, 1)
    (gen / 'wmi.c').unlink()
    (gen / 'wmi.c').write_text(wmi_src)

    # The channels of the country the tablet is in, as the firmware gives them for it, not only those that the country in the chip's
    # calibration has too: that one ends at channel 11, so 12 and 13 were never scanned in China. ath12k does the same.
    reg_src = (source / 'reg.c').read_text()
    reg_old = """	if (ab->default_regd[pdev_idx] &&
	    !ath11k_reg_is_world_alpha((char *)
		ab->default_regd[pdev_idx]->alpha2) &&
	    !ath11k_reg_is_world_alpha((char *)reg_info->alpha2))
		intersect = true;
"""
    if reg_src.count(reg_old) != 1:
        raise RuntimeError(f'ath11k reg.c country marker differs (count={reg_src.count(reg_old)})')
    (gen / 'reg.c').unlink()
    (gen / 'reg.c').write_text(reg_src.replace(reg_old, ''))

    # Hooks into the sources as prepared above, and what they call: AWDL, the peer-to-peer link of AirDrop (*.inc), then the radio's
    # restart after its firmware died (PongRecovery.c), then the frames its reorder unit refuses (*.inc).
    additions = [device / 'drivers/LiuqinWifi/ath11k' / name for name in ('awdl', 'recovery', 'reorder')]
    for hooks in (additions[0] / 'ath11k-awdl.patch', additions[1] / 'ath11k-recovery.patch', additions[2] / 'ath11k-reorder.patch'):
        for name in re.findall(r'^\+\+\+ b/(\S+)$', hooks.read_text(), re.M):
            content = (gen / name).read_text()
            (gen / name).unlink()
            (gen / name).write_text(content)
        subprocess.run(['patch', '-s', '-p1', '-F', '0', '-i', str(hooks)], cwd=gen, check=True)

    mhi = out / 'mhi'
    mhi.mkdir(exist_ok=True)
    for name in ('init.c', 'main.c', 'pm.c', 'boot.c', 'internal.h'):
        dest = mhi / name
        if dest.exists() or dest.is_symlink():
            dest.unlink()
        # init.c: Ath12kWifi's copy, whose state worker may run while a lock is held (linux-completion-workqueues.patch).
        dest.symlink_to(shared / 'out/os-src/mhi-init.c' if name == 'init.c' else linux / 'drivers/bus/mhi/host' / name)
    (mhi / 'trace.h').write_text((shared / 'shim/mhi/trace.h').read_text())
    common = out / 'common.h'
    if common.exists() or common.is_symlink():
        common.unlink()
    common.symlink_to(linux / 'drivers/bus/mhi/common.h')

    clang = subprocess.check_output(['xcrun', '-f', 'clang'], text=True).strip()
    resource = subprocess.check_output([clang, '-print-resource-dir'], text=True).strip() + '/include'
    overlay = device / 'drivers/LiuqinWifi/ath11k/compat'
    # The general part's flags are those of UniXNU-sheng's build-ath12k-wifi.py; a missing declaration is an error, not a guess.
    flags = [
        '-target', TRIPLE, '-mkernel', '-Os', '-g0', '-ffreestanding',
        '-fno-builtin', '-fno-common', '-fno-strict-aliasing', '-fwrapv', '-fno-stack-protector',
        '-fno-delete-null-pointer-checks', '-mgeneral-regs-only', '-momit-leaf-frame-pointer', '-std=gnu11',
        '-w', '-Werror=implicit-function-declaration', '-Werror=int-conversion',
        f'-fmacro-prefix-map={shared}=Ath12kWifi',
        '-DCONFIG_CFG80211=1', '-DCONFIG_MAC80211=1', '-DCONFIG_MAC80211_STA_HASH_MAX_SIZE=0',
        '-DCONFIG_MAC80211_RC_DEFAULT=""', '-DLX_BOOT_SETTLE_MS=0',
        '-nostdinc', '-isystem', str(shared / 'shim/libc'), '-isystem', resource,
    ]
    includes = ['-I', str(shared / 'shim/include'), '-I', str(shared / 'include'), '-I', str(shared / 'out/pinned'),
                '-I', str(shared / 'src'), '-I', str(shared / 'out')]
    driver = ['-DCONFIG_ATH11K_PCI=1', '-I', str(overlay), '-include', 'PongCompat.h', '-I', str(gen),
              *[option for directory in additions for option in ('-I', str(directory))], '-I', str(out), '-I', str(source.parent)]
    ath = 'core hal hal_tx hal_rx wmi mac reg htc qmi dp dp_tx dp_rx ce peer dbring hw pcic fw p2p mhi pci'.split()
    jobs = [(gen / (n + '.c'), out / ('ath11k_' + n + '.o'), driver) for n in ath]
    jobs += [(device / 'drivers/LiuqinWifi/ath11k' / name, out / (Path(name).stem + '.o'), driver)
             for name in ('PongAth11k.c', 'recovery/PongRecovery.c')]
    changed = patched(shared, device / 'drivers/LiuqinWifi/control/nw-control.patch', out / 'changed')
    jobs += general_jobs(shared, mhi, out, changed)

    def compile_one(job):
        src, obj, extra = job
        cmd = [clang, *flags, *extra, '-include', 'lx_pci.h', *includes, '-c', str(src), '-o', str(obj)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        (out / (obj.stem + '.log')).write_text(r.stdout + r.stderr)
        if r.returncode:
            print(f'FAIL {obj.name}:\n{(r.stdout + r.stderr)[-1200:]}', file=sys.stderr)
        return obj.name if r.returncode else None

    with ThreadPoolExecutor(a.jobs) as pool:
        failed = [r for r in pool.map(compile_one, jobs) if r]
    if failed:
        raise SystemExit('ath11k compile failures: ' + ', '.join(failed))

    archive = out / 'libLiuqinAth11k.a'
    linked = out / 'ath11k-combined.o'
    subprocess.run(['xcrun', 'ld', '-r', '-arch', 'arm64e', *[str(o) for _, o, _ in jobs], '-o', str(linked)], check=True)

    nm = find_tool('llvm-nm')
    objcopy = find_tool('llvm-objcopy')
    undefined = subprocess.check_output([nm, '-u', '-j', str(linked)], text=True).splitlines()
    allowed = {
        '_bzero', '_memcmp', '_memcpy', '_memmove', '_memset',
        '_snprintf', '_sscanf', '_strchr', '_strcmp', '_strlen', '_strncmp', '_strncpy', '_strtoul', '_vsnprintf',
    }
    extra_undef = sorted(set(undefined) - allowed)
    if extra_undef:
        raise RuntimeError('unimplemented ath11k imports: ' + repr(extra_undef))

    defined = subprocess.check_output([nm, '--defined-only', '--extern-only', '-j', str(linked)], text=True).splitlines()
    renames = {n: '_pong11_' + n[1:] for n in defined if not n.startswith('_nw_wifi_') and n != '_nw_awdl_diag_rxcfg'}
    mapping = out / 'symbol-map.txt'
    mapping.write_text(''.join(k + ' ' + v + '\n' for k, v in renames.items()))
    namespaced = out / 'LiuqinAth11k-linked.o'
    subprocess.run([objcopy, '--redefine-syms=' + str(mapping), str(linked), str(namespaced)], check=True)
    archive.unlink(missing_ok=True)
    subprocess.run(['xcrun', 'libtool', '-static', '-o', str(archive), str(namespaced)], check=True)
    print(f'Built {archive}')


if __name__ == '__main__':
    main()
