# 120 Hz 连续滑动采样后的合成差距分析

## 采样范围

本报告只分析 `evidence-swipe2-20270101-152159` 中的 WindowServer 日志。当前样本运行时 `liuqin` 图形 flags 为 `0x0`，没有启用条件读写实验。报告中的结论是源码和日志能直接支持的事实，候选优化仍需同一场景 A/B 实测。

## 已确认的事实

- 触控输入链路没有出现丢报或交接错误。HID 报告持续增长，`failed=0`，`missing=0`，`turn_late=0`。
- 转屏复制基本稳定在约 `1.7–1.9 ms`。它不是当前长尾的主要来源。
- GPU 采样期间没有热保护介入，活跃 DCVS level 为 9，忙碌度约 24–25%，`therm_cap=0`。
- 组合窗口的 `avg_us` 在 `2.152–17.704 ms` 之间。9 个连续聚合窗口中，`avg_us` 与 `passes` 的 Pearson 相关约为 `0.975`，与 `area_kpx` 的相关约为 `0.972`，与 draw groups 的相关约为 `0.960`。这说明长尾随合成工作量一起增长，不能只归因于触控或提交函数。
- 峰值窗口达到 `5505–5700` 个 pass、约 `8.4e9` 个像素面积、`26038–28054` 个 draw groups，合成均值为 `16.870–17.704 ms`。低负载窗口约 `1182–2131` 个 pass，合成均值为 `2.152–3.054 ms`。
- 所有窗口都记录为 `copied_targets=0`、`skipped=0`、`partial=0`、`saved_kib=0`。分桶中 `surf_copy=0`，主要目标是 `surf_lin` 和 `priv`。

## 结论修正

当前 `partial=0` 不能直接判定为脏区算法失效。源码中的部分拷贝优化要求颜色附件是 `_copied` 纹理，而本次 WindowServer 样本没有出现 `surf_copy`。因此扩大该路径的适用范围需要先证明表面布局、生命周期和同步都安全，暂不应直接改成无条件局部复制。

## 优先级清单

### P0，先做空 bin 条件读写 A/B

当前 `surf_lin` 分桶显示大量单颜色、无深度模板、无 resolve、LOAD+STORE pass，符合 `0032-tu-liuqin-pass-mode.patch` 的条件。源码已经提供 `kFlagEmptyBins`（bit 3）运行时开关，但本次采样的 `flags=0` 没有启用它。

建议使用同一滑动场景做 `base → flags=8 → base`，每组至少三轮。只有在合成均值或 `submit_to_start` 稳定下降、且无色序错误、窗口冻结、超时和回退时，才考虑改变默认策略。收益低于约 0.3 ms 或小于基线漂移时保持关闭。

### P1，减少 WindowServer 的 pass 数和全屏 pass

峰值窗口的 full pass 占比很高，`surf_lin` 和 `priv` 两类都在增长。下一步应使用已有的 `liuqin-pass` 分桶定位重复的全屏附件、重复 clear/store 和无法合并的 overlay pass。这里优先做公共层的附件状态复用和安全的 pass 合并，不能通过删掉同步或强行省略 store 来换取表面帧率。

### P1，受限深度的提交流水线原型

`userland/metal/backend/screen.cc` 的 `show()` 在每次提交后同步等待完成，然后才发送 `GpuMethodFrameDone`。这会把生产者推进和 GPU 完成绑定在一起。可研究最多两个在途 frame 的受限流水线，必须保留 frame、record 和 command buffer 的生命周期约束，并在资源不足或顺序异常时回退到当前同步路径。该项应排在空 bin A/B 之后。

### P2，GPU 唤醒预热

当前没有热保护证据。可以保留现有 DCVS 策略，增加一次触摸开始后的短时、可关闭预热，并只观察首个提交的 `submit_to_start_us`。不建议全局锁定最高频率，因为当前忙碌度不高，长期锁频会增加功耗并掩盖合成瓶颈。

## 暂不优先

- 暂不继续提高触控轮询或 SPI 参数，当前输入报告和交接指标没有显示输入侧瓶颈。
- 暂不扩大 `surf_copy` 局部拷贝条件，当前样本没有该类型目标，直接放宽会引入布局和同步风险。
- 暂不把 GPU 全局固定到最高档，现有证据先指向合成工作量和提交排队。

## 验证边界

本报告没有把任何候选项宣称为已验证的性能提升。电池同步修复仍是源码变更，平板当前运行的旧镜像尚未验证该修复。

## 本轮代码推进

为了让下一次实机 A/B 具备可审计的命中率，`Recording` 现在额外累计 `empty_bin_candidates` 和 `empty_bin_enabled`，并把两项写入 `liuqin-compose`。bit 3 关闭时只增加计数，不改变渲染路径。离线 `check-p8.py`、`check-p6.py` 和既有采样解析均已通过。

## 再审计，2027-01-01 16:14

对同一份原始日志再次按 120 帧分组后，显示交接共 10 组、1200 帧。有效帧的平均墙钟耗时约 10.315 ms，其中 `prepare` 约 41.5 µs、提交调用约 51.0 µs、提交到 GPU 开始约 8.268 ms、转屏复制约 1.761 ms。约 50.08% 的帧超过 8.333 ms，`turn_late=0`。这把当前长尾进一步定位到提交后排队和合成工作量，CPU 侧提交调用与转屏复制都不是主因。

同一段日志的合成聚合共 9 组，平均合成耗时约 8.929 ms，超预算比例约 38.43%。总 pass 数 29579，其中 `surf_lin` 7166 个、`priv` 22413 个。采样到的 pass GPU 时间中，`surf_lin` 约 5.944 ms/任务，`priv` 约 1.529 ms/任务。原镜像没有输出空 bin 计数，因此不能把 bit 3 的潜在收益写成已发生的收益。

### 上游边界审计

OnePlus Pad 2 Pro 参考分支的显示交接由另一套 Native GOP 交换协议管理，它可以在独立复制线程里安排交换，并依据该协议处理 surface 归还。当前 Liuqin 的 `GpuMethodFrameWait` 注释和实现都规定 NativeGOPPresenter 一次只交接一个 swap，`GpuBoFrame` 的源 surface 保持到对应 `FrameDone`。因此把上游的异步双帧实现直接移植到 `userland/metal/backend/screen.cc` 会越过当前 ABI 的生命周期约束，暂不采用。

### 下一轮只做两项真机单变量

1. `kern.unixnu_ws_priority=1`，确认 `kern.unixnu_ws_bypasses` 是否增长，并比较 `submit_to_start_us` 与晚帧比例。
2. `LIUQIN_METAL_FLAGS=8`，比较 `empty_bin_candidates`、`empty_bin_enabled`、`liuqin-pass` 的 `cond` 以及合成均值。若命中计数为零，停止扩大条件；若有命中但收益小于基线漂移，则保持关闭。

采样里的 GPU DCVS 行还显示 `level=9`、`busy=22–25%`、`touch=469`，同时 `disp_hint=0`、`disp_wake=0`、`disp_boost=0`、`therm_cap=0`。这说明触控启动 boost 已经生效，显示驱动没有额外的 display hint。它可以作为 P2 假设，但当前队列等待比 GPU 执行时间更突出，先不增加常驻 display boost，避免用功耗换取尚未证明的收益。

平板当前 Tailscale 节点离线，以上两项尚未取得新的真机 A/B 数据。源码和主机回归检查已经通过，不能据此宣称帧率或跟手性已经改善。
