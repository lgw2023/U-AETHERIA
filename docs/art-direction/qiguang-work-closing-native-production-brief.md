# ART-W06 栖光工作装合书原生样本 R01

**2026-11-28 · 复用已验收的四原件与网页合书时序。原生原件与控制专项通过，最终门禁回执见 [PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129)。**

关联 [Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128)。启动主线为 `c09babbcf15b53dd8e4c86fb9d08572942846d29`，tree 为 `df816087e674c41940f606c6458e47d9f7dc696b`，已包含 [PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127)。[Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126) 已 Completed。执行见[完整本机任务与可复制短版](prompts/qiguang-work-closing-native-local-codex-2026-11-28.md)，实际结果归[阶段 MD](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.json)。

## 1. 目标与已有证据

本阶段把已验收的 `WP01 → WP04 → WP05 → WP03` 单次合书放进独立 AppKit 样本，验证同一四原件在共用 `WorkshopPlayer` / `PortraitView` 下的加载、正常时序、静态回退、取消与清理。样本能力明确为四个工作装全身姿势和一条合书分镜。

网页 R01 已完成 16 对静态 PNG/UI JSON、8 轮正常时钟实播及 8 份完成 JSON、12 项接缝观察、22 个控制场景。六次 Stop 返回 WP01 零像素差，真实重载和关页清理通过。最终受测 head `8b48b842cfe940814451d90b2bf9d7fda8d8390d` 的四组为 `0/0/0/0`、`clean_commit=true`，受测树与合并树相同；最终 summary SHA-256 为 `9caab70fa09ad24a7c494f9b22c5979b1691b817300a0c66b92b366ca611425c`。[网页阶段记录](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)

