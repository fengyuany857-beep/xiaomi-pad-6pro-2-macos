# 远程平板 120 Hz 基线

## 采集条件

- 目标设备是 Xiaomi Pad 6 Pro，Snapdragon 8+ Gen 1，约 10.97 GiB 内存
- 系统是 macOS 27.3，构建号 `26C5035r`
- 采集时间是 2027-01-01 14:57，动态窗口 30 秒，采样间隔参数 100 ms
- probe 通过 Tailscale SSH 传输并在平板本地运行
- 采集过程没有修改启动参数、分区或运行时策略
- 原始包保存在工作区外的 `liuqin-ssh-setup/evidence-remote-20270101-145701.tgz`

## 显示和 GPU 结果

WindowServer 的 TurnipMetal 聚合日志提供了两组每批 120 帧的计数。

| 指标 | 第一组 | 第二组 |
| --- | ---: | ---: |
| `liuqin-frame n` | 120 | 120 |
| `invalid`、`missing` | 0、0 | 0、0 |
| `late`、`queue_late`、`turn_late` | 0、0、0 | 0、0、0 |
| `prepare_us` | 44 | 44 |
| `submit_to_start_us` | 1034 | 1064 |
| `turn_copy_us` | 1925 | 1923 |
| `finish_us` | 76 | 72 |
| `liuqin-wall total_us` | 3080 | 3103 |

这两组日志的总链路时间约为 3.08 到 3.10 ms，低于 8.33 ms 的单帧预算。它证明这两个聚合窗口内没有记录到迟到、缺帧或无效帧。`n=120` 是驱动聚合窗口计数，不能单独证明面板光学刷新率就是 120 Hz。

内核显示计数在 30 秒窗口内保持 `mfb lag` 全零，`swap stats` 的 `not_ready=0`、`slow=0`、`longest=0us`。累计的 `[gpu handoff] over16_67=30961` 在采集窗口内没有增长，说明这次空闲基线没有产生新的超 16.67 ms handoff。

## 触控和功耗结果

- `[touch hid] sent=14781 stationary=11263 failed=0`
- 采集窗口内触控计数没有增长，说明这轮没有形成真实手指滑动负载
- 采集期间电池约 13%，设备处于充电状态
- `pmset -g therm` 没有记录 thermal warning 或 performance warning
- `gpu dcvs` 的 `failed=0`，`therm_cap=0`

## 结论边界

- 这是一份空闲和轻负载基线，显示链路当前没有可见的内核慢帧计数增长
- 这份数据支持继续保留当前默认策略，并优先补充真实滑动负载下的配对证据
- 这份数据不能证明连续 120 Hz、有效触控 120 Hz 或触控到光子延迟
- `system_profiler SPDisplaysDataType` 在当前移植系统中没有返回面板模式，因此仍缺少直接的显示模式与光学帧时间戳

## 下一步

在平板上执行一次真实的连续滑动，同时运行 30 秒 probe。下一轮需要看到 `touch hid` 计数增长，并把 `liuqin-frame`、`gpu handoff` 和 HID 时间线放在同一个窗口中。只有在该窗口复现迟到或超 8.33 ms，才考虑启用门控的调度或 HID 优化。
