# Cross-repository Diff Audit

Generated at 2027-01-01T02:25:16.170078+00:00

## Fixed target baseline

- Branch `codex/120hz-supplement`
- Commit `0bf1b0fdff95b26317cd93bfc12d771b40965c5c`
- Tracked files `1006`
- The audit is source-only and does not include build artifacts or hardware dumps.

## Reference set

| Reference | Branch | Commit | Files | Shared paths | Same bytes | Changed shared | Target only | Reference only |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `dimerry-unixnu-liuqin` | `main` | `c1302ca1f399` | 1153 | 978 | 886 | 92 | 28 | 175 |
| `liuqin-ipados27` | `liuqin-12g-1tb` | `01f6f5d627d7` | 278 | 225 | 130 | 95 | 781 | 53 |
| `onepluspad-2pro-macos` | `main` | `f54fbf6c57a8` | 2315 | 12 | 0 | 12 | 994 | 2303 |
| `unixnu-sheng` | `main` | `d08f67e108e3` | 784 | 241 | 6 | 235 | 765 | 543 |

A shared path with changed bytes is a candidate for review. It carries no merge decision by itself.

## Module-level gap summary

### `dimerry-unixnu-liuqin`

| Module | Changed shared | Target only | Reference only |
| --- | ---: | ---: | ---: |
| `"docs` | 0 | 1 | 0 |
| `.github` | 1 | 0 | 0 |
| `README.md` | 1 | 0 | 0 |
| `board.toml` | 1 | 0 | 0 |
| `ci` | 0 | 6 | 0 |
| `codemagic.yaml` | 0 | 1 | 0 |
| `docs` | 2 | 9 | 0 |
| `drivers` | 13 | 0 | 116 |
| `firmware` | 0 | 0 | 1 |
| `hal` | 1 | 0 | 1 |
| `installer` | 1 | 0 | 0 |
| `package` | 31 | 0 | 28 |
| `patches` | 0 | 0 | 5 |
| `porting.toml` | 1 | 0 | 0 |
| `proprietary-files.txt` | 1 | 0 | 0 |
| `reports` | 3 | 0 | 0 |
| `scripts` | 17 | 7 | 18 |
| `status` | 3 | 2 | 2 |
| `userland` | 15 | 2 | 4 |
| `variants` | 1 | 0 | 0 |

Changed-path sample

- `.github/workflows/porting-record.yml`
- `README.md`
- `board.toml`
- `docs/BUILD.md`
- `docs/INSTALL.md`
- `drivers/LiuqinAdreno/GpuLevelPolicy.h`
- `drivers/LiuqinAdreno/PongAdrenoPlatform.cpp`
- `drivers/LiuqinGpu/core/GpuDevice.cpp`
- `drivers/LiuqinGpu/core/GpuScheduler.cpp`
- `drivers/LiuqinGpu/core/GpuScheduler.h`
- `drivers/LiuqinGpu/tests/test_gpu_device.cpp`
- `drivers/QcomDwc3/QcomDwc3.cpp`
- `drivers/QcomDwc3/README.md`
- `drivers/ShengHidInput/NativeHidInput.cpp`
- `drivers/ShengHidInput/README.md`
- `drivers/ShengHidInput/test_power_key.py`
- `drivers/ShengHidInput/test_touch_send.py`
- `drivers/ShengUfs/NativeUfs.cpp`
- `hal/ShengAudioPlugIn.c`
- `installer/tablet/setup.py`

### `liuqin-ipados27`

