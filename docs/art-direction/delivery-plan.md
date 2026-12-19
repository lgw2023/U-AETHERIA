# 栖光与 macOS Public Alpha 交付计划

macOS 单端 Public Alpha 是当前唯一发行目标。iOS 冻结现有基线，不新增研发或阻塞 macOS 验收。

栖光是唯一公开默认主角。H01 类真人半身主舞台为 P0，C03 仅保留已验收的轻量挂件形态。暂停 C03 新动作切片、工作装扩展和微帧补绘。蓝色大肥鱼与八模型仅作历史本地兼容选项，公开构建不收录其素材，也不以它们回退。

| P0 | 本轮完成条件 |
|---|---|
| H | 一套日常装，从半身母版到分层补绘、绑定、动作安全校准和真机对话 |
| R | avatar-stage-v2 由包声明画布、部件、热区、遮挡与安全范围。旧包只做回归 |
| A | 复核已合入的联合召回与工作记忆。小批提取先复核迁移方案 |
| 独立包 | 签名栖光首帧、三步引导、聊天、后台记忆与主动陪伴在无开发环境的 Mac 上通过，审计受限素材零收录 |

[合并排期与迁移复核](../delivery/macos-public-alpha.md) · [H0 规格](qiguang-h-series-spec.md) · [H1 出图单](prompts/qiguang-h01-bust-r01.md) · [Metal 契约草案](../architecture/avatar-stage-v2.md)

## 历史制作记录

以下工作包、缺口与后续建议保留原验收上下文，均不构成当前排期。

