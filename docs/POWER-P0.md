# liuqin P0 充电与电源管理

适用设备为 Xiaomi Pad 6 Pro（SM8475、12 GB／256 GB、华星屏）。目标系统为原生 macOS 27.3（26C5035r）。本轮验证在 Codex Cloud 上完成，当前实机仍待检查。

## 任务状态与恢复入口

| 优先级 | 任务 | 状态 |
| --- | --- | --- |
| P0 | 固定 fork 与上游基线，下载并解包 0.1.5 / 0.1.7 | PASS |
| P0 | 核对本机固件属性、消除 USB 主机限流写入、分离输入与能力 | PASS（源代码与离线模型） |
| P0 | 测试异常响应、换算、拔插、保护逻辑，准备两段构建门禁 | PASS（离线） |
| P0 | 确认平板实际安装的镜像、运行内核和驱动标识 | NOT_TESTABLE |
| P0 | 在 Apple 芯片和完整 Xcode 的私有运行器编译、核验最终镜像 | NOT_TESTABLE（本次云端没有 macOS 运行器和 Codemagic 凭据） |
| P0 | 得到相同线缆、适配器和负载条件的独立仪表读数 | NOT_TESTABLE |
| P1 | 解释屏幕关闭、睡眠和关机充电差异，检查重连及常用功能 | NOT_TESTABLE |
| 暂缓 | 120 Hz、GPU 开发和其他功能 | 暂缓 |

开发分支为 `p0/liuqin-power-repair`，父提交为 fork 充电分支 `324bad6f449089bc6404ffb058214cacd7e0870f`。恢复时先检查该分支、Codemagic 两阶段产物与下文的实机记录表，不从已安装版本名推断运行时驱动。

## 版本与实际产物

| 对象 | 已验证依据 |
| --- | --- |
| 上游 0.1.5 `eaf13383f61505348e6181fea71dfb0087867f65` | 下载的 `installer.img` SHA-256 为 `d0a9d146977063b04cadf836849436b8ac446093268dd53573150be98894bf7f`。解包 Mach-O SHA-256 为 `d99566c289c5373e55614f4feda3ffdd7be55e24de3664ca9ceeb7f53bad9729`。 |
| 上游与 fork 共用的 0.1.7 标签 `d51c107c16dc8278d7a3c838b8062084a268e4fb` | 上游镜像 SHA-256 为 `e57333ea9df575922e7e0fdbd32bee7e646c2f23baf12a49920da04c2b7cce79`。解包 Mach-O SHA-256 为 `de0a440e02bd5500e8e86a62c82fb8515042c50e1a3f216bc20ce13a5f78fa8b`。 |
| 上游 `main` 和 `wifi-full-stack` | 两者指向 `f0cc51adf80bca60624cd3bc4a37c3a00c65fa00`。这三份上游快照的 ShengBattmgr、ShengBattery 与 status 补丁一致。 |
| fork 现有充电补丁 | 功能提交 `3e7dd82921bc62477fdf72aa698827749552d312`，其后为 CI 调整。充电分支的标签、版本字符串与上游相同，fork 没有 GitHub Release 或 Actions 充电产物。现有私有 Codemagic 包和设备端镜像仍待匹配。 |
| 构建依赖 | UniXNU `733ec93c4b6e41e9b08eef71c7062a9f4758418f`，uefi-sheng `f8cd5789f33614fabee0901fbb512b050efbaa58`，ErhaiStatus `ca105278565a7bbdecfa836737e0003fbe9a3614`。SoC 本地源由 `feeds.toml` 指定，XNU 与其他源由 `unixnu.lock` 固定。源码锁与候选配置沿用原工作流。 |

验证旧产物时先核对下载字节与发布清单，再从安装器的两个 Zstandard 帧提取 `pack.json` 和成员。按清单的 Apple IPSW 字节范围取参考内核，解压并核对参考 SHA-256 `d1003b5143ffd88439b4d45b6017f587171cfe6855660bed05370a2ea5db9fe9`，再用它解码 `payload.zst` 并检查 FAT 内的 Mach-O 和 MiPadTools 附加包。两个发布包的成员与负载哈希均吻合，内核中均找到 PMIC GLINK 电池相关标识，包内启动参数均有 `adsp=2 battery=1`，无 `charge-auth` 或 `usb-sdp-ma`。镜像中存在相关字节只说明代码进入了发布负载。