| Module | Changed shared | Target only | Reference only |
| --- | ---: | ---: | ---: |
| `"docs` | 0 | 1 | 0 |
| `.github` | 1 | 1 | 2 |
| `.gitignore` | 1 | 0 | 0 |
| `AGENTS.md` | 1 | 0 | 0 |
| `README.md` | 1 | 0 | 0 |
| `board.toml` | 1 | 0 | 0 |
| `ci` | 0 | 6 | 0 |
| `codemagic.yaml` | 1 | 0 | 0 |
| `configs` | 0 | 2 | 1 |
| `docs` | 0 | 16 | 0 |
| `drivers` | 24 | 169 | 0 |
| `dts` | 1 | 0 | 0 |
| `feeds.toml` | 1 | 0 | 0 |
| `firmware` | 6 | 15 | 0 |
| `hal` | 1 | 1 | 1 |
| `installer` | 0 | 20 | 0 |
| `local.toml.example` | 1 | 0 | 0 |
| `package` | 39 | 107 | 5 |
| `patches` | 5 | 58 | 27 |
| `porting.toml` | 1 | 0 | 0 |
| `reports` | 0 | 4 | 0 |
| `scripts` | 7 | 82 | 17 |
| `soc` | 2 | 0 | 0 |
| `status` | 0 | 15 | 0 |
| `unixnu.lock` | 1 | 0 | 0 |
| `userland` | 0 | 282 | 0 |
| `variants` | 0 | 2 | 0 |

Changed-path sample

- `.github/workflows/porting-record.yml`
- `.gitignore`
- `AGENTS.md`
- `README.md`
- `board.toml`
- `codemagic.yaml`
- `drivers/LiuqinAdreno/LiuqinAdrenoPublish.cpp`
- `drivers/LiuqinAdreno/PongAdrenoCp.cpp`
- `drivers/LiuqinAdreno/PongAdrenoCp.h`
- `drivers/LiuqinAdreno/PongAdrenoPlatform.cpp`
- `drivers/LiuqinWifi/LiuqinWifiPlatform.cpp`
- `drivers/LiuqinWifi/ath11k/PongAth11k.c`
- `drivers/LiuqinWifi/ath11k/compat/PongCompat.h`
- `drivers/QcomDwc3/QcomDwc3.cpp`
- `drivers/QcomDwc3/QcomUcsi.h`
- `drivers/ShengHidInput/NativeHidInput.cpp`
- `drivers/ShengNovatekTouch/NOTICE`
- `drivers/ShengNovatekTouch/NvtProtocol.c`
- `drivers/ShengNovatekTouch/NvtProtocol.h`
- `drivers/ShengNovatekTouch/NvtTouchCore.c`

### `onepluspad-2pro-macos`

| Module | Changed shared | Target only | Reference only |
| --- | ---: | ---: | ---: |
| `"docs` | 0 | 1 | 0 |
| `.gitattributes` | 0 | 0 | 1 |
| `.github` | 0 | 2 | 9 |
| `.gitignore` | 1 | 0 | 0 |
| `AGENTS.md` | 1 | 0 | 0 |
| `CHANGELOG.en.md` | 0 | 0 | 1 |
| `CHANGELOG.md` | 0 | 0 | 1 |
| `CLAUDE.md` | 0 | 0 | 1 |
| `CONTRIBUTING.en.md` | 0 | 0 | 1 |
| `CONTRIBUTING.md` | 0 | 0 | 1 |
| `LICENSE` | 1 | 0 | 0 |
| `LICENSES` | 0 | 0 | 26 |
| `NOTICE` | 0 | 0 | 1 |
| `README.en.md` | 0 | 0 | 1 |
| `README.md` | 1 | 0 | 0 |
| `SECURITY.en.md` | 0 | 0 | 1 |
| `SECURITY.md` | 0 | 0 | 1 |
| `SPONSORS.md` | 0 | 0 | 1 |
| `VERSION` | 0 | 0 | 1 |
| `VERSION.license` | 0 | 0 | 1 |
| `board.toml` | 0 | 1 | 0 |
| `boards` | 0 | 0 | 5 |
| `boot` | 0 | 0 | 58 |
| `ci` | 0 | 6 | 0 |
| `codemagic.yaml` | 0 | 1 | 0 |
| `configs` | 0 | 3 | 0 |
| `docs` | 3 | 13 | 55 |
| `drivers` | 0 | 228 | 1154 |
| `dts` | 0 | 1 | 0 |
| `feeds.toml` | 0 | 1 | 0 |
| `firmware` | 0 | 29 | 392 |
| `hal` | 0 | 3 | 0 |
| `image` | 0 | 0 | 42 |
| `installer` | 0 | 20 | 0 |
| `kernel` | 0 | 0 | 245 |
| `local.toml.example` | 0 | 1 | 0 |
| `package` | 0 | 203 | 0 |
| `patches` | 0 | 71 | 0 |
| `pins` | 0 | 0 | 17 |
| `porting.toml` | 0 | 1 | 0 |
| `proprietary-files.txt` | 0 | 1 | 0 |
| `reports` | 0 | 7 | 0 |
| `scripts` | 0 | 94 | 0 |
| `soc` | 0 | 12 | 0 |
| `status` | 0 | 15 | 0 |
| `tests` | 0 | 0 | 78 |
| `tools` | 0 | 0 | 86 |
| `unixnu.lock` | 0 | 1 | 0 |
| `userland` | 5 | 277 | 123 |
| `variants` | 0 | 2 | 0 |

