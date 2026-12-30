# LiuqinWifi

Wi-Fi of the Xiaomi Pad 6 Pro: a QCA6490 on the SM8475's PCIe port 0.

| Part | Where from |
| --- | --- |
| `LiuqinWifiPlatform.cpp`: supplies, clocks, PCIe link, SMMU, interrupts, memory, firmware files | jcs66's port for this model (UniXNU-liuqin-ipados27) |
| `ath11k/PongAth11k.c`: starting ath11k and one round of its work | after UniXNU/Ath12kWifi's `src/nw_wifi.c`, which does this for ath12k |
| `ath11k/compat/`: what ath11k needs of Linux's headers | jcs66's port |
| `WifiControlSocket.cpp`: the socket between the kernel and the supplicant | official UniXNU-sheng (`package/WifiProbe.cpp`) |
| `ath11k/awdl/`: AWDL on this chip, as hooks into ath11k (`ath11k-awdl.patch`) and what they call | after Ath12kWifi's `tools/patches/ath12k-awdl-*.patch` |
| `ath11k/recovery/`: the radio's restart after its firmware died, and the firmware's reason | this repository; the layout of the memory dump as yzddmr6/onepluspad-2pro-macos documents it |
| `ath11k/reorder/`: the frames the chip's reorder unit refuses, counted and, where a network needs them, handed on; the counts of frames to a group, by the chip and by its firmware | this repository, after what Qualcomm's own driver does |
| AWDL itself | UniXNU/Ath12kWifi (`src/nw_awdl_*.c`) |
| its interface awdl0 | `package/WifiAwdl.cpp` (official UniXNU-sheng) |
| ath11k, MHI, mac80211, cfg80211 | Linux v7.0.14, pinned in `scripts/liuqin_wifi_sources.py`; not in this repository |
| the kernel interface under them | UniXNU/Ath12kWifi, pinned there too |
| the password handshakes | wpa_supplicant 2.12 with Ath12kWifi's driver, run by launchd (`scripts/build-wifi-userspace.py`) |
| the network interface en0 | `package/WifiNet.cpp`, `package/ShengEthernet.cpp` (official UniXNU-sheng) |

The firmware is read from the tablet's own modem partition and is never written.
en0 keeps the address it had before the radio came, so macOS keeps its settings.

The driver starts with `wifi=1`, the default. Networks are chosen in macOS; it
hands the name and password to the supplicant over the control socket, and no
file holds them. The stack is built for open, WPA, WPA2 and WPA3 networks.

On the tablet it joined a WPA2 network in 0.3 s (2026-12-26, start 15): 5 GHz,
80 MHz, one of the chip's two spatial streams, and again 1.6 s after a sleep of
66 s. WPA3 has not been tried there.

## AWDL (AirDrop)

On by default, off with `awdl=0`. **Receiving works since start 32** (2026-12-27): photos and videos arrive whole, 89 MB in 34.8 s,
and since start 33 they open in Photos at once. Sending from the tablet has not been confirmed.

What stood in the way, one start after the other: the bridge was told of no completed frame and so put no limit on them, and the
chip's firmware died (29); the control socket was closed when its queue was full, and the tablet left its network (30); receive
buffers were put back under a radio that does not exist, and the kernel read address 0x70 (31). None of the three has come back.

Its peers are in no network, and the chip hands frames of a foreign BSSID to the
host only in the ring its receive errors go to. With AWDL on,
`pong_awdl_process_rxdma()` empties that ring instead of the function that throws
its contents away. Frames of the tablet's own network that end up there go on to
mac80211, without the chip's check of the packet number; whole, faultless ones
from its own access point only.

`sysctl kern.unixnu_wifi_log` has the counters ("awdl: md" and the lines around
it), `kern.unixnu_awdl_rxcfg` picks other ways to receive without a new image:
its bits are explained in `package/BootDiagExport.c`.

## When the firmware dies

ath11k's own reset needs two threads that wait for each other, and Ath12kWifi has one: in start 29 Wi-Fi was gone until the next
start. `PongRecovery.c` does it in one: every command fails at once from the moment of the crash, the firmware's reason is read
from its memory dump into the log, the chip is switched off and on, and mac80211 is restarted when the new firmware runs. Three
deaths in a row are answered at once, further ones after a pause of 30 s. The firmware has not died since start 29, so this has not run on the
tablet yet.

`sudo sysctl kern.unixnu_wifi_crash_test=1` makes the firmware stop, to see all of that happen.
`scripts/check-wifi-recovery.py` checks the reading of the dump and the order of the steps on the host.

Licensed under BSD-2-Clause-Patent (see `LICENSE`). The Linux sources are
BSD-3-Clause-Clear (ath11k) and GPL-2.0 (MHI, mac80211, cfg80211 and headers): an image built with
them is for the owner's own tablet, not for distribution.
