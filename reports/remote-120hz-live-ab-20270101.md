# 0.1.18 真机 bit 3 现场复测

## 采样条件

- 设备：Xiaomi Pad 6 Pro，macOS 27.3，Darwin 25.5.0
- 镜像版本：`0.1.18`
- 采样时间：2027-01-01 16:21–16:27 +08:00
- 采样方式：SSH 启动 `/usr/bin/log stream`，只保留 WindowServer 的 `liuqin-*` 行
- 触控：未注入合成事件，设备端连续滑动产生窗口

原始日志已保存在 `reports/raw/`。三份文件的 SHA-256 如下：

```text
remote-120hz-live-base-20270101-1621.log       92C2D97928F7581CAD9858CA861A320C7444D7107F3BB79B61FC2A659CB7237F
remote-120hz-live-bins-20270101-1624.log       D66C0197B0C57C176038CC585CE4E79471D755ADA2FEDAD1B0BCFDAD12D945A5
remote-120hz-live-base-after-bins-20270101-1626.log 0258CD8D4E88AB6C84BBEE81BA4E351E1DFF8BA3E1738FA44FE270E956AA3820
```

## 现场结果

### 前置 base，flags=0

两组 `liuqin-frame` 共 240 帧，平均 `submit_to_start_us=5868 µs`，`turn_copy_us=1804 µs`，晚帧比例为 53.75%。两组 `liuqin-compose` 的平均合成耗时为 5754.5 µs，合计 9974 个 pass。该段不是固定脚本回放，页面负载由现场滑动决定。

### bit 3，flags=0x8

四组 `liuqin-frame` 共 480 帧，平均 `submit_to_start_us=8177 µs`，`turn_copy_us=1724 µs`，晚帧比例为 37.29%。三组 `liuqin-compose` 的平均合成耗时为 7901.3 µs，合计 2938 个 pass。`liuqin-pass` 记录的 `cond=0`，原镜像没有 `empty_bin_candidates` 或 `empty_bin_enabled` 字段，因此无法证明有多少 pass 进入了条件读写路径。

### 回退 base，flags=0

回退后两组 `liuqin-frame` 共 240 帧，平均 `submit_to_start_us=10423.5 µs`，`turn_copy_us=1698 µs`，晚帧比例为 49.58%。这组的合成工作量和前置 base 不同，不能用于计算 bit 3 的净收益。

## 结论

三段采样的合成 pass 数量、页面状态和滑动节奏没有被脚本固定，方差足以掩盖 bit 3 的收益。当前证据只能确认 bit 3 在 0.1.18 上能被运行时开关打开，不能宣称它提升或降低了帧率。`turn_copy_us` 在三段都稳定在约 1.7–1.8 ms，长尾仍集中在提交后的排队和合成工作量。

下一轮需要固定同一页面和同一滑动节奏，采用 `base → bins → base`，每段至少 5 个 120 帧窗口。新镜像还应保留 `empty_bin_candidates` 与 `empty_bin_enabled` 字段，才能判断实际命中率。当前 flags 已恢复为 0。
