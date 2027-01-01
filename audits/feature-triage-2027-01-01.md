# 跨分支特性分诊与裁剪

## 审计边界

目标项目固定在 `codex/120hz-supplement` 的 `0bf1b0fdff95b26317cd93bfc12d771b40965c5c`。运行目标是 macOS 27.3 和 `liuqin` 的 SM8475、Adreno 730、12 GB + 256 GB CSOT 设备。Windows 10 仅用于主机脚本、静态检查和交叉准备。

参考集和路径级统计见 [diff-audit-2027-01-01.md](diff-audit-2027-01-01.md)，机器可读结果见同名 JSON。审计时没有整仓复制，也没有修改 `unixnu.lock`、SoC 源、固件文件或设备树。

## 结构与依赖差距

| 参考 | 作用 | 关键差距 | 结论 |
| --- | --- | --- | --- |
| `Dimerry/UniXNU-liuqin` `main` `c1302ca1f399` | 同机型同格式基线 | 目标路径重叠 978 个，其中 886 个字节相同。`unixnu.lock` 与目标一致。参考分支包含更多 12 GB、显示、触控恢复和设备记录变更。 | 作为最高优先级同源参照。按提交挑选，设备配置保持本地。 |
| `1696108518/UniXNU-liuqin-ipados27` `liuqin-12g-1tb` `01f6f5d627d7` | 同机型异构容量和 iPadOS 变体 | 目标路径重叠 225 个，其中 95 个内容不同。容量、数据卷和部分依赖锁不同，包含针对 Adreno 730 的稳定性提交。 | 只引入明确可隔离的算法或参数。容量、固件和启动参数必须重做映射。 |
| `yzddmr6/onepluspad-2pro-macos` `main` `f54fbf6c57a8` | 异构 SM8750、Adreno 830 和 OnePlus DPU 参照 | 只有 12 个同路径文件，全部内容不同。DPU、面板、功耗和固件依赖均属于另一块板。 | 只保留接口思想和测试方法。舍弃硬件寄存器、DPU 时序、面板参数和板级配置。 |
| `UniXNU/UniXNU-sheng` `main` `d08f67e108e3` | 公共 sheng 层和多层显示参照 | SoC 锁定为 SM8550，目标是 SM8475。目标路径重叠 241 个，只有 6 个字节相同。 | 只能通过公共 ABI 和锁定版本逐项前向移植。不能直接更新目标核心。 |

## 按提交粒度的候选清单

| 来源提交 | 主题 | 分诊 | 处理 |
| --- | --- | --- | --- |
| `1696108518/UniXNU-liuqin-ipados27@fc2c363d4bd9291c73b7945aaf3d9e1cfa4950e4` | `gpu-prime=0`，关闭后台 shader priming | 可复用，行为敏感 | 以环境变量 gate 前向移植。默认不改变现状，`LIUQIN_GPU_PRIME=0` 生成 `gpu-prime=0`，`1` 明确恢复。回退路径是取消变量或设置 `auto`。 |
| `1696108518/UniXNU-liuqin-ipados27@41a50b8` | Adreno 730 的 `ir3-debug=noaliastex` 和 `platform-sleep=1` | 降级保留 | `ir3-debug=noaliastex` 已在目标板级配置中存在。`platform-sleep=1` 未在目标默认配置启用，保留为真机睡眠回归候选，不直接合入。 |
| `1696108518/UniXNU-liuqin-ipados27@61dc03b`、`@5ef9e0f` | GPU DCVS 和轮询修正 | 已适配 | 目标已有 `GpuLevelPolicy.h` 与 `PongAdrenoPlatform.cpp` 的 120 Hz 轮询策略。当前提交 `832ede0` 延续同一接口并补充诊断，因此不重复移植。 |
| `Dimerry/UniXNU-liuqin@eb506a2` | 混合 120 Hz、TurnipMetal、唤醒和音频的一次性大提交 | 需拆分重构 | 变更跨越 52 个文件，耦合了设备配置、GPU、触控、音频和补丁。已经拆出的 GPU DCVS 和触控诊断按独立提交维护，其余不整批引入。 |
| `Dimerry/UniXNU-liuqin@8787d20` | 睡眠和显示唤醒后的触控恢复 | 需重构适配 | 涉及 `TouchProbe`、睡眠状态和 reload 协议。需要 macOS 真机睡眠唤醒证据后再拆成独立补丁。 |
| `Dimerry/UniXNU-liuqin@9a017ab` | CPU 复制前等待 GPU 完成 | 需重构适配 | 需要与当前显示交接、fence 和线性回退路径共同验证。先保留为显示回归候选，不改变当前所有权语义。 |
| `yzddmr6/onepluspad-2pro-macos@2dda25775faa2bc4e2a0eede580716e78382024c` | DPU 告知 macOS 实际面板刷新率 | 彻底舍弃当前移植 | 实现依赖 `Sm8750Dpu` 的专用类、模式表和 panel wake 流程。目标设备使用 SM8475 的不同显示栈，直接移植会引入错误寄存器和接口。 |
| `yzddmr6/onepluspad-2pro-macos@e7d792e` | 删除触控坐标旋转 | 彻底舍弃当前移植 | 目标项目的面板、触控方向和 macOS patch 约定不同，不能用异构机型的假设替换。 |
| `UniXNU/UniXNU-sheng@611012b11eaf63c5c9631144757cf74af945e759` | 区分 motion submit 和 panel latch | 需重构适配 | 依赖 SM8550 DPU frontend 和较新的公共层。可以借鉴指标命名，必须等公共 ABI 锁定后再做 forward-port。 |
| `1696108518/UniXNU-liuqin-ipados27@d8809fb` | thermal-cap CPU/GPU 限制 | 降级保留 | 可能改善长时间稳定性，却会改变 120 Hz 性能边界。只保留 host 单元测试和参数研究，暂不改变默认温控。 |

## 当前落地的增量移植

本轮选择 `fc2c363` 作为唯一可在当前环境安全落地的功能。原提交直接修改 `board.toml`，目标项目改成了公共 gate，避免污染跟踪配置和 8 GB 变体。

- `scripts/liuqin_variant.py` 增加 `LIUQIN_GPU_PRIME` 的 `0`、`1`、`auto` 和未设置状态。
- `scripts/package.sh` 在需要时生成临时 board overlay，跟踪的 `board.toml` 保持不变。
- `scripts/check-feature-gates.py` 验证默认回退、显式关闭、显式开启和非法值拒绝。
- 默认构建路径没有新增 `gpu-prime` 参数，因此主干行为保持原样。

## 回归与回滚

移植前的目标提交是 `0bf1b0f`。移植提交只改变 gate 和审计记录。回滚时删除该单个提交即可，或在构建前取消 `LIUQIN_GPU_PRIME`。不需要改 slot、擦除数据或替换固件。

Windows 主机已通过 GPU 档位、触控发送、电源键描述符和 frame120 静态检查。它们只能证明脚本和接口约束，不能证明 macOS 真机持续 120 Hz、触控 120 Hz 或睡眠唤醒。真机验证仍需记录实际 panel latch、touch HID timestamp、GPU queue、温度和功耗。
