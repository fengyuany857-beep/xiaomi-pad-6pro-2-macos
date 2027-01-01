# 增量移植溯源与冲突记录

## Round 1

| 项目 | 记录 |
| --- | --- |
| 来源仓库 | `https://github.com/1696108518/UniXNU-liuqin-ipados27.git` |
| 来源分支 | `liuqin-12g-1tb` |
| 来源提交 | `fc2c363d4bd9291c73b7945aaf3d9e1cfa4950e4` |
| 来源主题 | `fix(liuqin): disable AdrenoMetal background shader priming (gpu-prime=0)` |
| 目标基线 | `0bf1b0fdff95b26317cd93bfc12d771b40965c5c` |
| 移植方式 | forward-port，提取一项 board 参数并改造为公共 gate |
| 目标改动 | `scripts/liuqin_variant.py`、`scripts/package.sh`、`scripts/check-feature-gates.py` |
| 冲突消解 | 来源是静态 `board.toml` 单行修改。目标有 12 GB 默认板和 8 GB overlay 工作流，因此改为 overlay 生成，不直接覆盖跟踪配置。 |
| 默认行为 | 保持目标原有行为，未设置 `LIUQIN_GPU_PRIME` 时不产生该参数。 |
| 关闭路径 | `LIUQIN_GPU_PRIME=0` |
| 恢复路径 | `LIUQIN_GPU_PRIME=1`，或取消变量使用原有默认值 |
| 回滚 | 删除本轮移植提交即可 |

## 验证记录

- `python scripts/check-feature-gates.py` 通过。
- `python -m py_compile scripts/liuqin_variant.py scripts/check-feature-gates.py scripts/run-diff-audit.py` 通过。
- `git diff --check` 通过。
- 既有 `check-gpu-levels.py`、`test_touch_send.py`、`test_power_key.py` 和 `check-frame120-touch.py` 在本轮改动后仍通过。
- Windows 主机的 sanitizer 运行使用兼容 shim 去除了不可用的 GNU ASan/UBSan 链接参数。这个限制已经记录在现有交接文档，不能替代 macOS 真机回归。

## 暂不移植的提交

OnePlus DPU 提交 `2dda257`、同机型触控唤醒提交 `8787d20`、CPU 复制等待 GPU 提交 `9a017ab` 和公共 sheng motion 提交 `611012b` 均保留原 SHA 与理由，未生成工作树改动。它们进入下一轮的前置条件是接口锁定、冲突演练和 macOS 真机指标。
