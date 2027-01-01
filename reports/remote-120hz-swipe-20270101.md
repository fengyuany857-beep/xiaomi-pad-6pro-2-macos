# 远程滑动负载 120 Hz 证据

## 采集条件

- 目标设备是 Xiaomi Pad 6 Pro，macOS 27.3，构建号 `26C5035r`
- 采样窗口从 2027-01-01 15:21 开始，probe 运行 45 秒
- 采样通过 Tailscale SSH 完成，原始包保存在工作区外的 `liuqin-ssh-setup/evidence-swipe2-20270101-152159.tgz`
- 这轮窗口捕获到真实输入活动，`touch hid sent` 从 14810 增长到 16975，增量约 2165，`failed` 仍为 0

## 关键结果

WindowServer 的 TurnipMetal 日志在同一窗口出现了多组 120 帧聚合结果。

| 指标 | 结果 |
| --- | ---: |
| `liuqin-compose avg_us` 最大值 | 17704 |
| `liuqin-frame submit_to_start_us` 最大值 | 16601 |
| `liuqin-wall total_us` 最大值 | 18497 |
| `liuqin-frame late` 最大值 | 114 |
| `queue_late` 最大值 | 114 |
| `turn_copy_us` 范围 | 1706 到 1861 |
| `finish_us` 范围 | 72 到 556 |
| `invalid`、`missing`、`turn_late` | 全部为 0 |

有几组窗口的合成平均耗时分别为 13.60ms、17.70ms 和 16.87ms。对应的 `submit_to_start_us` 分别达到 15.52ms、16.60ms 和 11.20ms。合成恢复后，`submit_to_start_us` 回落到 2.79ms、1.93ms 和 0.93ms。

## 根因判断

这轮数据把卡顿位置收敛到 WindowServer 合成提交前后的排队阶段。

- 触控事件确实到达 HID，且没有失败计数增长
- `turn_copy_us` 基本稳定在约 1.7 到 1.9ms
- `finish_us` 仍然很小，GPU 命令完成本身不是主耗时
- `queue_late` 与 `submit_to_start_us` 同时升高，说明帧在提交后等待执行或等待合成队列释放
- GPU `busy` 达到 24% 到 25%，`therm_cap=0`，温度约 58 到 61 摄氏度，没有热降频证据
- `mfb lag` 和 `swap stats slow` 仍然为零，说明现有内核计数没有覆盖 WindowServer 合成队列的这段延迟

当前最可能的结构性原因是大面积滚动时合成工作量激增，随后 GPU 提交队列出现阶段性排队。DCVS 升频滞后仍可能放大首批延迟，但这轮证据首先指向合成提交路径。

## 结论边界

- 这轮已经证明滑动负载会产生超过 8.33ms 的合成和提交等待
- 这轮没有证明面板光学刷新率，也没有完成触控到光子的配对测量
- `gpu handoff over16_67` 在这轮采样中没有同步增长，因此它不是当前最灵敏的判据，`liuqin-frame` 和 `queue_late` 更直接

## 后续改动顺序

1. 先对合成提交路径增加阶段时间线和高水位统计，确认排队发生在提交前、提交后还是 GPU ring 等待
2. 再做编译期门控的 DCVS 预热实验，观察首批 `submit_to_start_us` 是否下降
3. 只有在合成队列延迟下降后仍存在触控滞后，才进入 HID 缓冲复用和发布批处理实验

当前不建议先提高 SPI 频率或全局锁定最高 GPU 档位。
