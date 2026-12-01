# AVA-A20 会话上下文重置验收

从桌宠菜单打开「快捷聊天…」，绑定在用会话，点「重新开始上下文…」，核对目标及待结束的回复后确认。新上下文等待用户显式发送。在当前上下文起点点「浏览完整历史」可看旧记录，也可从「搜索历史…」定位旧原文。[快捷聊天操作说明](../ui-ux/screens/macos-chat.md#ava-a20-重新开始上下文)

## 受验版本与隔离

平台为 macOS 26.5.1 arm64、Xcode 26.6、Python 3.12.13。A19 的合并点是 `c68ded954d3aa3a4d290b92fe545958130c5b031`。A20 从含 IOS-05 的 `fb9769c187356155ed11bedc7b4d1792969bb605` 开发，并入外观 ZIP #194 后的 main 为 `0d31158798d9f695c0c7c82a6deb0093ab4c0c6d`。首次实现为 `efd70f069d2e4d203e5f8ad0fdad2cc99e634dae`。最后一项运行时修复为 `f227793`。11 月 30 日的正常包及可见常驻候选包由干净提交 `92298eb88f439efe40885ccc5e4972783c2cf713` 构建。其后对夹具和验收资料的调整单独记录。

合成角色、Keychain 项、数据库、连接目录和监听 127.0.0.1 的接收端均使用独立资料。下列证据名以仓库外的 `/Volumes/SSD1/.aetheria-a20/` 为根。签名包、LaunchServices 和常驻现场在 `~/.aetheria-a20/`。两处的索引为前一目录的 `evidence-index.json`。真实 A7、A9、A12 仅只读核数，均 disabled，用量依次为 2/2、3/3、3/3。专项的真实 Provider 请求为 0。

## Core、出站与原生对照

每种模式都在同一会话先发两轮，确认重置，再发两轮。HTTP 计数取本机接收端，准入计数取 Core 的准入表。最后一行还包含会话隔离和阶段中断，撤回的已准入排队项保留用量。

| 模式 | 本机 HTTP | 模型准入 | 四轮代次 | 实际出站近期问答轮数 |
| --- | ---: | ---: | --- | --- |
| 普通 | 4 | 0 | 1、1、2、2 | 0、1、0、1 |
| A6 预览 | 4 | 0 | 同上 | 同上 |
| A7 对话 | 4 | 4 | 同上 | 同上 |
| A9 仅记忆 | 4 | 4 | 同上 | 同上 |
| A12 仅人格 | 4 | 4 | 同上 | 同上 |
| A12 记忆与人格 | 7 | 8 | 同上 | 同上 |

- 六组的 `matrix-fenced/<模式>/matrix.json` 保存会话、原 operation、受理代次、Manifest 或普通上下文快照、出站与接收正文。旧聊独有标记在第三轮退出，获准的工作日记忆和表达偏好仍按模式纳入。双类别组覆盖 A 流式时重置 B、首字前重置、可见前缀中重置及迟到正文。A 的原 operation、attempt 和回复连续。
- `cold-fenced/` 中 A7、A9、A12 各有重置与未重置两组。六次真 Core 进程重启，各只产生一次显式聊天的准入和 loopback HTTP。旧版缺字段的快照按初代处理；冷对账使用原身份。没有消息 ID 可供查询的旧代 Unknown 在 reset 或恢复事务中以 `context_reset` 结束。
- `core-final.log` 共 144 项，覆盖写锁竞争、用户水位与旧终态区分、双客户端同键竞争、同键异载荷、回执回滚、旧回合重放、播种后未派发、前缀读取中跨界及 migration 013→014 故障回滚。迁移比较 rowid、稳定 ID、历史、来源及旧回执，并执行外键检查。`transport.log` 为 6 项 Node 出站与冷对账测试。`ios05-final.log` 为 55 项 iOS 桥测试，含 macOS 重置后仍按稳定历史 ID 阅读旧消息。
- 原生专项把两条旧问答、两条新问答的 Manifest、接收正文、记忆和人格依据配对。另覆盖中文组字、取消、旧页翻页、原文定位及返回、预览冲突、丢回执、后续重置、关窗、换绑和 Core/Renderer 重启。正常签名候选包也通过 LaunchServices 在隔离资料中打开，使用实际原生控件完成旧轮、留草稿重置和新轮。实际 A19 Core 兼容记录在 `~/.aetheria-a20/a19-core/summary.json`，旧版提示升级，提交和准入均为 0。

## 专项回归与证据归属

原生四轮逐项对账见 `native-accepted/rounds.json`，浏览与草稿见 `reading.json`，跨绑定和重启恢复见 `recovery.json`（同目录）。含另一客户端的一次显式输入，共 5 次 loopback HTTP、5 次合成准入，最终恢复至第 6 代。浏览及重置的提交、准入与 HTTP 增量均为 0。

- 普通、A6、A7、A9、A12 的六模式出站与冷启动对账在修复无消息 ID 的 Unknown 后重跑。A3 原生短测及 A9 全组合成验收的总结标记干净提交 `e43847d24dd2594f7e535588e4012e4fe7229ed4`。它与首个干净门禁 head 之间的差异仅有两份 Markdown。
- A12 原生接收方组合矩阵、前缀内纠正和遗忘在干净 `c6a52f50d713b4b5fac6c43cadbf9b5de861293e` 通过，分别见 `head-regressions/a12-matrix/`、`a12-prefix-correct/`、`a12-prefix-forget/`。
- A4 赋图回执、A5 记忆、A6 预览、A8 传输、A15 会话管理、A13 流式生命周期、A18 旧页及发送回执、A19 搜索的第一轮退出码均为 0。早期运行包含工作树改动，单独保留。最终运行代码的逐项复测及退出码在 `head-regressions/` 与 `head-regressions/regression-exits`。这些记录与 A20 原生四轮对照分别归档。
- 正常包和验收包的 Git 来源、CDHash 及逐文件摘要见 `package-normal.json`、`package-probe.json`。运行时与后续 head 的 107 项文件比对及剩余改动清单见 `source-match.json`。A19 可见时长、A16 短测均未计入 A20。

## 自审与可见常驻

自审补上了构建上下文时的一致数据库快照、播种后与实际出站前的代次校验、提交终态时的写锁、无消息 ID 的中断结算、原绑定迟到回执和历史定位读跨代的防护。完整历史依据保留其既有权限判断；执行资格在出口单独核对。

`~/.aetheria-a20/resident-7/reset-preflight.json` 对账了旧流式回合和重置后同会话新回合的实际表情、command_id 与 Core 完成回执，旧回合结算 cancelled。WindowServer 在唯一 2560×1440 显示器上报告，外部 layer 20 窗口完整覆盖桌宠。左下、左中、右中位置的预检分别存档。11 月 30 日的这些尝试均在计时前退出，合格样本为 0。可见性预检只使用本次窗口的几何与遮挡关系。每次尝试均保留独立目录和实际退出记录。

## 签名、回退与合并条件

11 月 30 日候选正常包 CDHash 为 `862c0deab8ad9cc73547c815bd0dbc5cd5b2554c`，验收包为 `bff455ddca0e67ae394ee99f6fa8325500b8e542`。两包各核对 107 个 Git 运行时文件和 114 个包文件。基础服装 43 条、工作服装 14 条，另核对 W01、E01、E07 的路由。A19 回退包及其原 CDHash `a67d577271b29b3dce871f188c1030f3dc648fd5` 保存在 `~/.aetheria-a20/restore-a19/U-AETHERIA.app`。

首个门禁 head `c6a52f50d713b4b5fac6c43cadbf9b5de861293e` 的 contracts、synthetic、art-preview、native-workshop 均退出 0，`clean_commit=true`，见 `final-gates/u-aetheria-checks-g_zgw0y4/summary.json`。最终干净 head 和完整门禁证据随 [PR #196](https://github.com/lgw2023/U-AETHERIA/pull/196) 记录。按最终 head 匹配的合并回执、实际 main/tree、实装路径的 LaunchServices 冒烟与退出记录见同一 PR 和 [Issue #192](https://github.com/lgw2023/U-AETHERIA/issues/192)。

## 12 月 1 日正式可见常驻

本次证据位于 `/Volumes/SSD1/.aetheria-a20/visibility-20261201-HYvxfu`，签名应用、采样和原生退出记录位于 `~/.aetheria-a20/delivery-20261201/`。现场初查发现主屏 SG32QC 的覆盖窗属于 macOS 程序坞（PID 34199、窗口 4576、layer 20、边界 0,0 至 2560×1440）。轻量预检首次把资料根放在外置卷，探针未建立控制通道，已关闭该测试实例。使用用户目录下的新隔离资料后，同一桌宠和聊天窗口在副屏 HP 527pu 通过无遮挡检查。可见性诊断只读取窗口元数据。11 月 30 日预检与本次轻量预检均单独归档。

正式样本始于 **2026-12-01T09:04:15.814405+08:00**，止于 **2026-12-01T09:34:18.840244+08:00**，连续 **1803.038 秒**，共 **56 个样本**。每个样本核对显示器 ID 3、桌宠窗口 69221、快捷聊天窗口 69233、Renderer PID 73817、当前 Space 与无遮挡几何。测量时副屏 Space 为 2105。完整样本 SHA-256 为 `60af22ee061d4dcdb77460f6ebf1fd3f341d16940fd1203a96478aa439caf45f`。末次样本封存后退出。

旧流式回合以 `context_reset` 取消，同一会话新回合实际赋图摘要为 `a3609f2657e5cef44b25540b550aa1de11f09bda337d500141501c23ed583ee8`，对应完成回执的 command_id 为 `07d51339c96ae90ca15db0207e23939d16d0cd5b79ef63a8e51e0c0c0ea650d2`。见 `resident/reset-preflight.json`。空闲跟随读取从 110 增至 7322，峰值在途 1。原生页读取 6 至 6。在指定隔离 Core 仅记录按需请求的方法名、PID 和时间，并以重置前后实际请求检验观察器已生效。计时区间内上下文/完整历史请求、显式提交、模型准入及 loopback HTTP 增量均为 0。

原生缓存峰值为 1 页、正文 435 字节、角色图像 4 张、表情图像 8 张。trace 容量 256，丢弃 0，计时器退出后为 0。热状态按原生枚举记录，0 为正常。283 条热状态记录均为正常。9 个所属 PID 均已退出，Bootstrap、Launcher、Renderer 和自有 Host 的退出证据见 `resident/exit-cleanup.json`。各进程 CPU 单位为 ps %CPU，各进程 RSS 相加含共享页。

| 进程 | PID | CPU 中位 / 峰值 % | RSS 中位 / 峰值 MiB |
| --- | ---: | ---: | ---: |
| Renderer | 73817 | 3.10 / 5.00 | 102.12 / 130.92 |
| Launcher | 73808 | 0.20 / 0.30 | 24.60 / 27.61 |
| Bootstrap | 73795 | 0.20 / 0.60 | 77.73 / 84.83 |
| Host | 73784 | 0.60 / 1.00 | 17.91 / 18.36 |
| Core | 73785 | 8.80 / 12.80 | 21.70 / 27.78 |
| DSH | 73869 | 0.00 / 0.00 | 50.59 / 239.48 |
| WebContent | 73820 | 0.00 / 0.00 | 23.92 / 28.77 |
| GPU | 73818 | 0.00 / 0.00 | 15.17 / 20.47 |
| Networking | 73819 | 0.00 / 0.00 | 10.77 / 15.39 |
| 同一采样点全链路合计 | — | 13.05 / 18.80 | 343.28 / 593.48 |

## 合并主线后的构建与补验

11 月 30 日受验 head 为 `4487e78345098a90a579e93909568636ce36248e`。12 月 1 日 main 推进至 `159155ccceb2a3211c3fd32a0926ea7f38d510eb`，含 iOS 搜索 #198、桌宠轻触 #199 及设置 #201。正式可见常驻验收包、交付正常包均从干净整合提交 `d1ec680dc4ef5f1f101526bc93f03425b2cbf5d9` 重建，CDHash 分别为 `18f758ce2eac19d31d6f3b30f8fc721949daaddc`、`8a22894608dde535a216f05f02ac5308a51e2dfe`。两包均严格验签，并核对 107 个包内运行时文件与全部 114 个包文件。与 11 月 30 日候选相比，107 个文件中变化的是 `spikes/avatar/base_expressions.py`。编译后的 Renderer 另包含主线触摸、设置和播放器改动。正常包复核基础 43 条、工作装 14 条资源路由及 W01/E01/E07。

Core、DSH 出站、消息桥的 A20 快捷聊天逻辑以及六模式与冷对账夹具均与 11 月 30 日受验提交相同，沿用原始请求、Manifest、并发和恢复证据。UI 和 iOS 桥的实际差异已补验。新原生包的 A20 旧流式与新回合赋图、A20 AppKit 四轮和草稿/历史恢复、A4 回执、真实 A19 Core 兼容及 A17 合成 Keychain 跨签名恢复均通过。iOS 桥全套 77 项通过。证据为 `union-exits`、`ios-bridge.log`、`residency-summary.json` 和两份 `union-*.json` 包清单。验收夹具提交 `f3eb88c2b1d3489612de96936f3f5c88004e982e` 增加按指定物理显示器核对测试窗口。最终报告提交与正式运行代码的差异和门禁见 PR 与仓库外索引。

## 本机复现

使用项目 Python 3.12 环境和本机已准备的 Node、DSH 及美术资源。将 `OUT` 指向仓库外新的私有目录，`DSH` 指向已准备的 DSH 入口，`QA_APP` 指向对应签名验收包。每项使用新的输出子目录。`DISPLAY_ID` 为本次检查确定的可见显示器 ID。正常包和验收包由 `spikes/avatar/local_app/prepare.py` 构建，验收包带 `--instrumentation`。

```sh
export PYTHONPATH=.:spikes/avatar:spikes/avatar/pet
python3 -m unittest discover -s m0/tests
node --test m0/tests/test_live_transport.mjs m0/tests/test_reconciliation.mjs
python3 -m m0.tests.context_reset_integration --dsh "$DSH" --output "$OUT/matrix"
python3 -m m0.tests.context_reset_cold --dsh "$DSH" --output "$OUT/cold"
python3 spikes/avatar/pet/context_reset_acceptance.py --dsh "$DSH" --output "$OUT/appkit"
python3 spikes/avatar/pet/context_reset_old_core.py --old-app "$A19_APP" --app "$QA_APP" --output "$OUT/compat"
AETHERIA_VISIBLE_DISPLAY_ID="$DISPLAY_ID" AETHERIA_WINDOW_GEOMETRY=1 python3 spikes/avatar/pet/history_window_residency.py --context-reset --app "$QA_APP" --output "$OUT/resident"
python3 -m unittest discover -s clients/ios/core_bridge/tests
python3 scripts/local_checks.py --output-parent "$OUT/gates"
python3 spikes/avatar/pet/context_reset_installed.py --app "$NORMAL_APP" --control "$A17_CONTROL" --output "$OUT/installed"
python3 spikes/avatar/pet/credential_signing_acceptance.py --app "$A19_TEST_COPY" --update "$NORMAL_APP" --control "$A17_CONTROL" --output "$OUT/signing"
```
