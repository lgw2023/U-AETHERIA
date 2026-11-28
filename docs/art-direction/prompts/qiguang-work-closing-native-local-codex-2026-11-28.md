# 工作装合书原生样本 R01：本地 Codex 任务

日期：2026-11-28。关联 [Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128) 的本阶段 [PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129)。启动 main 为 `c09babbcf15b53dd8e4c86fb9d08572942846d29`，tree 为 `df816087e674c41940f606c6458e47d9f7dc696b`；#127 已合并、#126 已 Completed。本机复验可沿用以下命令。原生原画、控制和门禁的实际证据见[阶段记录](../../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md)与 PR。

## 可直接复制的短版

```text
继续 U-AETHERIA Issue #128“ART-W06 工作装合书原生样本 R01”。先读当前 AGENTS.md、docs/art-direction/qiguang-work-closing-native-production-brief.md、本任务全文、spikes/avatar/pet/README.md，以及本阶段 quality MD/JSON。核对 Issue #128 所关联 Draft PR 的最新 head。已验收网页 R01 的 PR #127 合并为 c09babbcf15b53dd8e4c86fb9d08572942846d29，最终受测和合并 tree 同为 df816087e674c41940f606c6458e47d9f7dc696b；其8轮正常播放、22控制和最终四组保持已完成。

本轮直接复用上一轮 qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip（19384664 bytes，SHA-256 08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd）的四张 raw 原件。先核当前输入，运行 qiguang_work_sample.py prepare/verify，生成仓库外新的 qiguang-work-closing-sample/v1 样本。四 route 为 work/WP01、work/WP04、work/WP05、work/WP03，原图逐字节复制；时序从共享网页 core 导出240/240/180/540ms。旧ZIP、15板及其中交付时的pending字段保持原样，不重画、不重打包。

用 build_qiguang_work_sample.sh 编译独立 qiguang-work-sample，再用 run_qiguang_work_native.py 先跑合成、后跑原件专项。驱动强制样本source_commit、二进制build_source_commit与当前干净Git HEAD相同，build_source_dirty=false；--binary也自动拒绝不同提交或dirty来源。复用原有WorkshopPlayer/PortraitView，正常入包/Stop/成功reload回WP01，活动减少动态与自然完成WP03；减少动态已开时新包静态WP03。静态手选可用；隐藏取消保持当前图、回来不续播；本片无pause/resume。旧W06的43路42PNG、W07、DeepSeek、生产Coordinator/Binding、A14 PR121与iOS PR124保留各自范围。

四姿势各做一次静态snapshot：每次浅深底×离屏1x/2x四图，共16PNG和4份配对snapshot JSON；每份JSON绑定该次4图，逐张实际查看，不写成16份独立JSON。角色视图186x248逻辑点，实际应用窗口/视图尺寸、可见性与backing scale另记，离屏2x不算物理2x屏幕。至少两轮正常时钟完整原件实播，四姿势按序实际赋图，540ms末段驻留后完成并保持WP03；native trace、实际持时与目视观察分证。工程计时门槛为每段-15/+100ms，累计边界和总时长-30/+150ms，配置节拍保持不变，实际值照录。播放期间不逐相位截图，snapshot播放中拒绝。

控制与失败批次单独统计：四相位Stop/改选、静态Stop、减少动态与静态手选、隐藏恢复、显式重播、失败reload保留、成功reload换代、迟到任务失效及quit/EOF/关窗清理。系统减少动态夹具仅可用于synthetic并明确标记，原件模式尊重真实系统设置。失败或未显示完整四姿势的轮次保留，不靠终态补成通过。

最终在干净DCO head重新核定样本与二进制来源，完整运行python3 scripts/local_checks.py，记录macOS平台、四组退出码、SHA/tree、clean_commit与证据摘要。临时目录选择当前可写的仓库外目录，可使用SSD数据卷并记录实际位置；保留失败回执。公开结果写docs/quality/qiguang-work-closing-native-c03-r01-2026-11-28.md/json并回写Issue/PR，原图和私有证据不进仓库。全部必需项通过后核对受测head=PR head、按授权合并、核对合并树并关闭#128；未通过保持Draft。GitHub Actions保持关闭，本轮不新增1800秒常驻。
```

