# 基于 0.1.7 的充电测试版

私有充电测试构建记录（不面向公开发布）。

## 基线

- 上游仓库：`https://github.com/fangjiejiee/xiaomi-pad-6pro-2-macos`
- 发布标签：`0.1.7`
- 基线提交：`d51c107c16dc8278d7a3c838b8062084a268e4fb`
- 独立分支：`liuqin-macos-charge-test-0.1.7`
- 私有仓库：`https://github.com/fengyuany857-beep/xiaomi-pad-6pro-2-macos`（私有）

## 补丁来源

- 附件补丁：`liuqin-0.1.7-usb-input-limit.patch`
- 补丁 SHA-256：`55cbb58e8ef3ab6f9a4b4aeff1c36028139fae08d7df3816e83b505c52cfe033`
- 原补丁提交：`1ccd9c972b948cd147d41555a495e3f4dc34f87c`（本地充电补丁提交）
- 应用补丁后的本地提交见本分支历史。

补丁目的：当固件已报告 Type-C、PD 或 PPS 时，防止驱动依据旧的适配器类型发送普通电脑 USB 口的限流请求；不提高固件功率上限。

## 本次新增的 Codemagic 配置

未改动上游 `.github/workflows/` 或原构建脚本；新增：

- `codemagic.yaml`：Codemagic 私有 App `xiaomi-pad-6pro-2-macos`（`6b326abf2ec2fb6a1d469886`）使用的流水线（`runner-probe`、macOS 负载编译 `charge-test-macos`、Linux 打包 `charge-test-linux`、macOS 交叉打包 `charge-test-package`）。
- `ci/charge-test/liuqin-0.1.7-usb-input-limit.patch`：随附补丁原文件，用于来源记录。
- `ci/charge-test/verify-macos-build.py`：核对 `ShengBattmgr.c` 已重新编译并进入最终启动负载的脚本。
- `ci/charge-test/fetch-pack-artifact.py`：打包阶段取回并校验 macOS 阶段 `pack/0.1.7` 的脚本。
- `ci/charge-test/README.md`：本记录。

CI 密钥仅保存在 Codemagic 的保密环境变量组 `charge-test`（`CM_API_TOKEN`）中，不写入仓库。

## CI 流程说明

0.1.7 的 `scripts/build-mac.sh` 在 `system` 步骤前没有调用 `scripts/prepare-macos-install.py`，直接运行会缺少 `verified-root-OS/hashes.bin`。流水线不修改上游脚本，只在 `system` 前按上游手动流程补做：

```sh
python3 scripts/prepare-macos-install.py --page-size 16k
```

0.1.7 的 `unixnu` 在读取 `uefi-sheng/Resources/Configs/liuqin.toml` 后才执行 `[firmware].preflight`，而该文件由 `scripts/prepare-uefi-overlay.py` 复制，因此流水线在 `pack` 前按 `board.toml` 的顺序补跑 `prepare-uefi-overlay.py`、`build-liuqin-dtb.py`、`check-liuqin.py`（不改上游脚本）。其余仍使用 0.1.7 自带的 `scripts/build-mac.sh tools/sources/images/driver/system/pack 0.1.7`、`scripts/make-installer-pack.py` 与 `scripts/build-installer.py` 及固定依赖锁。

## P0 候选版 0.1.8

候选版沿用以上私有双阶段工作流。先运行 `charge-test-macos`，后在相同提交运行 `charge-test-package` 或 `charge-test-linux`。第一阶段验证内核、启动镜像和差分负载都包含本次编译的驱动，第二阶段从最终安装器中解包核对负载。旧的 0.1.7 中间包会被拒绝。实机验证前保持候选构建为私有，记录要求见 [P0 记录](../../docs/POWER-P0.md)。
