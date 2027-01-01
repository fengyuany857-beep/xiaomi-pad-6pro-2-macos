# Liuqin120HzProbe

这是给 Xiaomi Pad 6 Pro `liuqin` macOS 端使用的只读采集工具。它把 120 Hz 显示、触控 HID、GPU、温度、充电和系统环境证据集中到一个脱敏目录，并可打成 zip 回传。

## 在 macOS 上构建

需要 Swift 5.9 或更新版本。项目只提交源代码，不提交 `.build`、应用包或采集数据。

```sh
cd tools/Liuqin120HzProbe
chmod +x build.sh collect.command
./build.sh
```

要生成可双击的应用包并启动它，可以运行：

```sh
chmod +x make-app.sh
./make-app.sh
open dist/Liuqin120HzProbe.app
```

之后也可以双击 `dist/Liuqin120HzProbe.app`，或双击 `collect.command` 自动构建并启动。应用窗口会显示进度，完成后自动打开 Finder 结果目录。

## 运行

```sh
./.build/release/Liuqin120HzProbe --duration 30 --interval 100
```

默认在当前目录创建 `Liuqin120HzProbe-YYYYMMDD-HHMMSS` 和同名 zip。采集只读系统接口，不需要 `sudo`。`--duration` 支持 1 到 300 秒，`--interval` 支持 50 到 5000 毫秒。

如果希望输出到指定位置，可以使用 `--output /path/to/folder`。如需保留原始 `log show`，使用 `--keep-logs`，回传前请人工检查日志。使用 `--no-zip` 可以只生成目录。

## 复现动作

推荐 30 秒采集窗口。启动后保持桌面静止 5 秒，连续滑动 10 秒，再静止 5 秒。如果正在复现掉帧，在回传时附上复现动作和大致时间点。

工具默认脱敏序列号、UUID 和 MAC 地址。`system_profiler` 和 `ioreg` 仍可能包含设备专有字段，回传前请快速浏览输出目录。

## 输出说明

`samples.csv` 是逐样本记录，包含 `monotonic_ns`，可与内核日志中的 `mach_absolute_time` 派生时间线做区间对齐。`kern.unixnu_disp_diag` 和 `kern.unixnu_touch_diag` 是内核代理指标，无法单独证明光学端到端延迟。`manifest.json` 用于确认回传包完整性。`README.txt` 记录了采样范围和隐私检查步骤。

`.app` 使用临时 ad-hoc 签名，便于本机运行，不代表 Apple 公证。首次打开若被 Gatekeeper 拦截，请在系统设置中允许该应用，或从终端执行 `open dist/Liuqin120HzProbe.app`。