**本机 macOS 桌宠**　旧版 DeepSeek、栖光基础装 E02、栖光工作装 W01 共用原生管理窗。两套栖光衣装均已接入整套安装、静态绑定、首帧确认、独立预览与会话跟随。基础装有全身八表情和 8360 ms 取放书动作，工作装有全身三表情和 2820 ms 合书至空手动作。[操作说明](../../spikes/avatar/pet/README.md#默认-deepseek-外观管理) · [工作装交付 #182](../quality/qiguang-pet-work-expressions-r01.md)

阶段验收的参考版本、三套原件、实窗动作、会话仲裁、诊断、设置和独立事项见 [macOS 外观与交互 R01](../quality/macos-avatar-integrated-r01.md)。

**历史制作基线：2026-11-29 · 状态：DeepSeek、A2–A15、C03 基础装、W06/W07、15 张工作装静态与四姿势合书已验收；PR #143 已合并、#142 已 Completed；已完成的 #144 提供独立放书时序 R01，1860 ms 已通过本机原件实播，最终提交门禁见 PR #145；未决建议仍为 Proposed · 关联：AVA-001 / MOD-13。**

WP09–WP14 六张静态已验收，[PR #143](https://github.com/lgw2023/U-AETHERIA/pull/143) 已合并、[Issue #142](https://github.com/lgw2023/U-AETHERIA/issues/142) 已 Completed，受测与合并树一致。工作装累计 W01、WP01–WP14 共 15 张已验静态。本机实看八原件及 15 板，实收 88 对，8 次新端点返回全图零差；60 次可信改选形成 8 条/64 阶段观察，生命周期与最终四组均通过。接续基线为 `main@0ab7823ffe4df9dcd080f09188be053b7170519d`，tree `78356b4e1fc40a80da5af985fd8fcc0a40a53222`。已完成的 [#144](https://github.com/lgw2023/U-AETHERIA/issues/144) 提供独立 `work-putdown` 单次放书：WP03→WP06→WP07→WP08→WP09→WP10→WP11→WP12→WP13→WP14→W01，共 11 相位，本机实播保留 1860 ms。普通选组与 Stop 回 W01，Play 从 WP03 开始，自然完成及活动减少动态保持 W01；原件正常时钟八轮通过，工程回执见 PR #145。[放书时序 brief](qiguang-work-book-putdown-timing-brief.md) · [本机任务](prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [阶段记录](../quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md)。

本轮选型材料以 `main@a08f5db2fb177c8a7a6d310c14166396ab4f5702` 为基线，已包含 #93 / #91 并整合 [A8](../quality/avatar-a8-stream-continuity-acceptance.md) 和 #88，保留 [A7](../quality/avatar-a7-live-dialogue-acceptance.md)、[A5 记忆模块](../quality/avatar-a5-memory-acceptance.md)、[A3 快捷聊天](../quality/avatar-a3-quick-chat-acceptance.md)与 [A4 回执结算](../quality/avatar-a4-receipt-acceptance.md)。DeepSeek A2 原画视觉、手动及绑定会话回归、2325.037 秒常驻已完成；完整常驻标准为 1800 秒（30 分钟）。离屏图库与独立手动播放工具已按[独立演进方式](independent-evolution.md)完成整合和历史 CI。栖光母版 #61、全身八表情 #69、跨形态 #73、关键姿势 #77、书本 #81、接触 #83 和下沿 #86 均已完成各自验收。R01 整段已由 #89 / #91 完成；R02 两补帧及整轮已由 [#92 / PR #93](https://github.com/lgw2023/U-AETHERIA/pull/93) 完成本机原画、最终四组与合并。已通过[C03 选型证据与制作基线](qiguang-c03-selection-review.md)、[审阅索引](qiguang-c03-review-index.json)和[本地任务](prompts/qiguang-c03-selection-local-codex-2026-11-27.md)归集已验收材料，并完成[本机对照记录](../quality/qiguang-c03-selection-2026-11-27.md)。此计划与感知工程分别维护验收记录和交付节奏。

## 1. 工作包与完成条件

当前基线已包含 `65b461a7f2d319206905c7f22421ca1494c38339`（[PR #76 / AVA-A6](https://github.com/lgw2023/U-AETHERIA/pull/76)）。保留该次 Core/Host、快捷聊天、测试与验收文档更新；新关键姿势源码和素材不改写这些成果。

ART-W 是本目录的工作包编号，不是新 Feature 或新决策 ID。责任列表示所需职责，具体人员由项目安排。

| 工作包 | 交付物 | 责任领域 | 完成条件 | 当前状态 |
|---|---|---|---|---|
| ART-W01 制作基线 | 美术、造型、Q 版、表情、动作、衣装、建模、验收、原创 brief 和交付索引 | 文档协调 / 产品 / 美术 | 内部链接与现行规格一致；建议和实现可区分 | 已成文；本轮归集 C03 至 R02 的已验收材料，对齐 OD-041 子项与后续资源交接 |
| ART-W02 同角色样张 | 一套 Q 版正侧背、匹配半身、八表情及显示模式对照 | 角色美术 / UX | 在目标尺寸上确认识别点、脚底锚点、脸部位置和背景表现 | #61 / #69 / #73 已完成；C03、八表情、S04/B02、八张固定视窗半身的实际网页与最终本地验收通过 |
| ART-W03 新角色动作样片 | 栖光等新制作角色的待机、轻回应、思考、工作、等待、休闲关键姿势与时序；需要时补四向行走 | 动画 / Avatar | 入口、保持、出口、打断及静止姿态齐全；资源能力可说明 | #77 / #81 / #83 / #86 / #89 已完成；完整取放书三段与回待机通过本机实播审阅，#92 / PR #93 已完成两处接缝、整轮网页与最终四组验收；DeepSeek 归 ART-W09 |
| ART-W04 衣装样例 | 同角色一套基准衣装与一套替代衣装，附识别点和遮挡对照 | 角色美术 / 建模 | 两套可辨认为同一角色，预览和应用交接清楚 | #105/#109/#111/#114/#118/#123/#134/#137/#140/#142 共 15 张静态、#126 四姿势合书已完成；#144 接续独立放书时序与控制，工作装 2820 ms 完整动作、空手三表情已接入 macOS。其他形态、视角与分层各自验收 |
| ART-W05 栖光 C03 制作 | 依据两张正式女性 PNG 制作女性 Q 版母版、八表情与跨形态对照 | 美术 / UX | 与正式参考图一致；跨形态保持已核验的身份识别点；保留历史对照 | #61 / #69 / #73 已完成；[跨形态报告](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md)保留实际结果，新增动作归 ART-W03 |
| ART-W06 新制作资源交接 | 被选中资源的原画源文件、静态回退、序列帧或 Live2D 文件、映射与来源清单 | 美术 / 建模 / Avatar | ART-QA 逐项有实际结果；资源能在指定客户端显示 | #97 基础装与 #128 工作装原生样本均已验收，PR #99 / #129 已合并。macOS 已接入两套衣装的静态绑定、动作、全身表情及整套 ZIP。分层建模另行交付，DeepSeek 归 ART-W09 |
| ART-W07 外观工作室视觉稿 | 资源选择、试穿、应用、失败保留旧外观的页面和组件 | UX / 客户端 | Figma/原型入口可复核，页面状态对应实际能力和回执 | #101 / PR #103 与 #131 / PR #133 两衣装工作室 R02 均已验收合并，实际结果归[新记录](../quality/appearance-studio-work-closing-r02-2026-11-28.md)；应用持续使用演示回执 |
| ART-W08 独立交互预览器 | 本地 HTML/CSS/SVG/JS；单图/表情板、固定舞台、背景、锚点、静止控制与检查记录 | Avatar / UX | 本地运行、导入与切换可复现；停止/减少动态有效；导出记录对应实际画面 | R02 历史 20 项逻辑、27 组 Chromium 及最终四组结论保留；旧六组十八条保留，#126 独立 work-closing 组已完成工具、网页原画及最终门禁，见[报告](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md) |
| ART-W09 DeepSeek 旧版资产记录 | 现有鲸鱼娘/女仆 Q 版素材盘点、GIF 时间线、动作/表情映射、原生窗口验收 | Avatar / macOS / 美术审查 | 与 Release 原素材一致；不自行重画；路径、hash、时序、回执和截图有证据 | DeepSeek 原素材窗口视觉、手动及绑定回归通过，常驻 2325.037 秒完整验收，见 [AVA-A2](../quality/avatar-a2-native-acceptance.md) |

ART-W09 仅保留旧版兼容证据。C03 使用已验收的基础装与表情。

独立原生图库与手动播放循环已整合到 PR #57 基线上并通过历史 CI。[本地预览器](../../spikes/avatar/art-preview/README.md)保留单图和 4 × 2 表情板构图检查，`pose-preview.html` 保留原五组十五条和已验收 `cycle-r02` 三段整轮审阅；#126 的四原件合书使用独立工作装组，两入口默认空舞台。整图 CSS 运动或关键图硬切均不计为已完成原生动作。浏览器功能、原画判断、绑定会话常驻与合成检查分别记录。[栖光 v0.2 记录](qiguang-review-v0.2.md)仅作历史资料。

## 2. DeepSeek 原生交付

默认待机、行走、吃饭、工作/等待及八表情已在 186 × 248 pt 原生视图核对。1× 实窗、2× 离屏位图、深浅背景与回合打断按独立记录验收。[现有资产盘点与完善计划](deepseek-primary-asset-plan.md)

A2 已修正背向并腿过渡帧下移 20 个源像素、镜像颜色以及 DeepSeek 表情裁切；连续绑定会话实测 2325.037 秒，76 组样本。原画审阅和 30 分钟常驻均已完成，数值及实际收尾过程以 [A2 报告](../quality/avatar-a2-native-acceptance.md)和[常驻摘要](../quality/avatar-a2-native-residency.json)为准。

| 阶段 | 本轮交付与下一步 | 完成条件与当前状态 |
|---|---|---|
| 已完成 | 保留主线 `workshop_visual.py` / `workshop_residency.py`，整合 [workshop_visual_gallery.py](../../spikes/avatar/pet/workshop_visual_gallery.py) 与 [workshop_playback_residency.py](../../spikes/avatar/pet/workshop_playback_residency.py) | 代码头 `7c371a0dc89cc4f97f22adba6a660b13831c68b9` 的 Avatar 三个 job 与 Docs CI 均通过，包含最新裁切与 `frame_drop` |
| 已完成 | 独立审阅图库与合成播放回归 | 9 组原生、8 组 PortraitView 检查通过；图库 41 场景/164 张 PNG，默认未审阅；手动循环请求 120 秒、实测 123.083205 秒，属于合成短测；完整标准仍为 1800 秒 |
| 已完成 | 栖光同底稿八表情 | C03 原件为 E02；R01 实际网页 64+16 组、13 步同舞台切换及最终四组本地验收通过，见[#69 报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)与 [PR #71](https://github.com/lgw2023/U-AETHERIA/pull/71) |
| 已完成 | 栖光正侧背与匹配半身 | #73 / PR #74：S04/B02、八张半身、100 组网页场景、25 步切换和最终本地检查通过，见[#73 报告](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md) |
| 已完成 | 栖光关键姿势与时序 | #77 / PR #78：六姿势、两档静态、五段实播、控制与最终四组本地检查通过 |
| 已完成 | 栖光书本过渡 | #81 / PR #82：九图、三段实播、237 对网页证据与最终四组通过，保留 B04 第五稿，见[报告](../quality/qiguang-book-transitions-c03-r01-2026-11-26.md) |
| 已完成 | 栖光接触中间图 | #83 / PR #84：十图、两段、297 对网页证据、48/48 恢复与 40 次中断、最终四组门禁通过，见[报告](../quality/qiguang-book-contact-c03-r01-2026-11-26.md) |
| 本机已验收 | 栖光书本下沿出入 | #86：30 调用/十一选稿＋五原件、4×4表与192格离线实看完成；160 对静态和两档八/七段实播通过，见[报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md) |
| 本机已验收 | 栖光完整取放书节奏 | #89：复用 26 原件，三段 3480/3180/8360 ms；两档 6 次正常速度实播、十二接缝与 389 对证据通过，见[报告](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md) |
| 已完成 | 栖光完整取放书节奏 R02 | #92 / PR #93：两补帧、两档六次 R02 与六次 R01 对照、123 对证据、20 逻辑/27 Chromium 与最终四组通过，见[R02 报告](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md) |
| 专项 | 物理 2× 屏幕、WindowServer 呈现时钟与 iPhone | 独立排期；2× 离屏图不计为物理 2× 验证，不阻塞日常工具与美术迭代 |

完整常驻按[项目开发约定](../../AGENTS.md)执行连续实测 1800 秒，并记录实际起止、资源指标和退出清理。主线入口测绑定会话与 Host/Core/DSH；新增播放入口测独立手动场景，分别记证。命令归[本机操作](../../spikes/avatar/pet/README.md)，独立工具及整合证据归[本轮外观报告](../quality/avatar-appearance-review-2026-11-25.md)。

最终执行见 [Avatar CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 与 [Docs CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203)。整合前 `ee8dcb1` 证据在本轮报告中归档，原画与完整绑定常驻继续引用 A2。

以上为历史整合结果；当前及后续 PR 按[本地检查与工程交付](../delivery/ci-cd.md)运行最终提交的四组本地检查与适用专项，GitHub Actions 保持关闭。

## 3. 栖光正侧背与匹配半身 R01（已完成）

本阶段已由 [PR #74](https://github.com/lgw2023/U-AETHERIA/pull/74) 合并并关闭 [#73](https://github.com/lgw2023/U-AETHERIA/issues/73)。[正侧背与匹配半身 brief](qiguang-turnaround-halfbody-production-brief.md)和[本地任务](prompts/qiguang-turnaround-halfbody-local-codex-2026-11-26.md)保留为复现入口。[输入登记](qiguang-reference-assets.json)、[母版记录](../quality/qiguang-master-candidate-2026-11-25.md)及[八表情报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)继续作为已验收基线。#69 的八张 1086 × 1448 RGBA、无损 4 × 2 表、64+16 网页场景与 13 步切换已经完成，E02 仍为 C03 原件，E07 仍选第二稿。

本轮正面直接复用 C03，已制作侧视 S04、背视 B02 和 E02 固定视窗半身首样，并完成离线目视。三视图均为 1086 × 1448；当前源图脚底记录为正面/侧面 y=1323、背面 y=1318，侧视鞋尖投影的 x 中心与正面不同，不能写成各视角共享同一 `(x,y)` 锚点。落点与实际构图经同一舞台复核。

S04、B02 及固定视窗派生的八张半身已通过两档网页目视与同舞台切换复核。[本机审阅报告](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md)

| 项目 | 具体要求 |
|---|---|
| 输入 | [原创 brief](official-character.md)指定的两张已核验正式 PNG、C03 与本地已验收 R01 八表情；来源和摘要逐件核对，旧中性图不作为视觉依据 |
| 设定板 | 正面复用 C03，选用侧视 S04 与背视 B02；离线与实际网页已核对配饰侧别、衣装结构和各自落点，不要求不同视角的投影中心相同 |
| 半身表情 | 完整八张由本机 R01 包按 `[0,0,1086,1024]` 派生，8/8 父图摘要与源区域 RGBA 匹配，网页目视通过，沿用[表情库](expression-library.md)的名称与顺序 |
| 显示模式 | 全身与匹配半身并排及切换对照，记录两种构图的实际画布、视窗与脸部位置，不逐张自动居中 |
| 背景 | 浅色、深色、中间灰与复杂桌面底图；底图使用合成或可用的无个人数据背景 |
| 尺寸 | 浏览器先用 186 × 248 CSS px 和放大视图检查构图；原生阶段再以 186 × 248 逻辑点检查 1×/2× backing scale。记录所用单位，不能用放大图替代小尺寸评审 |
| 动作 | 本阶段先完成静态跨形态；关键姿势、帧顺序、时序、循环与终止姿态留后续动作阶段 |
| 证据 | 新侧背原稿与修订链、半身输入摘要/统一视窗/输出摘要、同尺度对照及实际预览；按[质量验收](asset-quality-standard.md)填写实际结果 |

本阶段评审聚焦侧背与 C03 是否为同一角色、配饰所属身体侧与衣装结构是否一致，以及统一半身视窗能否保留身份和八表情差异。仅沿用正式参考及已验收 C03/R01 的识别点。评审结果直接回写制作页和 OD。

### 3.1 关键姿势与切换时序 R01（已完成）

[#77](https://github.com/lgw2023/U-AETHERIA/issues/77) 已随 [PR #78](https://github.com/lgw2023/U-AETHERIA/pull/78) 完成，[制作 brief](qiguang-keyposes-timing-production-brief.md)和[本地 Codex 任务](prompts/qiguang-keyposes-timing-local-codex-2026-11-26.md)保留为复现入口。P00 是 C03 原件；P01 轻回应、P02 思考、P03 翻页、P04 同书等待、P05 空手放松为五张新候选，均为 1086×1448 透明画布，以 E02 为视觉基准。六格表、两档五背景及参考线共 72 格离线初审已完成，实际文件与审阅结论见[报告](../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md)。

现有静态捕获逐图复用；新独立入口按确定时序硬切原图，检查静止、暂停/恢复、停止、改选、隐藏和减少动态。工作与等待保留同一本书。配置时长与实测时长分开；原六图与五段分镜继续保留已验收行为。

### 3.2 书本过渡与视线落页 R01（已完成）

[#81](https://github.com/lgw2023/U-AETHERIA/issues/81) 已由 PR #82 关闭，保留[制作 brief](qiguang-book-transitions-production-brief.md)、[本地任务](prompts/qiguang-book-transitions-local-codex-2026-11-26.md)和[报告](../quality/qiguang-book-transitions-c03-r01-2026-11-26.md)。P00/P03/P04 原件不变，六张补图覆盖空手伸手、低位持书、腰前半开/闭书、松手与落页视线。九图及 108 格离线目视、90 对静态与 147 对实播/控制网页证据均完成。

可选书本组按实际依赖播放取书、放书、阅读三段；14 项纯逻辑、19 组 Chromium 和最终干净 head 四组门禁均通过。B04 第五稿在大档可见轻微下沉，脚底仍在安全区，已接受并保留，不重开返修。接触与离手中间图进入 #83。

### 3.3 接书与离手接触中间图 R01（已完成）

[#83](https://github.com/lgw2023/U-AETHERIA/issues/83) 已由 PR #84 关闭。[接触 brief](qiguang-book-contact-production-brief.md)、[本地任务](prompts/qiguang-book-contact-local-codex-2026-11-26.md)及[报告](../quality/qiguang-book-contact-c03-r01-2026-11-26.md)保留原验收。六张 T 图与四原件、120 格离线、297 对本机 PNG/UI JSON、两段两档实播、48/48 基准恢复和 40 次中断均完成；15 项逻辑、21 组 Chromium 和最终四组门禁通过。

T01 横移、T06 已离手后回撤及最大 +8 源 px 靴底差异按本轮局部接触接受，B04 第五稿的旧接受结论保留。书本入画与最终离画转入 #86，不重画这些端点。

### 3.4 书本下沿出入 R01（已完成）

[#86](https://github.com/lgw2023/U-AETHERIA/issues/86) 配套[制作 brief](qiguang-book-boundary-production-brief.md)、[简版/完整本地任务](prompts/qiguang-book-boundary-local-codex-2026-11-26.md)和[阶段报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md)。决定从固定源 y=1448 下沿画外通道进出，书位于腿靴前方；人物完整，五原件 P00/B01/T01/T06/B05 保留。U01–U06、D01–D05 共十一选稿来自30次真实生成，来源与提示词见[制作追溯](prompts/qiguang-book-boundary-imagegen-2026-11-26.md)；目标书位和实际输出分别记证。

4×4 表4344×5792的16格源像素对应、两档192格技术与实际目视均完成，无新增静态重画阻断。160 对网页静态已全部实看。boundary-enter 八段 1240 ms，终态/减少动态 T01；boundary-exit 七段 1120 ms，终态/减少动态 B05；Stop P00，P00 也是播放依赖。前景书经过靴区时使用左右可见外侧 ROI 与底行道具分别诊断，遮挡须标明。工具 `pose-0.4` 工作树 16 项逻辑与 3 组源码 VM 已通过，23 组浏览器与两档原画实播在本机通过。原三组十段和 A7 保留，实际工具/原画/最终门禁分别记证；不新增生产外部道具契约。

### 3.5 完整取放书节奏 R01（已完成）

[#89](https://github.com/lgw2023/U-AETHERIA/issues/89) 复用 P00/P03/P04、B01–B06、T01–T06、U01–U06、D01–D05 共 26 原件，P03 仅静态对照。新增 cycle-pickup 15 段 3480 ms 到 P04、cycle-putdown 14 段 3180 ms 到 P00、cycle-full 30 段 8360 ms 到 P00；依赖分别 15/14/25，Stop 与播放均需要 P00。实际配置从 Core 导出，原四组十二条保留。

两档浅深校样、PDF 与离线硬切视频单独记证；本机已完成两档三段正常速度实播（6 次完整运行）、十二处接缝同台返回、389 对网页证据、选定控制/依赖/导入/清理及 25 组 Chromium，该轮提出的 `J12（B05→P00）` 空手收手与 `J03（U06→T01）` 上移桥接已由 R02 完成。规格归[完整节奏 brief](qiguang-book-cycle-production-brief.md)，执行归[本地任务](prompts/qiguang-book-cycle-local-codex-2026-11-26.md)，实际结果归[阶段报告](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)。

### 3.6 两处平滑补帧 R02（已完成）

[#92](https://github.com/lgw2023/U-AETHERIA/issues/92) 已由 [PR #93](https://github.com/lgw2023/U-AETHERIA/pull/93) 合并关闭。该阶段已取得并查看四参考，5次真实生成选M01第四稿空手半收与M02第一稿闭书入掌桥接。两图均为1086×1448 RGBA原始输出，未作后处理；四旧端点加两补帧形成六图增量，12板/36次呈现离线静态、两份PDF版式及8接缝视频解码/抽帧检查完成。本机与已验收R01原26件组合成28目录，P03可选，两档网页专项通过，最终四组回执见 PR #93。

R02为16/15/32段、16/15/27依赖，保留3480/3180/8360 ms总时长以及B06 1600、P04回视400、末P00 300。旧五组十五条保持，两选稿已与 R01 同台比较通过。规格见[R02 brief](qiguang-book-cycle-r02-production-brief.md)，增量接收与验收见[本地任务](prompts/qiguang-book-cycle-r02-local-codex-2026-11-26.md)，实际证据见[R02记录](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)。

### 3.7 C03 基础装选型证据与制作基线（已完成）

[Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94) 按[选型材料](qiguang-c03-selection-review.md)归集正式参考、C03/E02、八表情、S04/背视 B02、匹配半身、P00–P05 与 R02 样片。原件版本、文件名和摘要来源见[审阅索引](qiguang-c03-review-index.json)，实际核对与两档观察见[本机对照记录](../quality/qiguang-c03-selection-2026-11-27.md)。已有原画验收按来源引用，不重复计为本轮执行；OD-041 按子项更新，后续 ART-W06 的资源能力、分层和接入另行交接。

### 3.8 ART-W06 栖光原生样本（已完成）

[Issue #97](https://github.com/lgw2023/U-AETHERIA/issues/97)按[brief](qiguang-native-sample-production-brief.md)使用43路/42唯一PNG、32段/8360ms。准备器核对原件后逐字节复制，时序从网页core直接导出；独立AppKit窗口使用原有WorkshopPlayer/PortraitView。macOS 原生构建、合成、原件自动及逐项目视结果见[报告](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)，最终提交与四组退出码归 [PR #99](https://github.com/lgw2023/U-AETHERIA/pull/99)。

### 3.9 ART-W07 外观工作室原型（已完成）

[Issue #101](https://github.com/lgw2023/U-AETHERIA/issues/101)提供独立 `studio-preview.html`，显式导入C03单图或完整W06目录后，按实际能力开放静态、双形态表情和R02完整轮。预览与“当前使用（演示）”分开；首帧和绑定确认分别可见，失败/取消/迟到回执保留旧确认。输入与时间表复用既有索引和`pose-preview-core.js`；没有新原画、生产Binding或角色档案写入。规格见[brief](appearance-studio-production-brief.md)，本机工作见[Codex任务](prompts/appearance-studio-local-codex-2026-11-27.md)。

### 3.10 ART-W04 书桌工作装 E02 首稿

[Issue #105](https://github.com/lgw2023/U-AETHERIA/issues/105)从正式参考中的短袖衬衣／深色马甲工作装开始，保留 C03 的脸型、短发、金星与腿带侧别、比例和空手站姿，交付 W01 透明全身候选及基础装同尺度对照。正面空手 E02 已通过本机两档四背景、参考线和四轮往返审阅。规格见[brief](qiguang-work-outfit-production-brief.md)，事实见[阶段记录](../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)，复现见[Codex 任务](prompts/qiguang-work-outfit-local-codex-2026-11-27.md)。持书与阅读静态姿势已续交 WP01/WP02，取放过渡、表情和侧背继续分项制作，ART-W04 总项继续跟踪。

### 3.11 ART-W04 工作装持书 WP01（静态原画已验收）

[#109](https://github.com/lgw2023/U-AETHERIA/issues/109)从已验收 W01 与基础装 P04 制作同角色持书等待关键姿势。启动主线为 `0e459a69de5452f13c2673d3bf44df617a190cb2`，已含 A11 与 #107。W01 原件和本次上传的 P04 参考副本已实看，WP01 第一稿已完成短袖、前臂、托手与书脊遮挡绘制；P04 副本摘要与历史原件不同，分别登记并由本机核对像素。已按[本地任务](prompts/qiguang-work-book-local-codex-2026-11-27.md)核验交付、完成实际单图／同台审阅及最终干净提交四组。规格见[brief](qiguang-work-book-production-brief.md)，事实见[阶段记录](../quality/qiguang-work-book-c03-r01-2026-11-27.md)。本机已完成 30 对计划内证据及 4 对历史补拍，四轮返回 W01 均为零像素差。

### 3.12 ART-W04 阅读 WP02 本机原画验收

已交付 WP02 垂眸阅读第一稿、15 张离线板和逐件验过的 ZIP。网页实收 10 对静态及 24 对同台往返，8 次旧图恢复均为零像素差。启动 main 为 `030e643736f226f8c467bf9a5e996bb3e39597ed`。[原画报告](../quality/qiguang-work-reading-c03-r01-2026-11-27.md) · [最终门禁与合并回执](https://github.com/lgw2023/U-AETHERIA/pull/112)

### 3.13 ART-W04 腰前合书 WP03

[Issue #114](https://github.com/lgw2023/U-AETHERIA/issues/114) 接续取放书过渡，先以 WP01 为唯一编辑目标绘制合书后仍持于腰前的静态端点，W01 只作空手对照。本机已审阅 15 张离线板、34 对 single 页面 PNG/UI JSON，8 次返回零差，生命周期通过；实际进展见[阶段记录](../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)。[制作 brief](qiguang-work-book-close-production-brief.md)和[本地任务](prompts/qiguang-work-book-close-local-codex-2026-11-27.md)规定闭书体积、左握右托、短袖遮挡及完成条件。合拢与换握中间图已续交 WP04/WP05，#126 已完成正常速度网页合书；下放初段静态 [#134 WP06](qiguang-work-book-lowering-production-brief.md) 已完成本机专项与最终四组，PR #135 已合并、#134 已 Completed；单侧撤托接续到 [#137 WP07](qiguang-work-book-support-release-production-brief.md)。

### 3.14 ART-W04 四姿势合书时序 R01（已完成）

[Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126) 已 Completed，[PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127) 已合并。四原件配置 240/240/180/540 ms，660 ms 到闭书、1200 ms 完成后保持 WP03；Stop/普通组复位 WP01，活动分镜减少动态 WP03。16 对静态、8 轮正常时钟实播及 8 份完成 JSON、12 项接缝和 22 个控制场景通过；实播完成 1203.7–1216.3 ms，六次 Stop 返回零差。最终 DCO head `8b48b842cfe940814451d90b2bf9d7fda8d8390d` 在 macOS 通过四组 `0/0/0/0`、`clean_commit=true`；受测和实际合并树均为 `df816087e674c41940f606c6458e47d9f7dc696b`。原画、工具、模拟系统偏好/隐藏及真实生命周期分别记录，失败批次保留。[brief](qiguang-work-book-closing-timing-brief.md) · [本地任务](prompts/qiguang-work-book-closing-timing-local-codex-2026-11-28.md) · [阶段 MD](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.json)。

### 3.15 ART-W06 工作装合书原生样本 R01（已完成）

[Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128) 直接复用 #126 既有 ZIP 的四张完整原件，新增独立工具 schema `qiguang-work-closing-sample/v1`、准备/校验 CLI 与四 route AppKit 入口。`WorkshopPlayer` / `PortraitView` 和共享 240/240/180/540 ms 时序保持；正常加载/Stop 回 WP01，完成/活动减少动态回 WP03，隐藏取消并保持，恢复不续播，本切片无暂停/恢复。

原生专项实看四次静态 snapshot 的 16 PNG / 4 JSON，两轮正常原件实播为 1203.660 / 1202.943 ms，控制、reload 与退出清理通过。窗口 backing 1×，离屏取证覆盖 1×/2×。最终干净 DCO head `ab476951b3bca40db868e1462dfdac6ff83d07c6` 四组 `0/0/0/0`、`clean_commit=true`；[PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129) 已合并为 `0bb4758bd27f46c6287a191699519fbe6220fb3b`，受测与合并 tree 均为 `790a1f6eacea1f7442448f2100bdaaeb52dfcb9e`，#128 已 Completed。原生可见性修复及失败批次保留在[阶段 MD](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.json)。[原生 brief](qiguang-work-closing-native-production-brief.md) · [本机任务](prompts/qiguang-work-closing-native-local-codex-2026-11-28.md)。

### 3.16 ART-W07 外观工作室工作装合书 R02（已完成）

[Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131) 在既有工作室加入 `work-closing` profile。明确分派基础装和工作装 schema，保留基础装单图、43 route / 42 PNG、双形态八表情与 R02 完整轮；工作装为独立四 route / 四全身姿势及单次 `work-close`。两套已加载卡片只切换预览；工作装正常入选/Stop 为 WP01，完成/活动减少动态为 WP03，减少动态已开时入选静态 WP03。Apply 演示首帧固定工作装 WP01 / 基础装全身 E02，须收到匹配请求的首帧和确认才改变“当前使用（演示）”。

本机完成 16 对工作静态 PNG/UI JSON、24 个两衣装双向往返阶段、四轮正常合书与四份完成 JSON。往返引用 4 次同条件的静态基线，静态和往返共 36 对实采证据。基础装 R02 完成一轮，跨衣装回执、失败、控制、清理与宽窄键盘在阶段记录单列。最终干净 DCO head `a7586faad4880ef97f8971215cd72609aeddff44` 四组 `0/0/0/0`、`clean_commit=true`；[PR #133](https://github.com/lgw2023/U-AETHERIA/pull/133) 已合并为 `2eab6cf11e041dae83b4bbdf6dec1219651a011b`，受测与合并 tree 均为 `21aacd33492de97905de8b3aff6f6464efa88cb5`，#131 已 Completed。[R02 brief](appearance-studio-work-closing-production-brief.md) · [本机任务](prompts/appearance-studio-work-closing-local-codex-2026-11-28.md) · [阶段 MD](../quality/appearance-studio-work-closing-r02-2026-11-28.md) / [JSON](../quality/appearance-studio-work-closing-r02-2026-11-28.json)。

### 3.17 ART-W04 WP06 闭书双手下放初段静态（已完成）

[Issue #134](https://github.com/lgw2023/U-AETHERIA/issues/134) 已 Completed，[PR #135](https://github.com/lgw2023/U-AETHERIA/pull/135) 已合并。WP06 保持闭书完整直立、左握金脊和右托底，书与双手相对 WP03 下移；W01 另用于衣装、身份与锚点参照。本机实看三原件和全部 15 板，实收 single 34 对真实 PNG/UI JSON，8 次切入有变化、8 次返回全图零差；4 条观察复用画面，坏图前后另有 2 张舞台 PNG。真实重载及再导入后关页分别释放 62/62 和 1/1 个 Blob URL，资源计数归零。实际生成、验包、失败批次、减少动态仿真和目视结果见[阶段 MD](../quality/qiguang-work-book-lowering-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-book-lowering-c03-r01-2026-11-28.json)。

最终受测 DCO head `d7bf90d4f35af27af72f205380446e26c1a7f3c4` 在 macOS 26.5.1 arm64 的独立干净检出上完整通过四组，`0/0/0/0`、`clean_commit=true`，耗时 331.9 秒。合并提交 `8118fd22327e5dde3fa0b4e117af478b8f4cff7d` 的 tree 与最终受测 tree 同为 `82c275b3a3d9e81345685c5e00eaad6e4989518b`，保留同期 A15 更新；完整回执归 PR #135。[WP06 brief](qiguang-work-book-lowering-production-brief.md) · [本机任务](prompts/qiguang-work-book-lowering-local-codex-2026-11-28.md)。

### 3.18 ART-W04 WP07 闭书单侧撤托静态（已完成）

[Issue #137](https://github.com/lgw2023/U-AETHERIA/issues/137) 已 Completed，[PR #139](https://github.com/lgw2023/U-AETHERIA/pull/139) 已合并。WP07 只补左手承重、右手撤托这一张静态：左指与拇指握住金脊，右掌与书底形成可读间隙；完整直立闭书保留 WP06 的正前路径、高度和体积。WP06／WP07／W01 三原件及 15 张离线板已完成主审与独立审阅，本机完成 34 对真实 PNG/UI JSON、8 次切入有变化、8 次返回全图零差、4 条可信点选观察及生命周期。实际原画和验包结果见[阶段记录](../quality/qiguang-work-book-support-release-c03-r01-2026-11-28.md)。[制作 brief](qiguang-work-book-support-release-production-brief.md) · [本机任务](prompts/qiguang-work-book-support-release-local-codex-2026-11-28.md)。

最终受测 DCO head `6d5a57e0a98b2259407d0aa59c801f11b9972d03` 在 macOS 26.5.1 arm64 的独立干净检出完整通过四组，`0/0/0/0`、`clean_commit=true`，耗时 327.399 秒。合并提交 `89bbb7ec2aeb6faabddfdb65037b1ee1ee93e5ed` 的 tree 与受测 tree 同为 `6703eba578f19a94acbfc7dd3f0280759348c81a`；最终回执归 PR #139。

工作装后续放书沿用基础装已验收的源 `y=1448` 下沿画外通道，按接触→离手→越界→收手补齐，最后回到 W01。WP07 撤托与 WP08 最后离手初段静态均已完成；WP09–WP14 下降、下沿离场与收手静态组已随 PR #143 完成；#144 接续正常时钟放书与播放控制专项。四帧 work-closing、W06 原生与 W07 工作室接口保持。分镜范围见[动作库](motion-library.md#8-工作装合书撤托与下沿收尾)。

### 3.19 ART-W04 WP08 闭书最后离手初段静态（已完成）

[Issue #140](https://github.com/lgw2023/U-AETHERIA/issues/140) 已 Completed，[PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141) 已合并。该阶段接续已验收 WP07，制作左手解除最后握脊、双手均离书且书初始下移的一张静态。三次真实生成中，前两稿因书过早降到腿前及左臂撤幅过大未选；第三次仅输入 WP07，第三稿经主审及独立离线审阅后选定。两档可见左拇指／指腹离开金脊，露出的金脊连续，左肘仍弯、袖腕连接自然，右手接续 WP07。书仍遮中央带扣，底略过短裤翻边，完整直立并保持体积。三原件和全部 15 板已实看，20 PNG 完整解码，原尺寸三格逐 RGBA 相等；三次输入、提示词和输出均保留。

WP08 相对 WP07 头顶高 1、左靴底低 2、右靴底低 3 源像素；大档参考线可见靴底略低，离线并排未见明显整身跳位，本机同台可见轻微靴底高差。本机实收 34 对，8 次切入有变化、8 次返回全图零差，4 条可信点选观察及生命周期通过。最终四组与合并树见[PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141)。实际记录见[阶段 MD](../quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.json)，制作与操作见[brief](qiguang-work-book-hand-release-production-brief.md)和[本机任务](prompts/qiguang-work-book-hand-release-local-codex-2026-11-28.md)。

### 3.20 ART-W04 WP09–WP14 下降、下沿离场与收手静态组（已完成）

WP09–WP14 六张静态已验收，[PR #143](https://github.com/lgw2023/U-AETHERIA/pull/143) 已合并、[Issue #142](https://github.com/lgw2023/U-AETHERIA/issues/142) 已 Completed，受测与合并树一致。工作装累计 W01、WP01–WP14 共 15 张已验静态。本机实看八原件及 15 板，实收 88 对，8 次新端点返回全图零差；60 次可信改选形成 8 条/64 阶段观察，生命周期与最终四组均通过。[静态组 brief](qiguang-work-book-exit-production-brief.md) · [阶段记录](../quality/qiguang-work-book-exit-c03-r01-2026-11-28.md)。

八图一次建立两档四底及参考线 80 对静态主矩阵，另采 8 对端点返回，主实采共 88 对。四种浅深舞台条件自然正反点选共 60 次可信改选，形成 8 条、64 阶段观察；反序的四个 W01 起点复用正序终点，画面复用不加算实采。原件、板图与来源在仓库外交付；8 次端点与基准逐 RGBA 相等。

### 3.21 ART-W04 闭书放下与下沿离场时序 R01（本机已验收，PR #145 已合并）

已完成的 [#144](https://github.com/lgw2023/U-AETHERIA/issues/144) 提供独立 `work-putdown` 单次放书：WP03→WP06→WP07→WP08→WP09→WP10→WP11→WP12→WP13→WP14→W01，共 11 相位，本机实播保留 1860 ms。普通选组与 Stop 回 W01，Play 从 WP03 开始，自然完成及活动减少动态保持 W01；原件正常时钟八轮通过，工程回执见 PR #145。[放书时序 brief](qiguang-work-book-putdown-timing-brief.md) · [本机任务](prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [阶段记录](../quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md)。

已验持时为 WP03 240 ms、WP06/07/08 各 180 ms、WP09–WP14 各 120 ms、W01 360 ms。实收 44 对静态、8 轮正常时钟及 8 份完成 JSON、40 项接缝观察；控制与生命周期按本轮任务逐案记证。已有 1200 ms 合书与原生/工作室能力保持各自已验配置，跨组完整串接另立明确脚本。

### 3.22 ART-W04 合书至空手完整串接 R01

[#146 工作装合书至空手完整串接 R01](qiguang-work-close-putdown-brief.md) 将十四相位放在同一时间线上。四条件原件实播保留 2820 ms，共享 WP03 驻留 540 ms 后直接下放，W01 驻留 360 ms 后结束。[实播与控制记录](../quality/qiguang-work-close-putdown-r01-2026-11-29.md)。

## 4. 先行处理的具体缺口

WP04 在 WP01 展开书与 WP03 腰前闭书之间补上窄 V 页口和左指开始换握的一步。本机 34 对网页证据、8 次返回零像素差、4 条顺序观察及生命周期均已完成；最终干净 head 四组全 0，受测树与合并树一致。[PR #119](https://github.com/lgw2023/U-AETHERIA/pull/119) 已合并为 `3286fd314580b5410ac5a14440750e2a074d8c52`，[Issue #118](https://github.com/lgw2023/U-AETHERIA/issues/118) 已 Completed。见[WP04 制作 brief](qiguang-work-book-closing-production-brief.md)与[阶段记录](../quality/qiguang-work-book-closing-c03-r01-2026-11-28.md)。

**WP05 已完成：** [Issue #123](https://github.com/lgw2023/U-AETHERIA/issues/123) 已 Completed，[PR #125](https://github.com/lgw2023/U-AETHERIA/pull/125) 已合并。第二稿保持头脚、E02 与身份，通过转书、下移握脊和承托静态审阅；本机实看 15 板，收齐 34 对真实 PNG/UI JSON、8 次返回零差和 4 条三姿势顺序观察，最终门禁归 PR #125。[制作 brief](qiguang-work-book-turn-production-brief.md) · [本地任务](prompts/qiguang-work-book-turn-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-book-turn-c03-r01-2026-11-28.md)。四姿势网页时序 #126、原生样本 #128 与工作室 #131 均已验收；#134 WP06 下放初段与 #137 WP07 单侧撤托静态亦已验收合并；WP08 #140 / PR #141 与 WP09–WP14 #142 / PR #143 亦已验收合并，当前 #144 接续正常时钟放书与控制。

| 缺口 | 下一步设计产物 | 对应决策/验收 |
|---|---|---|
| 物理 2× 屏幕与 iPhone 未实测 | 单独的平台观察记录，注明实际设备与 backing scale | OD-011 / OD-015；ART-QA |
| 栖光绑定会话 | 基础装和工作装均可显式启用三种静态跟随表情，手选优先 | [会话跟随 R01](../quality/qiguang-pet-state-follow-r01.md) |
| 栖光原生外观管理窗口 | macOS 桌宠右键及鱼形菜单，管理默认形象及两套衣装，分别预览和控制实际桌宠 | [原生管理 R01](../quality/qiguang-appearance-manager-r01.md) |
| DeepSeek 本机绑定会话 | WorkshopFollower 自动映射最新回合，手动与 Stop 优先。跨平台映射继续评审 | OD-010；[表现映射](../specifications/avatar-state-to-expression-mapping.md) |
| 栖光原生资源交接 | #97 基础装与 #128 工作装独立样本及最终四组均已验收，PR #99 / #129 已合并；本机静态绑定已完成 | OD-041 / ART-W01 / ART-W06；原画与网页已验收子项保持 |
| 工作装资源尚未齐全 | 17 张已验静态含 W01、WP01–WP14 与[工作装 E01/E07](../quality/qiguang-work-expressions-c03-r01-2026-11-30.md)；[#182](../quality/qiguang-pet-work-expressions-r01.md) 已完成空手三表情制包、手选、独立预览与会话跟随，视角与分层继续分项 | ART-W04 / ART-W06 / ART-W07 / OD-041；静态、时序和完整衣装分开记录 |
| 外观生产绑定 | #101 / PR #103 与 #131 / PR #133 两衣装工作室演示已完成，macOS 已交付静态绑定和真实桌宠首帧确认，跨平台 Binding 契约仍为 Proposed | ART-W07 / Proposed UI与Binding；原件页面结论保留 |
| 六款透明 Q 版与 Qwen/GLM 白底立绘的能力差异 | 保留现状记录，新增透明 Q 版与动作后续独立排期 | OD-041；不纳入当前完成条件 |
| 可用素材与可发行资源不同 | 对选中成品建立逐件来源与渠道记录 | OD-012；[资产政策](../product/avatar-asset-community-policy.md) |

## 5. 决策与依赖

- **OD-041**：角色体系与优先级已确认；C03 基础装的母版、八表情、跨形态、六姿势和 R02 网页样片为已验收制作基线。两套栖光衣装的本机运行能力已接入。后续原画、Live2D 分层建模、跨平台呈现与发行资格各自评审。
- **OD-010**：自动表情/动作默认值、并发与恢复、Profile 数量、展示尺寸和自动换装。美术建议只作为评审输入。
- **OD-011 / OD-015**：桌面与 iPhone 渲染后端、资源组织和平台实现；建模规范不替代技术选型。
- **OD-012**：资源清单与可发行来源；不把文档中的制作字段添加到运行时 manifest。
- **OD-001**：视觉成长候选涉及人格习惯时的产品范围和控制方式；衣装纪念物不会自行升级 GROW-001。

决策与最终选型统一记录于 [Open Decisions](../implementation/open-decisions.md)，本页只维护工作进度和交付依赖。

## 6. 每次交付记录

| 字段 | 记录内容 |
|---|---|
| 产物 | 工作包、角色/衣装/动作名、版本和文件/设计稿入口 |
| 设计依据 | brief 版本、适用 OD、采用与未采用建议 |
| 视觉检查 | ART-QA 编号、预期、实际结果、尺寸/背景与证据 |
| 技术检查 | 客户端、后端、模型/包版本、实现提交；未运行写明未运行 |
| 待办 | 具体问题、下一产物和负责领域 |

已有的 [macOS 工坊回归](../quality/avatar-workshop-macos-regression-2026-11-24.md) 与[素材审计](../quality/avatar-workshop-asset-rights-audit-2026-11-24.md)继续保留原基线；新增样张使用独立交付记录。历史制作文档检查见[外观文档审查](../quality/avatar-art-direction-review-2026-11-24.md)，Web 工具历史结果见[预览器复核](../quality/avatar-art-preview-review-2026-11-24.md)。

当前真实原画与绑定会话的完成证据以 [AVA-A2](../quality/avatar-a2-native-acceptance.md)为准；离屏图库和独立合成循环按[本轮外观报告](../quality/avatar-appearance-review-2026-11-25.md)保留自己的提交与运行环境。短时合成结果不代替完整常驻，工具通过也不计为栖光正式女性资源制作完成。

本地 Codex 直接维护各阶段 Issue，已有对应工单时更新原单，记录目标、基线、输入、必读文档、范围、产物、验证命令、完成条件和实际结果。需要新图时按[绘图与回传](README.md#绘图与回传)准备提示词和参考素材。

独立放书入口为 #144 [放书时序 brief](qiguang-work-book-putdown-timing-brief.md)及[本机任务](prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md)。#61 / #69 / #73 / #77 / #81 / #83 / #86 / #89 / #92 / #94 / #97 / #101 / #105 / #109 / #111 / #114 / #118 / #123 / #126 / #128 / #131 / #134 / #137 / #140 / #142 均作为完成基线保留；R02 事实归[报告](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)，选型事实归[C03 制作基线](qiguang-c03-selection-review.md)。

[#148 工作装合书至空手原生样本 R01](https://github.com/lgw2023/U-AETHERIA/issues/148) 使用独立十四源样本，显式 Play 从 WP01 开始，2820 ms 后回 W01。见[制包、构建及本机验收命令](../art-direction/prompts/qiguang-work-close-putdown-native-local-codex-2026-11-29.md)和[原件实窗记录](../quality/qiguang-work-close-putdown-native-r01-2026-11-29.md)。
