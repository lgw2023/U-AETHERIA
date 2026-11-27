# 本地 Codex：ART-W06 栖光 C03 原生样本

**日期：** 2026-11-27 · **任务：** [Issue #97](https://github.com/lgw2023/U-AETHERIA/issues/97) · **分支：** `art/qiguang-native-sample-20261127`。

本机执行结果见[阶段报告](../../quality/qiguang-native-sample-c03-r01-2026-11-27.md)，最终受测与合并提交见 [PR #99](https://github.com/lgw2023/U-AETHERIA/pull/99)。以下保留原任务以供复现。

## 可直接粘贴的简版任务

```text
请接续 U-AETHERIA Issue #97，完成 ART-W06 栖光 C03 原生样本的 macOS 编译、原件审阅、回写与合并。先读最新 AGENTS.md、CONTRIBUTING.md、本提示词和 qiguang-native-sample-production-brief.md，核对 main 与阶段 PR；启动基线为 0da802af2180a61f7af492335640ee83b2f0b762。#95/#94 与 R02 #93/#92 已验收完成，保留结论及并行 A9/DeepSeek 更新。

代码已提供独立 QiguangNativeSample、素材准备器及原生驱动，复用原来的 WorkshopPlayer/PortraitView。用本机已验收的全身八表情、八半身和 R02 原图目录准备仓库外 sample.json：43 路/42 个唯一 PNG，E02 与 P00 同字节，完整轮27图/32段/8360ms，P03可缺。原件只能逐字节复制，时序从现有网页 core 导出；修复实际发现的问题，不重做已验收图稿。

先运行合成原生专项，再运行原件专项；实际查看186×248pt窗口、全/半身各八表情、浅深底1×/2×离屏图和完整轮。核对B06阅读1600ms、P04回视400ms、M01/M02各120ms、末段P00300ms，自然结束/Stop/减少动态/隐藏恢复均静止，改选及失败换源无旧帧回闪，退出零活动计时器。正常计时不插截图；记录真实backing scale，离屏2×不算物理2×。自动结果与原画目视分别登记。

更新阶段MD/JSON、brief、导航及Issue/PR，保留输入摘要、真实事件/PNG、配置与实测、缓存和退出结果。先完成DCO提交，再在最终干净head执行git diff --check、public_guard和python3 scripts/local_checks.py；四组全0、SHA一致且原画专项通过后按既有授权转正合并并关闭#97。使用当前账户与可写独立检出，Actions保持关闭，本轮只跑既有短驻留，不新增30分钟常驻。回报受测/合并SHA、43/42输入回执、逐项目视、实播时长、控制/清理、四组退出码及证据摘要。
```

## 1. 目的与输入

把已验收基础装带入真正的 AppKit 共用播放器，完成首帧、双形态表情和一个可自然结束的动作样本。代码交付时的 Linux 检查不包含 AppKit 编译或原画运行，需由本机实际结果回写。

必读：[AGENTS](../../../AGENTS.md)、[贡献规范](../../../CONTRIBUTING.md)、[阶段 brief](../qiguang-native-sample-production-brief.md)、[阶段报告](../../quality/qiguang-native-sample-c03-r01-2026-11-27.md)、[C03 制作基线](../qiguang-c03-selection-review.md)、[索引](../qiguang-c03-review-index.json)、[ART-QA](../asset-quality-standard.md)、[本机入口](../../../spikes/avatar/pet/README.md#art-w06-栖光-c03-原生样本)、[本地门禁](../../delivery/ci-cd.md)。

启动main为 `0da802af2180a61f7af492335640ee83b2f0b762`；交付前已整合PR #96后的 `main@3b9572aa34ecb7ca3e46d9ca912d509810e18162`，A9源码和证据完整保留。开始时继续读取远端更新并核对阶段PR实际head。此次不修改Core绑定、主桌宠默认形象或公共资源契约。

使用当前账户已有素材：全身 E01–E08、匹配半身 E01–E08、R02 的 28 图目录（实际闭包取27，P03不需要）。沿索引的完整文件名/SHA核对 E07 第二稿、B04 第五稿、M01 第四稿、M02 第一稿。不要混淆背视 B02 与书本 B02。

## 2. 仓库外输出与命令

选择当前账户可写的独立检出，检出上级同样可写。`W06_OUT` 指向新建的仓库外证据目录；`W06_FULL`、`W06_HALF`、`W06_CYCLE` 分别指向包含实际原 PNG 的目录（如 `raw/`）。来源分散时重复 `--asset-root`，不扫描整台机器。构建、准备包、专项输出都使用新目录，避免覆盖既有证据。

从仓库根执行：

```sh
python3 -B spikes/avatar/art-preview/verify-review-index.py
python3 -B spikes/avatar/pet/qiguang_sample.py prepare \
  --asset-root "$W06_FULL" --asset-root "$W06_HALF" \
  --asset-root "$W06_CYCLE" --output "$W06_OUT/original-bundle"
python3 -B spikes/avatar/pet/qiguang_sample.py verify \
  "$W06_OUT/original-bundle/sample.json"

python3 -B spikes/avatar/tests/run_qiguang_native.py \
  --synthetic --output "$W06_OUT/native-synthetic"
python3 -B spikes/avatar/tests/run_qiguang_native.py \
  --sample "$W06_OUT/original-bundle/sample.json" \
  --output "$W06_OUT/native-original"

sh spikes/avatar/pet/build_qiguang_native_sample.sh "$W06_OUT/manual-build"
"$W06_OUT/manual-build/qiguang-native-sample" \
  "$W06_OUT/original-bundle/sample.json" "$W06_OUT/manual-review"
```

先检查每步退出码和实际回执，再进入目视。若编译、API 或原生时序有问题，修复并复核受影响用例。原画模式尊重实际系统减少动态；若因此未发生完整动态播放，应如实记为未完成，而不是使用合成夹具覆盖实际设置。合成驱动可用进程内夹具重复验证两种值，不写系统偏好。

## 3. 原生专项与人工观察

自动驱动的事件、截图和 summary 保留在仓库外；按实际生成清单计数，不把计划数量抄为结果。

| 项目 | 本机需核对的结果 |
|---|---|
| 输入闭包 | 43路/42唯一PNG；全身E02和cycle/P00同字节；32段、8360ms与网页导出一致；来源commit/hash可追溯 |
| 首帧 | E02全身中性、星饰/头发/衣摆/双靴完整；初始加载失败无成功首帧 |
| 全/半身八表情 | 查看各自E01/E06、E02/E07、E03/E08及E04/E05；同宽脸部识别与半身位置记录；返回P00构图稳定 |
| 静态图 | 实际共用视图浅/深底、1×/2×离屏PNG；核对尺寸、透明边缘和路由，并逐项填写观察 |
| 正常完整轮 | 真实时钟一次播完32段；逐事件核对顺序、完整时长和阅读/回视/末段保持；运行中不截图阻塞 |
| 接缝 | 原生小尺寸实看U06→M02→T01、B05→M01→P00；既有已接受起伏沿用原记录，新增适配差异单列 |
| 中断 | 取书、阅读、收手选定段切表情与Stop；旧完成时刻过去后仍保持新选择/P00，无旧帧回闪 |
| 减少动态/隐藏 | 窗口开关和实际系统值分别记录；隐藏取消、恢复静止；静态表情可用；不把隐藏当暂停续播 |
| 失败/换源 | 缺图、损坏或摘要错误包拒绝；保留已确认资源；成功reload停止旧序列并回中性 |
| 清理 | trace连续/丢失数、缓存边界、实际RSS按产物记录；quit/EOF后播放器及追踪计时器停止，进程退出 |

可直接沿用 #95 的输入定位与 #93 的美术接受结论；本轮新增的是原生显示和控制观察，不重跑旧网页全量专项。独立窗口没有 Core 会话绑定或暂停/续播控件，不将这些列为已通过。

## 4. 回写与合并

实际结果回写 `docs/quality/qiguang-native-sample-c03-r01-2026-11-27.md` 和同名JSON。区分代码/合成/原件自动/原画目视四层，记录源码提交、macOS/架构/工具链、窗口pt和backing scale、输入种类和摘要、事件与截图索引、配置/实际时长、失败重试、清理和未执行项。同步brief、ART-QA、OD-041子项及制作导航，Issue #97与PR记录当前实际状态。

先完成文档和DCO提交，再在最终干净head执行：

```sh
git diff --check
python3 -B spikes/avatar/public_guard.py
PYTHONPATH=spikes/avatar python3 -B -m unittest discover -s spikes/avatar/tests -p 'test_qiguang*.py' -v
python3 scripts/local_checks.py --output-parent "$W06_OUT/final-checks"
```

`contracts / synthetic / art-preview / native-workshop` 必须全部0，`clean_commit=true`，开始/结束SHA与最终PR head一致。原生组包含本次合成样本及既有DeepSeek检查、图库和短驻留。原画专项与逐项目视通过后按既有授权合并，核对合并树/祖先并将Issue #97以Completed关闭。若修改了运行源码，重新执行受影响原生专项；仅文档变化也需最终干净提交四组门禁。

GitHub Actions保持关闭。本轮不新增30分钟常驻；完整常驻以后仍按1800秒标准执行。物理2×、iPhone、生产绑定、分层建模和发行各自保持独立状态。

## 5. 回报格式

1. 启动main、最终受测head、合并main，文件树/祖先核对及Issue/PR状态。
2. 原件43路/42唯一PNG、E02/P00别名、32段时序、准备/verify摘要；缺失、冲突或失败实况。
3. 首帧、八对表情、半身构图、两处接缝、阅读/回视的具体目视观察。
4. 正常完整轮与关键保持段实测时长，改选/Stop/减少动态/隐藏、换源和退出结果。
5. 合成与原画证据分别计数；源码、产物索引、summary摘要、四组退出码和干净提交状态。
6. 本轮已完成能力和下一交付；未实测平台或生产能力保持实际状态。