## 1. 既有输入与开始条件

读取 [brief](../qiguang-work-closing-native-production-brief.md)、[原生入口说明](../../../spikes/avatar/pet/README.md)、[网页验收](../../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)及 [AGENTS](../../../AGENTS.md)。本轮仅接入四个工作装姿势；基础装 C03 原生样本与 W07 的既有来源校验保持。

取得 Issue #128 当前 PR head 的独立干净检出，保留本机其他工作树。先记录 `git rev-parse HEAD`、`git rev-parse HEAD^{tree}`、工作树状态、macOS、架构、Xcode/Swift、Python 和 Node 实际版本。最终门禁应绑定最终提交；开发快照和最终 head 分开记录。

旧 ZIP 名为 `qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip`，**19,384,664 bytes**，SHA-256 为 **`08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd`**。当前输入先核 ZIP/清单与四原件，已有离线板作为对照，不把 #126 的旧查看和实播重新计入 #128。

| 原件 | bytes | SHA-256 |
|---|---:|---|
| WP01 | 1049694 | `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| WP04 | 1043555 | `bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b` |
| WP05 | 1043365 | `e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be` |
| WP03 | 1022614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

均为 1086×1448 RGBA8，完整原文件名见 brief。不得改名占用基础装槽、裁紧、平移或重导出。包内 `TIMING.json` 是当时待验配置的固定收据，接受结果在 #127 的包外回执；本阶段不改原 ZIP。

## 2. 准备与校验私有样本

在仓库根运行。`WORK_NATIVE_RAW` 指向旧 ZIP 解压后的 `raw/` 绝对路径，`WORK_NATIVE_OUT` 为已存在、可写的仓库外绝对父目录；以下输出子目录均须为新路径。`--asset-root` 可重复，仅查显式目录内登记 basename；不要传宽泛素材根目录替代已知输入。

```sh
python3 -B spikes/avatar/pet/qiguang_work_sample.py prepare \
  --asset-root "$WORK_NATIVE_RAW" --output "$WORK_NATIVE_OUT/original-bundle"
python3 -B spikes/avatar/pet/qiguang_work_sample.py verify \
  "$WORK_NATIVE_OUT/original-bundle/sample.json"
```

核对 schema 为 `qiguang-work-closing-sample/v1`，四个 route 为 `work/WP01`、`work/WP04`、`work/WP05`、`work/WP03`，每件图源摘要/字节数和完整画布相同。`sequence.id=work-close`，四段时长 240/240/180/540 ms，总计 1200 ms。来源同时绑定 Git HEAD、原画登记与共享时序 core；记录 `sample.json` 和准备/校验回执摘要。

工具夹具使用独立目录：

```sh
python3 -B spikes/avatar/pet/qiguang_work_sample.py prepare \
  --synthetic --output "$WORK_NATIVE_OUT/synthetic-bundle"
python3 -B spikes/avatar/pet/qiguang_work_sample.py verify \
  "$WORK_NATIVE_OUT/synthetic-bundle/sample.json"
```

合成与原件输入互斥。损坏 PNG、错误来源/摘要/route/时序、额外或缺少文件等契约检查由对应逻辑测试执行，不能把修改标签的合成包记为原件。准备失败时本次候选输出应被清理，输入原件保持。

## 3. 编译、手动窗口与自动专项

```sh
sh spikes/avatar/pet/build_qiguang_work_sample.sh "$WORK_NATIVE_OUT/build"
"$WORK_NATIVE_OUT/build/qiguang-work-sample" \
  "$WORK_NATIVE_OUT/original-bundle/sample.json" "$WORK_NATIVE_OUT/manual"
