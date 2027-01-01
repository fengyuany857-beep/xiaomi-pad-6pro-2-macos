# 120 Hz 研究环境

这份说明把主机检查、macOS 构建环境和真机证据环境分开。Windows 主机可以运行静态检查、C/C++ host 回归和时间窗口 oracle，但不能提供 Apple SDK、Swift 编译器、WindowServer 或真实触控/显示链路。

## 当前主机

当前可复现的主机环境是 Windows 10 Enterprise LTSC 19044，工作区配套提供便携 Git、LLVM 18.1.8、WinLibs GCC 13.2 和 Python 3.13。运行：

```powershell
python scripts/check-dev-environment.py
```

这会列出实际使用的路径和版本。Windows host 回归仍然使用仓库内的编译器路径或已有 shim。Windows 上没有 Swift/Xcode 时，脚本会把 macOS 工具链标成 deferred，不会把它伪装成通过。

## macOS 构建环境

`.github/workflows/liuqin-120hz-probe.yml` 使用 GitHub Actions 的 `macos-26` runner，安装 Python 3.13，执行 `swift build`，生成并校验 `.app`、临时签名和 zip artifact。该 workflow 只验证源码、Swift 包和应用包可以构建，不能证明平板上的 120 Hz 稳定性。

在 GitHub 页面手动运行 workflow，或在已登录的 GitHub CLI 中运行：

```sh
gh workflow run liuqin-120hz-probe.yml --ref codex/120hz-supplement
gh run watch
```

有真实 Mac 时，完整镜像构建仍按 `docs/BUILD.md` 的 Xcode、磁盘空间和固定依赖要求执行。运行 `python scripts/check-dev-environment.py --strict-macos` 可以拒绝缺少 Swift 或 Xcode 的本机环境。

## 证据环境

只有 macOS probe 在实际目标平板上运行后，才会得到 WindowServer、DPU、HID、功耗和温度的现场数据。`tools/Liuqin120HzProbe` 默认只读采集，输出中包含 `monotonic_ns` 时间线、系统诊断、采样 CSV 和 manifest。证据分析器默认把缺少光学配对数据的端到端结论标成 `undetermined`。

## 已知限制

- Windows 上的 host 编译与静态检查不能替代 Apple ABI、WindowServer 和真实触控硬件。
- GitHub macOS runner 可以验证构建和打包，不能访问目标平板的 DPU 或 HID 设备。
- 只有拿到真实平板的采样包后，才进入 Phase 2 的策略门控和行为敏感优化。