[上游发布页](https://github.com/fangjiejiee/xiaomi-pad-6pro-2-macos/releases) · [锁定的 UniXNU](https://github.com/UniXNU/UniXNU/tree/733ec93c4b6e41e9b08eef71c7062a9f4758418f) · [锁定的 UEFI](https://github.com/UniXNU/uefi-sheng/tree/f8cd5789f33614fabee0901fbb512b050efbaa58)

## 根因与证据

| 假设 | 支持证据 | 反证和未决问题 |
| --- | --- | --- |
| 菜单栏显示的约 5 W 可能来自能力回退 | ShengBattery 用 USB 电压、电流算 `SystemPowerIn`。旧 MiPadTools 在该值缺失或为零时从 `AdapterDetails.Watts` 获得 `Input`。旧适配器能力又允许以 `USB_VOLT_NOW × USB_CURR_MAX` 或当前电流估算，或直接读旧板级编号。 | 旧界面若读到正的 `SystemPowerIn`，5 W 可能是固件遥测。在没有当时的 IORegistry、原始属性和电表读数时，无法判定是哪条路径。 |
| 固件属性错位造成错误的充电诊断 | Xiaomi 同机型源的 XM 编号与移植中的 sheng 编号不同。旧 `0x33` 是无线发送 MAC 低位，旧 `0x2a` 是快充类型，旧 `0x18` 是充电泵总线电流。旧值即使返回成功也不含原先声明的语义。 | 这些字段通常是只读，单凭错位不能证明物理充电被暂停。闭源固件运行版本仍需真机对照。 |
| 平板确实处于低电量且系统功耗超过可用输入 | 历史启动 10、11、19 等记录过 USB 接电脑时亮屏放电，启动 13 报告过熄屏后净流入。上述记录是板载遥测，仍表明在低输入条件下系统负载可以决定电流方向。 | 当前适配器和线材不同，未知实际 PD 合同及功率。低电量也可能来自无效属性或错误版本。 |
| 旧 USB 限流写入干扰了协商 | 0.1.5 / 0.1.7 从属性 7 优先取类型，可能用 SDP/CDP 档位写 `USB_SET/5`。fork 补丁要求在线及 `USB_TYPE`，在存在属性 7 时要求一致，并取消收到通知后的排队写入。补丁仍允许限流读取失败时发写入，且默认 SDP 为 900 mA，CDP 为 1500 mA。 | 同机型 Android 判断数据类型使用属性 7，通用属性 6 没有映射为 USB 分类。旧写入是否在这台设备被固件接受，以及是否引起退档，均缺现场回包或表计。 |
| 电量 1% 是 SOC 换算、陈旧样本或真实低电量 | 同机型 Android 和 Linux 都用百分之一百分点的属性 4。早期代码会把无效属性 4 当作已知，并用不兼容的两组板级属性兜底。新 C 测试显示合法值 100 应转换为 1%，失败回复应使该轮 SOC 无效。 | 正确的 1% 同样可能长期出现。需对照原厂 Android 的 SOC 和充电计量。历史 82% 对应剩余电量属性原值 5，单个样本既不能证明单位是 mAh，也不能确立有效容量。 |
| USB PD/PPS 或 Xiaomi 私有快充进入低功率 | Android 同时检查真实类型、PD 验证与功率能力，将这三者用于快充级别。UCSI 的初始化、适配器和线缆、热限制、固件输入暂停与 Android 用户空间策略均可能影响现场。 | 120 W 标签不能确定本机上限或当时的合同。还缺少始于同一充电器的 Android 与 macOS 对照。未经同机型验证，不采用 120 Hz 分支开启的 sheng 认证配置。 |

证据来源：[MiCode liuqin-t-oss qti_battery_charger.c](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/blob/eb49e10028e27fa98856cb5e458c0f0ec5b4554e/drivers/power/supply/qti_battery_charger.c) · [Linux qcom_battmgr](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/power/supply/qcom_battmgr.c) · [ErhaiStatus 采样逻辑](https://github.com/yzddmr6/ErhaiStatus/blob/ca105278565a7bbdecfa836737e0003fbe9a3614/src/SystemMetrics.m) · [既往启动记录](../reports/ram-starts.md)

## 属性与本轮决策

1. **通信。** 板级探针启动 ADSP，`QcomGlink` 使用 SMEM FIFO、远端意图和接收回调。电池服务在 `PMIC_RTR_ADSP_APPS` 上轮询所有者 32778，UCSI 使用同一通道上的 32779。继续使用串行请求、属性号与操作码匹配、2 秒超时和定时回读。接入变化期间丢弃该轮电源状态，常规电池通知只要求刷新。协议没有请求序列号，完全相同属性跨两轮的迟到响应仍需实机评估。
2. **标准属性。** 电池 GET `0x30` 读取状态、SOC、原始 µV/µA、温度与容量。Android 的 `BATT_CONSTANT_CURRENT` 插入点与 Linux 的 shifted ABI 一致，温度为 0.01 °C，容量属性按电源框架 µAh 转 mAh。保留既往实机依据的电池电流符号转换（充电为正）。无效或超时采样不会把未知 SOC 发布为 0%，已存在的系统容量值由有效位标记为陈旧，MiPadTools 不显示该陈旧百分比。低电量保护继续用有效的 SOC、电压和电流，保持 10% 警告、符合原条件时 2% 紧急睡眠。
3. **输入与分类。** USB GET `0x32` 下，`BmUsbVoltage=1` 与 `BmUsbCurrent=3` 是固件报告的 VBUS 电压与输入电流，乘积属于估算输入；`BmUsbMax=4` 是报告的电流能力，`BmUsbLimit=5` 是限流报告；属性 7 是后备适配器分类，属性 6 供原始诊断。输入遥测无效时菜单栏显示缺失，零输入仍是有效样本。电池净功率来自电池电压与有符号电流，整机功耗是差值估算，包含转换损耗。适配器能力单独展示，源于 `BmPowerMax` 或电流能力属性。
4. **Xiaomi 板级 GET `0x50`。** `BmRealType=0x06`、`BmPdVerified=0x13`、`BmInputSuspend=0x25`、`BmPowerMax=0x2c`。两个电量计的剩余和满电字段为 `0x78/0x79` 与 `0x98/0x99`，用低频诊断读取，不计算 SOC。认证主位 `0x03`、从位 `0x8b`；板载返回缺失不推导认证失败或成功。暂停时不会显示在充电，保留固件设定。
5. **控制边界。** 候选不发送 USB 输入限流写入，将协商与电流管理交给现有固件。旧 `usb-sdp-ma` 参数不再生效。Android 的 SDP/PD 写入入口只有在上层明确给出电流时才调用，不能证明应搬用该策略。此改动可能降低特定电脑数据口的供电表现，需要实机 A/B。现有 UCSI 数据角色流程与固件保护继续运行。未移植 sheng 或一加设备的认证、充电泵和电气参数。
6. **睡眠与关机。** 屏幕熄灭、平台睡眠和关机分别走显示、`LiuqinSleep`、`BootPower` 路径。退出 macOS 驱动后，关机充电取决于板级固件。记录这三种模式各自的净充电和恢复能力。仅通过软件压力测试不能推定热保护真实触发或关机仍在充电。

同机型 Dimerry `9b65699` 是移植起点，其设备文件也使用 ADSP 与 IOPMPowerSource。同机型 iPadOS 分支 `01f6f5d6` 沿用了 sheng 板级编号。UniXNU-sheng `10ff2171` 的保护状态与外接电源处理可对照，板级编号属于 SM8550 固件。OnePlus Pad 2 Pro 的 `c5dee36` 提供了 macOS pack/bank、遥测发布与低电量模型，PPS 和 SUPERVOOC 控制使用另一块主板。主线 Linux 采用类似的串行 GLINK、标准和 shifted 属性表与 UCSI 分工；Xiaomi 私有板级字段以同机型源码优先。

[Dimerry 同机型](https://github.com/Dimerry/UniXNU-liuqin/tree/9b6569992e1ef0d4eeb4f1e7d5c2e8fbe097d4d1) · [同机型 iPadOS 电池驱动](https://github.com/1696108518/UniXNU-liuqin-ipados27/blob/01f6f5d627d7137eef87da12d4a6f2158bcf05c7/package/ShengBattmgr.c) · [UniXNU-sheng 电池驱动](https://github.com/UniXNU/UniXNU-sheng/blob/10ff21718285eb188870e6d63751f861203697f8/package/ShengBattmgr.c) · [一加电源实现](https://github.com/yzddmr6/onepluspad-2pro-macos/tree/c5dee36fa8637bc6b558168fc0609f5ae8750547/drivers/soc/power) · [Linux UCSI](https://github.com/torvalds/linux/blob/a79543c10b2022bbe6bc557a4c2f945f3b959e9e/drivers/usb/typec/ucsi/ucsi_glink.c)

## 构建与独立验收

在私有 Codemagic 项目，从候选提交运行 `charge-test-macos`，待完成后在同一提交运行 `charge-test-package` 或 `charge-test-linux`。候选私有版本为 `0.1.8`。运行器需 Apple 芯片、完整 Xcode 26.6 和约 120 GB 空间。两个阶段应使用同一个完整 Git 提交。第一阶段需校验编译来源、归档成员、最终 Mach-O、真实启动镜像 FAT、MiPadTools 及解码后的差分负载。第二阶段在最终安装镜像中重新解包并匹配该负载与其种子，然后输出哈希。无实际产物时，静态工作流检查不计作构建通过。

[构建依赖与命令](BUILD.md) · [第一阶段和安装器的验证器](../ci/charge-test/verify-macos-build.py) · [Codemagic 工作流](../codemagic.yaml)

| 项目 | 结果 |
| --- | --- |
| 合成固件回复、分类、重连、换算、错误与超时 | PASS，`python3.13 scripts/check-usb-input-limit.py`，启用了未定义行为检测 |
| 低电量、状态采集、睡眠、热限频原测试 | PASS，依次为 18、142、126546、25 个检查 |
| ErhaiStatus 固定提交上依次应用全部补丁 | PASS；AppKit 编译及本机渲染为 NOT_TESTABLE |
| Codemagic YAML 与各步骤 shell 语法 | PASS；macOS 构建及候选安装镜像的实物核验为 NOT_TESTABLE |
| 上游两个公开安装产物的解包与哈希 | PASS；还验证了错误的负载哈希、成员哈希及版本会被拒绝。平板当前安装产物的身份为 INCONCLUSIVE |
| 两次独立目录编译及 Darwin 静态归档读取 | PASS；GCC 14.2 的 Linux 主机测试程序与 Zig 0.15.2 的 arm64 Mach-O 电池核心对象均逐字节一致 |
| 台式机 USB 回归、真实 PD/PPS 合同、正净充电、SOC 回升、电源保护、睡眠与关机充电、桌面功能回归 | NOT_TESTABLE |

## 最小实机验证、停止条件与回退

1. **当前状态只采只读证据。** 若平板已开机且操作安全，记录时间、适配器型号、端口、线缆、屏幕和负载。用 `sysctl -n kern.unixnu_charger_diag` 保存 battery、battery-raw、charger 与认证行，用 `ioreg -r -c ShengBattery -l -w 0` 记录电源数据及 `LiuqinBattmgrRevision`、`LiuqinPowerRevision`（旧版可能没有）。核对安装包完整哈希、Codemagic 构建号、启动参数。若外接屏或线缆会增加负载，先记录其影响。使用支持数据透明和目标协议的外部电表，记录直连与电表串接的区别。
2. **先看净能量，再扩大范围。** 在充电器直连、机器无重负载时，记录稳定期间的 USB 表计电压、电流和功率、固件 USB 读数、带符号电池电流、温度、SOC 和可用的 mAh。亮屏与熄屏分别记录。在设备安全后同一套充电器、端口、线缆和近似温度下记录原厂 Android 基线。以连续正电池电流、SOC 或可靠容量持续上升为充入证据，表计输入用于独立交叉核对。电表单独不能测量系统与电池之间的能量分配。
3. **电量及恢复条件确认后再考虑启动。** 初始报告 1% 时停止拔插压力测试、睡眠唤醒、重启与刷写。先从稳定供电、独立证据确认余量、备份、可用恢复通道及原镜像哈希。负责人明确批准每轮硬件运行后，核对安装状态、Data 种子和设备参数兼容性，从候选 RAM 启动镜像作非破坏性 A/B。安装器的更新动作、分区写入、槽位变更和清除分别需要授权。供电掉线、温升异常、SOC 继续下降或设备诊断出现未预期的故障时立即结束测试。
4. **安全验证通过后覆盖边界。** 先测普通 PD 充电器，再测兼容的 PPS 和 Xiaomi 原装适配器，记录合同和是否经过认证。记录各端口数据功能、连接和重连。随后验证静置、亮屏、熄屏、睡眠、唤醒及经授权的关机充电。对照原有显示、触控、盖板、声音、Wi‑Fi、蓝牙和存储。异常充电测试禁止人为绕过保护或强制升压。
5. **回退。** 首选停止候选 RAM 启动并在获批且供电稳定时回到原已知镜像。保留本次候选、实际运行基线和设备特定安装信息的哈希。已安装状态的回退会受版本选择和数据格式约束，先验证原镜像、备份可恢复性及恢复通道，再由机主单独批准任何写入。供电不稳时保留当前状态并由机主安排原厂充电或检修。
