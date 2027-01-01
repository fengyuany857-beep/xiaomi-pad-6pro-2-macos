# 远端电量同步审计

## 现场证据

通过 Tailscale SSH 在 `Xiaomi-Pad-6-Pro` 上同时读取了 PMIC 电池服务和 macOS 电源服务。

| 读取路径 | 电量 | 充电状态 | 电流 |
| --- | ---: | --- | ---: |
| `ShengBattery` / `IOPMPowerSource` | 43–45% | `IsCharging=Yes`, `ExternalConnected=Yes` | 约 4.0–4.2 A |
| `pmset -g batt` | 13% | `charging` | 未给出 |

`ShengBattery` 的 `BatteryData`、`CurrentCapacity`、`StateOfCharge` 和 `AppleRawCurrentCapacity` 会随 PMIC 读数增长，`pmset` 仍停留在旧快照。现场还确认 `ShengBattery` 没有发布 `AppleRawExternalConnected`。

## 根因

当前 `package/ShengBattery.cpp` 只发布了 `ExternalConnected` 和 `ExternalChargeCapable`。arm64 的 `powerd` 在判断电量是否允许上升时读取 `AppleRawExternalConnected`。缺少该属性时，系统用户态会把电池视为不具备可上升条件，形成驱动电量增长而系统电量继续下降或停留的分裂状态。

同源 `dimerry-unixnu-liuqin` 的现场记录已经把这个属性缺失与“充电时系统百分比不动”对应起来。本次现场数据与该差异一致。

## 修复

在 `ShengBattery::publish()` 的外接电源已知分支中增加

```cpp
flag("AppleRawExternalConnected", s.external);
```

该值绑定物理 PMIC 外接电源状态 `s.external`，不绑定低功率电源保护层的 `view.external`。这样弱电源仍可以触发系统电量同步，同时低电量保护仍可独立决定是否把系统视为由电池供电。

同时在 `scripts/check-battery-reserve.py` 增加源码回归断言。修复受启动参数 `battery-raw-external` 控制，默认值为 1，设为 0 时回到旧行为，便于出现兼容异常时回退。

## 验证边界

- 已完成现场根因审计，确认当前运行镜像缺少该属性。
- 已完成 Windows 主机上的电池管理器编译运行测试，结果为 `USB SDP/CDP retry bound, PD and battery telemetry: PASS`。
- 已完成 Python 脚本语法检查和 `git diff --check`。
- 尚未把新内核负载启动到平板，因此修复后的 `pmset -g batt` 同步结果待下一次非破坏性 `fastboot boot` 验证。

## 四状态验证计划

当前现场只完成了接电和持续充电状态的根因审计，旧镜像中 PMIC 读数增长而 `pmset` 不增长。新属性尚未随新内核启动到平板，因此不能把修复后的同步结果写成已验证。

下一轮应在同一启动中依次记录四个状态，并保存 `pmset -g batt`、`ioreg -l -w0 -c AppleSmartBattery`、`kern.unixnu_battery_diag` 和 `native_battery_raw` 的时间戳。

1. 接电但尚未形成充电合同。系统应显示外接状态，电量可以暂时不升。
2. 持续充电。PMIC 百分比上升时，`pmset` 的百分比应跟随上升，`IsCharging` 与电流方向一致。
3. 拔线。外接属性、充电状态和电量变化应在下一次刷新内回到放电路径。
4. 放电。电流为放电方向时，系统百分比只能下降或保持，不能被旧的外接快照拉高。

四状态真实设备结果待新内核启动后补齐。当前修复适合进入 0.1.19 候选，但发布前必须完成这四态验证。
