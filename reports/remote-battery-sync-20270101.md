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

同时在 `scripts/check-battery-reserve.py` 增加源码回归断言。

## 验证边界

- 已完成现场根因审计，确认当前运行镜像缺少该属性。
- 已完成 Windows 主机上的电池管理器编译运行测试，结果为 `USB SDP/CDP retry bound, PD and battery telemetry: PASS`。
- 已完成 Python 脚本语法检查和 `git diff --check`。
- 尚未把新内核负载启动到平板，因此修复后的 `pmset -g batt` 同步结果待下一次非破坏性 `fastboot boot` 验证。