Changed-path sample

- `.gitignore`
- `AGENTS.md`
- `LICENSE`
- `README.md`
- `docs/AGENT-INSTALL.md`
- `docs/BUILD.md`
- `docs/INSTALL.md`
- `userland/osk/OskPolicy.h`
- `userland/osk/TouchKeyboard.m`
- `userland/osk/TouchKeys.h`
- `userland/osk/tests/osk_policy.cpp`
- `userland/osk/tests/touch_keys.cpp`

### `unixnu-sheng`

| Module | Changed shared | Target only | Reference only |
| --- | ---: | ---: | ---: |
| `"docs` | 0 | 1 | 0 |
| `.gitattributes` | 0 | 0 | 1 |
| `.github` | 2 | 0 | 2 |
| `.gitignore` | 1 | 0 | 0 |
| `.gitmodules` | 0 | 0 | 1 |
| `AGENTS.md` | 1 | 0 | 0 |
| `LICENSE` | 1 | 0 | 0 |
| `README.md` | 1 | 0 | 0 |
| `README.zh-CN.md` | 0 | 0 | 1 |
| `assets` | 0 | 0 | 2 |
| `board.toml` | 1 | 0 | 0 |
| `ci` | 0 | 6 | 0 |
| `codemagic.yaml` | 0 | 1 | 0 |
| `configs` | 0 | 3 | 7 |
| `docs` | 0 | 16 | 0 |
| `drivers` | 0 | 228 | 10 |
| `dts` | 0 | 1 | 1 |
| `feeds.toml` | 1 | 0 | 0 |
| `firmware` | 2 | 27 | 3 |
| `hal` | 3 | 0 | 1 |
| `installer` | 0 | 20 | 0 |
| `kits` | 0 | 0 | 1 |
| `local.toml.example` | 0 | 1 | 0 |
| `package` | 168 | 35 | 185 |
| `patches` | 32 | 39 | 1 |
| `porting.toml` | 1 | 0 | 0 |
| `proprietary-files.txt` | 1 | 0 | 0 |
| `reports` | 0 | 7 | 38 |
| `scripts` | 19 | 69 | 289 |
| `soc` | 0 | 12 | 0 |
| `status` | 0 | 15 | 0 |
| `unixnu.lock` | 1 | 0 | 0 |
| `userland` | 0 | 282 | 0 |
| `variants` | 0 | 2 | 0 |

Changed-path sample

- `.github/workflows/macos-lab.yml`
- `.github/workflows/porting-record.yml`
- `.gitignore`
- `AGENTS.md`
- `LICENSE`
- `README.md`
- `board.toml`
- `feeds.toml`
- `firmware/README.md`
- `firmware/bluetooth/manifest.json`
- `hal/Info.plist`
- `hal/ShengAudioPlugIn.c`
- `hal/ShengAudioVolume.h`
- `package/AdspFirmware.c`
- `package/AdspProbe.cpp`
- `package/AksDiagExport.h`
- `package/AppleARMBacklight.cpp`
- `package/AppsSmmuLock.h`
- `package/AudioProbe.cpp`
- `package/BacklightProbe.cpp`

## Commit-level trace

The JSON companion keeps the recent commit list and touched paths for every checkout. Use the upstream SHA as the provenance key in each proposed port record.

## Review boundary

- Direct file reuse requires matching hardware scope, ABI, and source lock.
- Shared-layer changes require an adapter or a forward-port patch with a test.
- Board, memory, panel, firmware and kernel-argument changes remain device-local.
- A reference-only path is rejected until its dependency graph and runtime owner are identified.