本轮保留网页已接受的 240/240/180/540 ms 节拍。新交付为私有样本准备/校验、独立原生入口、自动驱动及其证据；不新增原画或另打原件 ZIP。既有 W06 的 43 路/42 PNG、W07 导入目录、DeepSeek 默认入口、生产 Coordinator/Binding，以及 A14 [PR #121](https://github.com/lgw2023/U-AETHERIA/pull/121) 和 iOS [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 保留各自范围。

## 2. 复用输入

直接使用 `qiguang-work-book-closing-timing-c03-r01-2026-11-28.zip`：**19,384,664 bytes**，SHA-256 **`08617f76af8b4ea0531e5f3b5887177121e854778a92d1d54a2d9a304a65ebbd`**。该包 CRC、31 件清单、4 原件与 15 离线板已在 #126 核对；本机准备本阶段样本时仍核对当前输入字节。旧包内的离线时序 `pending` 保留交付时刻记录，网页验收结果由包外报告补充，不为同步状态重写 ZIP。

| ID / 原生 route | `raw/` 下文件名 | bytes | SHA-256 |
|---|---|---:|---|
| WP01 / `work/WP01` | `qiguang-work-book-c03-wp01-hold-e02-raw.png` | 1049694 | `0a3fd9c2e9f535fac397845efc3467afed63165fad4f68466703f3021039d3c7` |
| WP04 / `work/WP04` | `qiguang-work-book-closing-c03-wp04-mid-raw.png` | 1043555 | `bd1380cf6267ad184ba9e83f1d43de60d0f7ccd50d05d84eb6b862b44389d61b` |
| WP05 / `work/WP05` | `qiguang-work-book-turn-c03-wp05-turn-raw.png` | 1043365 | `e4e50c18ce0dde100ad75c4c2cbefa19053de9fba4a2881536ff4574cb73f6be` |
| WP03 / `work/WP03` | `qiguang-work-book-close-c03-wp03-closed-raw.png` | 1022614 | `8fdd0fe2888ed951572f70214b1b83ddbbc43373c12575c4cb4b2d542ce0104c` |

四原件均为完整 1086×1448 RGBA8 PNG。准备器按已登记 basename、摘要、字节数和来源核验后逐字节复制，保留完整画布；不得裁透明区、重定位或重导出。`--asset-root` 只检查显式目录内的登记文件，可传多个目录，不递归扫描其他素材。

## 3. 私有样本与原生入口

[qiguang_work_sample.py](../../spikes/avatar/pet/qiguang_work_sample.py) 的 `prepare` / `verify` 使用独立工具 schema `qiguang-work-closing-sample/v1`。`sample.json` 与 `images/` 保存在仓库外，四个 route 各绑定一个 PNG 的相对路径、SHA-256、字节数和画布；`sequence` 从现有 [pose-preview-core.js](../../spikes/avatar/art-preview/pose-preview-core.js) 导出 `work-close`，来源记录绑定实际 Git HEAD、[四原件审阅索引](qiguang-work-closing-review-index.json)和共享时序源码。

该样本仅开放四个 `work/WPxx` route，不扩展旧 W06 schema 或 W07 固定输入，不把工作装改名成基础装 P/B/E 槽。显式 `--synthetic` 只生成工具夹具，其身份和来源类型持续保留，不能改标签充当已验收原画。准备器要求新输出目录，父目录已存在、与输入分离；失败清理本次创建的候选目录，保留输入。

[build_qiguang_work_sample.sh](../../spikes/avatar/pet/build_qiguang_work_sample.sh) 接受仓库外新建或空的绝对构建目录，编译 `qiguang-work-sample`。编译后应用的位置参数依次是绝对 `sample.json` 路径和新建或空的证据目录。独立入口复用现有共用播放器与视图，使用新适配层落实工作装终态和复位政策，不改变生产资源安装、自动表现语义或绑定事务。

原生验收驱动强制使用当前干净提交：样本 `source_commit`、二进制内置 `build_source_commit` 与当前 Git HEAD 必须相同，`build_source_dirty` 必须为 `false`。使用 `--binary` 也执行同一校验；不同提交、dirty 构建或当前工作树不干净会自动拒绝。每次换受测提交都需重新准备样本和对应构建，运行结束继续核对工作树与提交未变。

## 4. 时序与控制

| 相位 | 姿势 | 区间 ms | 持时 ms |
|---|---|---|---:|
| enter | WP01 | [0,240) | 240 |
| close | WP04 | [240,480) | 240 |
| turn-grip | WP05 | [480,660) | 180 |
| closed | WP03 | [660,1200) | 540 |

660 ms 是配置的 WP03 进入点，1200 ms 消费完末段驻留后才完成；完成保持 WP03，无自动循环。原生实际赋图时间和各段实测持时另记，不能把配置值当成采样时长。自然完成的共用播放器 `image_key=portrait` 在本适配中明确映射到 WP03，核验时同时读取工作装 route 与原图身份。

自动驱动的工程计时门槛为：每段持时相对配置允许 **−15 / +100 ms**，累计切换边界及总时长允许 **−30 / +150 ms**。这些容差用于判断原生调度，保留 240/240/180/540 ms 配置；报告逐段照录实际时间和总时长，视觉节拍仍按真实播放单独审阅。

| 操作/状态 | 本阶段规则 |
|---|---|
| 正常加载、Stop、成功 reload | 固定 WP01；减少动态已开时新加载或成功 reload 以 WP03 静态进入。Stop 仍固定 WP01 |
| Play / 明确重播 | 四张原件全部确认、当前可播放时，从 WP01 单次运行，完成保持 WP03 |
| 静态选择 | 可分别显示四张确认原件；取消旧序列，保持选中原件 |
| 用户/系统减少动态 | 活动分镜取消并落 WP03；独立静态手选保持。关闭设置不续播；原件模式尊重真实系统偏好 |
| 隐藏 / 恢复可见 | 取消旧序列并保留当前原件；恢复后保持静止 |
| 失败 reload | 候选全量核验/解码失败时保留已确认包与 generation；静态保持原图，原活动分镜继续播放 |
| 成功 reload | 原子替换包、更新 generation、取消旧序列，按当前 entry/reduced 规则显示；不自动播放 |
| 退出、EOF、关窗 | 取消播放器计时与本次监听，释放本次图源，输出清理状态后结束 |
| 暂停 / 恢复 | 本原生切片不提供；自动化请求返回不支持。网页已验收的暂停能力继续保留在网页工具中 |

自动化用 `--automation`，stdin 逐行 JSON 含 `request_id` 和 `op`。支持 `select`+`pose`、`play`、`stop`、`reduce`/`hide`+`value`、`snapshot`+`label`、`state`、`reload`+绝对 `sample` 路径、`quit` 和 `close-window`；stdout 和 `session.ndjson` 保存实际回执与播放器追踪。`close-window` 调用原生 `NSWindow` 关窗路径，单列为程序触发，不记为人工点击。详见[操作说明](../../spikes/avatar/pet/README.md)和本地任务。

## 5. 本机专项与计数

角色视图基准为 186×248 逻辑点，应用窗口另含姿势与控制组件。实际窗口/视图尺寸、可见状态与 backing scale 单独记录。离屏 1×/2× 仅指共用 `PortraitView` 的渲染密度，不替代物理 2× 显示器或 iPhone。

| 证据类别 | 计划 | 通过依据 |
|---|---:|---|
| 原件准备与核验 | 4 route / 4 PNG | 与登记原件逐字节相同；来源、schema、时序和实际 HEAD 可追溯 |
| 静态原生渲染 | 4 次 snapshot，16 PNG / 4 份配对 JSON | 每个姿势导出浅/深底 × 离屏 1×/2× 四图；同次 JSON 绑定四图与实际 state，逐张目视 |
| 原件正常时钟播放 | 至少 2 轮完整单次 | 四姿势按序实际赋图，末段驻留后完成 WP03；native trace、实际时间和目视结论分别留证 |
| 控制专项 | 按实际场景单列 | 四相位 Stop、静态选择、减少动态、隐藏、显式重播、reload 保留/替换及旧任务失效 |
| 生命周期 | 按实际退出方式单列 | quit、EOF、关窗的适用检查记录实际计时器、图源、监听与自有进程收尾 |
| 既有路径回归 | 本地四组中的适用检查 | 旧 W06/W07、DeepSeek 与共享播放器保持，工作装结果单列 |

`snapshot` 只允许静态舞台；播放中调用应拒绝并保留该轮正常时钟。不得逐短相位停播抓图后计为完整原生实播。静态 PNG 用于构图与渲染判断，真实 `WorkshopPlayer` 事件用于时序和失效判断；二者不能互相替代。重复、失败或不足轮次保留并单列，不以最终 WP03 一张图判定完整四姿势播放。

合成输入先验证工具；原件模式再执行来源和实际画面专项。系统减少动态夹具仅用于合成进程，同时记录真实值与有效值，不写系统偏好。原件模式若被实际系统设置阻止动态播放，记录原因和实际播放轮数，不能用合成结果补成原画通过。

[自动驱动](../../spikes/avatar/tests/run_qiguang_work_native.py) 输出静态 Stop、播放中坏包保留并完成，以及减少动态下成功 reload 的独立结果。两轮正常基线播放与故障场景中的完整播放分开计数。隐藏调用真实窗口的 `orderOut`，系统减少动态的输入来源、程序关窗、原件人工目视和真实系统事件各自标明；自动 summary 不代替目视结论。

## 6. 完成与回写

原生样本、16 PNG 的人工检查、至少两轮完整原件实播、控制/生命周期及最终工程门禁都有实测结果，才接受本阶段原生四姿势样片。原件分镜节拍已在网页接受，本轮重点核对原生加载、源图渲染、赋图与取消行为；若出现新视觉差异，记录姿势、部位、密度/背景和实际窗口条件。

在最终干净 DCO head 执行 `python3 scripts/local_checks.py` 全四组，并完成本阶段原件专项；实际 SHA/tree、平台、退出码、`clean_commit` 和证据摘要写阶段 MD/JSON 及 Issue/PR。失败或必需项未运行时保持 Draft。全部通过后按既有授权核对当前 PR head、合并树并关闭 #128。

原件、准备出的私有样本、PNG、视频和机器日志留仓库外。GitHub Actions 保持关闭，本轮不新增 1800 秒常驻。生产工作装绑定、物理 2× 与 iPhone 继续专项；旧 #126 的网页原画与失败历史完整保留。