```

手动窗口确认四个姿势可选、普通首帧 WP01、单次 Play 与 Stop。角色视图基准 186×248 逻辑点，应用窗口另含控制组件；记录实际视图尺寸、窗口大小、backing scale、可见/遮挡状态。闭书与其他静态姿势保持完整源画布；文件加载成功或有播放器事件不能替代实际画面观察。

自动专项输出也使用新目录：

```sh
python3 -B spikes/avatar/tests/run_qiguang_work_native.py \
  --synthetic --output "$WORK_NATIVE_OUT/synthetic"
python3 -B spikes/avatar/tests/run_qiguang_work_native.py \
  --sample "$WORK_NATIVE_OUT/original-bundle/sample.json" \
  --output "$WORK_NATIVE_OUT/original"
```

驱动的实际命令、二进制来源、退出码和每次失败都保留。驱动强制样本 `source_commit`、二进制内置 `build_source_commit` 与当前干净 Git HEAD 相同，且 `build_source_dirty=false`；当前检出不干净、不同提交或 dirty 构建均自动拒绝。`--binary` 传入已有构建也执行同一校验。受测提交变化后重新准备样本并构建，结束时再核对提交与工作树未变。

直接自动化时向二进制加 `--automation`，stdin 每行 JSON 包含唯一 `request_id` 与 `op`。例如 `select` 带 `pose: "WP05"`，`reduce`/`hide` 带布尔 `value`，`snapshot` 带安全 `label`，`reload` 带绝对 `sample` 路径。`close-window` 经 `NSWindow` 真实关窗回调收尾，证据标为程序触发的原生关窗；EOF 和 `quit` 分开记证。读取 stdout 和 `session.ndjson` 的实际结果，按 `message_seq`、`player_generation` 和来源识别关联。`pause`/`resume` 返回不支持，本阶段不补造暂停验收。

## 4. 原件静态和正常播放

四姿势各执行一次静态 `snapshot`。每次输出 `label-1x-light.png`、`label-1x-dark.png`、`label-2x-light.png`、`label-2x-dark.png` 和 `label.json`，合计 **16 张 PNG / 4 份配对 JSON**。每份 JSON 绑定该次四图及实际 state；每图都有对应状态，但不把一份复用 JSON 算四份独立导出。控制产生的额外截图另列。

逐张实际查看 16 PNG，核对四姿势来源、书体/手指/托掌、短袖/腕饰、头脚完整性、透明边缘和浅深底表现。离屏图为 186×248 / 372×496 px。窗口实际逻辑点与 backing scale 另记；2× 离屏结果不算物理 2× 屏幕。

原件正常时钟至少完整播放两轮，使用真实 `WorkshopPlayer` 调度。每轮按以下配置检查实际赋图和终态：

| 配置区间 ms | route | 持时 ms |
|---|---|---:|
| [0,240) | work/WP01 | 240 |
| [240,480) | work/WP04 | 240 |
| [480,660) | work/WP05 | 180 |
| [660,1200) | work/WP03 | 540 |

四姿势都实际出现，末段驻留消费后才完成并保持 WP03，调度器归零；新一轮需要明确 Play。分别记录计划区间、native trace 的单调时间/赋图序号、实际每段持时与完成时长，以及本机目视或连续视频的观察。共用播放器 complete 可能记录 `image_key=portrait`；须核对本适配同时映射的 `work/WP03` 和原图摘要，不能把 portrait 字面量误认成基础装。

工程计时门槛以配置值为中心：每段持时允许 **−15 / +100 ms**，累计切换边界及总时长允许 **−30 / +150 ms**。驱动将配置值、实测值和容差分别输出；每段与总时长均照录实际数字，不把容差写成新的艺术节拍，也不以门槛内通过替代目视结论。

播放期间不逐相位强制截图、不冻结时钟；`snapshot` 应拒绝运行中的舞台。trace 用于证明时序和源图赋值，静态图/实际观看用于判断渲染；只看到最终 WP03 不算完整播放。失败、跳姿势或观察不足的轮次保留并单列，修复后重新取有效轮次。原生时间不照抄网页 1203.7–1216.3 ms 的旧记录。

## 5. 控制、reload 与清理

| 场景 | 预期与证据 |
|---|---|
| 四相位 Stop、静态 Stop | 固定 WP01，取消请求与旧计时；同条件 snapshot 返回像素与 WP01 基线一致，延后无旧帧覆盖 |
| 四相位改选 | 取消旧分镜，选中原件保持；静态选择不自动播放 |
| 活动减少动态 | 用户/系统有效减少动态取消播放并落 WP03；关闭后不续播，系统要求仍开则仍禁播 |
| 减少动态入包/手选 | 新包或成功 reload 静态 WP03；手选四原件可用，Stop 仍 WP01 |
| 隐藏/恢复 | 取消并保持当时图源；恢复可见不续播，显式 Play 才另起一轮 |
| 失败 reload | 保留当前确认包、来源与 generation；静态保持原图，活动分镜继续并自然完成，错误候选不能提交 |
| 成功 reload | 新 generation，旧回调失效，按普通/减少动态 entry 规则显示，不自动播放 |
| 退出 | quit、EOF 与关窗的实际检查分别留证；本次播放器计时、图源、监听和自有进程清理完成 |

场景数、尝试数、有效数与失败数按实际运行填写，不预设与网页 22 场景相同。正常完整轮、控制轮、坏包批次和退出分开统计。

自动驱动分别输出 `static_stop`、`failed_reload_during_playback` 和 `reload_under_reduced_motion`；核对静态 Stop、播放中坏包不中断、减少动态下成功换包，不把故障场景的完整播放混入两轮正常 `full_runs`。原件逐图与窗口目视另写实看结论。隐藏通过本样本窗口的 `orderOut`，程序关窗通过 `performClose`；如另行观察真实系统通知，单独标记来源与结果。

二进制的 `--fixture-system-reduce-motion on|off` 仅供合成样本，须标记为夹具并同时保留系统真实值和有效值，不写系统偏好。原件模式尊重当前系统；若无法进行动态实播，记录实际播放 0 轮及原因，完成其他可执行项，保持本阶段未通过项明确。

## 6. 逻辑回归和最终门禁

开发阶段运行本阶段逻辑/驱动测试及既有相关回归，测试数和平台从真实输出记录。例如：

```sh
python3 -B -m unittest discover -s spikes/avatar/tests -p 'test_qiguang_work*.py'
```

最终在干净 DCO head 核对/重新准备该版本样本，独立运行全部四组。`LOCAL_CHECK_EVIDENCE` 为已存在、可写的仓库外父目录：

```sh
python3 scripts/local_checks.py --output-parent "$LOCAL_CHECK_EVIDENCE"
```

记录 contracts / synthetic / art-preview / native-workshop 的实际退出码、最终 SHA/tree、`clean_commit`、平台与 `summary.json` 摘要。原画取证与完整门禁串行安排，临时目录使用当前可写位置；如改用 SSD 数据卷，记录改变的环境及同一提交完整重跑结果，保留之前的失败。源码改动后重新取得最终干净 head 证据。GitHub Actions 保持关闭。

## 7. 回报和完成

公开报告写 `docs/quality/qiguang-work-closing-native-c03-r01-2026-11-28.md` 与同名 JSON，并回写 Issue #128 及其 PR。原件、私有样本、PNG、视频、绝对机器路径与原始日志留仓库外；公开只放相对证据位置和摘要。

回报按顺序给出：当前代码与样本绑定、4 原件核验、16 PNG/4 JSON 实际查看、窗口/离屏密度、至少两轮原件实播、控制与失败批次、清理、合成检查、最终四组和未运行项。主线旧 W06/W07、A13、A14 与 iOS 的事实保留。

通过表示独立原生工作装四姿势样片已验收；生产绑定、物理 2× 与 iPhone 仍各自专项，本轮不新增 1800 秒常驻。全部适用项通过后核对受测 SHA=PR head、按已有授权合并、核对合并树并关闭 #128；失败或必需项未运行继续保持 Draft。
