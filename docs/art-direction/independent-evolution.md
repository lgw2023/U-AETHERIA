# 外观子系统的独立演进

**版本：** v0.19 · **日期：** 2026-11-29 · **关联：** AVA-001 / MOD-13 · **基线：** `main@0ab7823ffe4df9dcd080f09188be053b7170519d`，保留 DeepSeek/A2–A15、C03/R02、ART-W06/W07、15 张工作装已验静态与 1200 ms 四姿势合书。PR #143 已合并、#142 已 Completed；已完成的 #144 提供独立放书时序 R01，1860 ms 已通过本机原件实播，最终提交门禁见 PR #145。

外观工作可在同一仓库内相对独立地排期、制作和复核。文档、原图构图检查、动画播放与原生回归均可持续交付；DeepSeek 已有原生桌宠和会话联动，后续沿现有接口完善显示质量。只有改变自动表现语义、绑定流程或生产资源契约时，才需要到对应定义入口协调。当前不另建仓库，也不增加公开 API 或生产资源格式；#128 的 `qiguang-work-closing-sample/v1` 是已验收的本地工具私有交接格式，#131 工作室按同一来源核对后读取。

## 1. 目录与交付节奏

| 内容 | 维护位置 | 独立交付单位 |
|---|---|---|
| 造型、表情、动作、衣装和制作说明 | `docs/art-direction/` | 一次可核对的设计修订，关联 ART-W 与适用决策 |
| 本地交互和构图检查 | `spikes/avatar/art-preview/` | 可直接打开的工具版本、运行说明与检查证据 |
| 原画与绑定会话验收 | `spikes/avatar/pet/`；[实窗取图](../../spikes/avatar/pet/workshop_visual.py)、[绑定会话常驻](../../spikes/avatar/pet/workshop_residency.py) | 原画逐次赋图、回执与 Host/Core/DSH 常驻证据；A2 已完成 |
| 独立工具回归 | [离屏审阅图库](../../spikes/avatar/pet/workshop_visual_gallery.py)、[手动播放循环](../../spikes/avatar/pet/workshop_playback_residency.py) | 41 场景/164 张 PNG 的可填写记录、独立合成 CI 与手动场景驻留 |
| 概念图与实验样张 | 图稿单独交付；仓库记录 brief、prompt、摘要与复核入口 | 角色候选版本、图稿入口、用途与来源记录 |
| 实际执行结果 | `docs/quality/` | 绑定提交、资源版本与运行环境的记录 |

工具版本、图稿版本、制作规范版本分别记录，不用一个版本号暗示三者同时成熟。图稿修订保留上一版可复核入口；预览器修订不要求重画素材；同一素材可用不同工具版本复查。仓库保持代码、文档与合成测试夹具；私有原图通过本地素材路径载入，不加入源码或编码进脚本。一次切片通过 PR 提供工具和制作记录；涉及新图稿时另附相应版本与入口。

## 2. 哪些工作可独立，哪些需要联调

| 工作 | 现在可独立推进的产物 | 何时需要其他模块 | 对接依据 |
|---|---|---|---|
| 蓝色大肥鱼主线 | 使用精选包中的鲸鱼娘/女仆 Q 版原素材，检查原生构图、动作切换与持续运行 | 原生能力已有实现；新的自动语义或展示 Profile 改动才进入对应协调流程 | [DeepSeek 主线计划](deepseek-primary-asset-plan.md)、AVA-001、ADR-0005、OD-010/011/015 |
| 栖光女性辅助角色 | 维护已验收C03基线；#97独立原生样本复用共用播放器/视图，接收双形态表情及R02完整轮 | 原生专项已通过；分层、建模与生产绑定分别交接 | [原生样本brief](qiguang-native-sample-production-brief.md)、[选型材料](qiguang-c03-selection-review.md)、OD-041 |
| 外观工作室原型 | #101 / PR #103 的 C03 页面及 #131 / PR #133 两衣装工作室 R02 均已验收合并；工作装四姿势合书、两衣装预览及两阶段演示回执保持 | 生产 Core Binding 与主工程角色管理各自交接 | [工作室 R02 brief](appearance-studio-work-closing-production-brief.md)、ART-W07、Proposed UI |
| 模型拟人化角色 | 保留已有八款设计与资源，R 系列推进[DeepSeek Q 版建模](feiyu-studio.md) | 后续独立排期，逐角色核对公开视觉来源和资源能力 | AVA-001、OD-012、OD-041 |
| 构图与透明素材 | 统一画布、脚底线、深浅背景与小尺寸对照 | 原生窗口、实际屏幕 scale、纹理限制和平台显示验收 | [Q 版规范](chibi-design.md)、OD-010 / OD-011 / OD-015 |
| 表情和动作设计 | 现有动作时序、打断、恢复与静态替代的实现和复核；新角色关键姿势设计 | 新动作格式、通道并发、自动触发语义、口型和恢复策略变更 | [Coordinator](../specifications/avatar-presentation-coordinator.md)及既有表现映射 |
| 衣装设计 | 15 张静态、#126 网页合书、#128 四 route 原生样本和 #131 工作室已验收；#144 接续独立网页放书时序与控制 | 原生放书、表情、视角、分层、能力映射与生产应用各自交接 | [放书时序 brief](qiguang-work-book-putdown-timing-brief.md)、[工作室 R02 brief](appearance-studio-work-closing-production-brief.md)、[Binding](../specifications/outfit-and-presentation-binding.md) |
| 本地预览工具 | 图片/表情板导入、背景、尺寸、锚点、静止与检查记录 | 接入应用的资源选择、回执或权威状态时 | 现有 UI、Binding 与 Coordinator 规格 |
| 模型与生产资源 | 按选定后端准备分层、静态回退和资源清单 | Live2D/序列帧适配、包安装、性能和跨平台验证 | [Live2D 交接](live2d-production.md)、[Asset Pipeline](../specifications/asset-pipeline.md) |

蓝色大肥鱼作为 P0 主线，现有桌宠固定使用 Release 中已有的蓝发女仆鲸鱼娘 Q 版资产与 GIF。PR #57 的 [A2 验收](../quality/avatar-a2-native-acceptance.md)已完成原画审阅、背向帧放置/镜像颜色/表情裁切修正及 2325.037 秒绑定会话常驻；后续独立工具沿用这些修复。栖光是 P1 女性辅助形象，制作依据为用户提供的两张正式女性 PNG；v0.2 中性稿仅作历史记录，不能作为女性母版底稿。八模型拟人角色的既有六款透明 Q 版与 Qwen/GLM 两款立绘继续保留，除 DeepSeek Q 版研究外的新增制作独立排期。

## 3. 与 Core 和运行时的连接

本地预览器只持有本次查看的素材、表情选择和播放控制。导出的 JSON 用于复核画面设置，是工具自身的记录格式；不作为运行时 manifest、Core 事件、人格输入或自动验收结论。

正式接入沿用已有职责：

1. **Core 保有角色身份、记忆、人格及对话状态。** 外观选择、动作回执和概念稿中的气质描述不会写回这些对象。
2. **Coordinator 选择并协调表现。** 预览器的手动动作不能自行成为自动语义策略；资源能力由目标 Renderer 验证。
3. **Binding 管理预览到应用的提交。** 用户选择先进入待应用状态，由最新 generation 的首帧成功回执确认；失败保留此前有效外观。
4. **Asset Pipeline 管理生产资源。** 安装、版本、依赖、来源与平台兼容继续使用既有流程。制作标注和工具字段不另立一套公共契约。

现有 DeepSeek 原生联动在启动时显式绑定 Core、角色和会话，按既有映射选择动作与表情；手动选择后显式恢复自动模式。这是已有运行路径，不由美术预览器定义新策略。相关实现与回执证据归[DeepSeek 主线计划](deepseek-primary-asset-plan.md)及[本机操作](../../spikes/avatar/pet/README.md)。

栖光基础装复用既有会话投影和八表情包。Core 负责角色、会话、命令与成功绑定。Renderer 校验全身原件并确认实际绘制。表现阶段只进入工坊回执记录。[静态跟随映射](../specifications/avatar-state-to-expression-mapping.md#栖光基础装静态跟随-r01)

如果迭代确实需要改动上述职责或字段，在对应定义入口推进；普通图稿、预览交互、播放器修复与文档修订按本目录工作包持续完成。DeepSeek 继续作为默认主角；栖光作为女性辅助陪伴角色逐步推进，不归入模型角色体系。

## 4. 每轮做成可复核的切片

一次切片至少包含：明确的制作目标、带版本的图稿/源文件入口、可运行预览器、复现设置，以及实际执行记录。记录中区分已发现的问题、尚未执行的检查和下一次具体修订，不用“已交付”概括所有完成度。

本地 Codex 按[交付计划](delivery-plan.md)维护阶段 Issue，直接推进开发与验收。需要用户出图时，按[绘图与回传](README.md#绘图与回传)准备材料。

母版 #61、八表情 #69、跨形态 #73、六姿势 #77、书本 #81、接触 #83、下沿 #86、整轮 #89、补帧 #92、选型 #94、原生样本 #97 与工作室 #101 均已完成。工作装静态 #105/#109/#111/#114/#118/#123/#134/#137/#140/#142、网页时序 #126、原生样本 #128 与工作室 #131 均保留已验收结论。已完成的 [#144](https://github.com/lgw2023/U-AETHERIA/issues/144) 提供独立 `work-putdown` 单次放书：WP03→WP06→WP07→WP08→WP09→WP10→WP11→WP12→WP13→WP14→W01，共 11 相位，本机实播保留 1860 ms。普通选组与 Stop 回 W01，Play 从 WP03 开始，自然完成及活动减少动态保持 W01；原件正常时钟八轮通过，工程回执见 PR #145。[放书时序 brief](qiguang-work-book-putdown-timing-brief.md) · [本机任务](prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [阶段记录](../quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md)。四帧合书、原生和工作室接口保持；基础装来源仍归[C03 制作基线](qiguang-c03-selection-review.md)和[索引](qiguang-c03-review-index.json)。

| 阶段 | 本轮拿得出的证据 | 下一阶段所需补充 |
|---|---|---|
| 概念制作 | 图稿、brief 与参考记录、候选差异 | 角色识别点、左右侧、跨表情和跨形态一致性复核 |
| 本地检查 | 工具版本、CSS 画布尺寸、背景、导出设置及截图 | 逐项美术判断；统一画布与锚点的修订 |
| 技术适配 | 分层/模型/帧序、静态回退、能力映射 | 目标 Renderer 加载和实际客户端检查 |
| 原生接入 | 首帧与切换、失败保留、停止/减少动态、合成回归和实际运行结果 | 按实际改动补 ART-QA 与平台记录；完整常驻标准为 1800 秒，DeepSeek A2 已完成 |

浏览器 **186 × 248 CSS px** 舞台用于小尺寸构图对照；放大到 372 × 496 CSS px 用于看细节。macOS 使用 **186 × 248 逻辑点**。A2 已核对物理 1× 窗口和 2× 离屏位图；`workshop_visual_gallery.py` 的 1×/2× 同样表示离屏原生渲染密度，不能计为物理 2× 屏幕或 iPhone 验收。

[项目开发约定](../../AGENTS.md)规定完整常驻为连续实测 **1800 秒（30 分钟）**。A2 的 2325.037 秒属于已完成的真实素材绑定会话观测。最终整合代码头 `7c371a0dc89cc4f97f22adba6a660b13831c68b9` 的 [Avatar 三个 job](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 与 [Docs CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203) 均通过：9 组原生、8 组 PortraitView、41 场景/164 张图库及最新裁切/`frame_drop` 检查通过，独立播放请求 120 秒、实测 123.083205 秒。该次是合成短测，与 A2 完整常驻分别记证；整合前 `ee8dcb1` 证据归档于[本轮报告](../quality/avatar-appearance-review-2026-11-25.md)。

## 5. 当前推进顺序

1. **保留栖光静态基线（P1）。** #61 C03、#69 八表情、#73 S04/B02 与八张固定视窗半身均已完成本机网页审阅；C03 原件保留为 E02。各版本继续保留原图、来源及实际证据，不重复列为待完成。
2. **保留已归集的 C03 基础装选型证据。** [R01](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)和 [R02](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)均已验收。R02 两档六次真实运行及六次 R01 对照、123 对原画证据、64/64 同页像素比较、20 逻辑/27 Chromium 与最终四组通过；M01 第四稿与 M02 第一稿各保持 120 ms，已接受的站位与书位变化保留。#94 已将它们与静态资源汇入[选型材料](qiguang-c03-selection-review.md)，来源和本轮新增证据继续分别追溯。
3. **持续使用已完成的工具基线。** PR #57 原生修复与新增图库/手动循环的整合 CI 已通过。图库每次默认未审阅，独立循环默认 1800 秒，短时合成 CI 与主线绑定会话常驻分别记证。
4. **保留 ART-W06／W07 完成基线。** #97 基础装原生样本和 #101 工作室原型均已验收合并，实际能力和演示回执分别见[原生记录](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)与[工作室记录](../quality/appearance-studio-prototype-r01-2026-11-27.md)。#128 工作装原生样本的 16 PNG / 4 JSON、两轮原件实播、控制清理与最终四组也已完成，PR #129 已合并；详见[工作装原生记录](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md)。
5. **保留 ART-W07 工作室工作装合书 R02。** #131 保留 C03 单图及完整 43 route / 42 PNG 样本，按 schema 接入四 route 工作装，两套已导入衣装可同页切换预览。工作装只提供四个全身姿势和共享 240/240/180/540 ms 合书；演示 Apply 首帧固定 WP01 / C03 全身 E02。本机已采工作静态 16 对、两衣装往返 24 个阶段、四轮合书及四份完成 JSON，基础装完整播放一轮。回执、控制、清理和宽窄键盘见阶段记录，最终干净 head 四组均为 0；[PR #133](https://github.com/lgw2023/U-AETHERIA/pull/133) 已合并、#131 已 Completed，受测与合并树相同。生产 Binding 继续独立交接。[brief](appearance-studio-work-closing-production-brief.md) · [本机任务](prompts/appearance-studio-work-closing-local-codex-2026-11-28.md) · [阶段记录](../quality/appearance-studio-work-closing-r02-2026-11-28.md)。
6. **保留 ART-W04 WP08 完成基线。** WP08 [PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141) 已合并、[Issue #140](https://github.com/lgw2023/U-AETHERIA/issues/140) 已 Completed，受测与合并树一致。本机 34 对、8 次返回零差、4 条观察、生命周期与最终四组均已完成。九张工作装静态继续保留；前序实际生成和验收归[WP08 记录](../quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.md)。
7. **保留 ART-W04 WP09–WP14 完成基线。** WP09–WP14 六张静态已验收，[PR #143](https://github.com/lgw2023/U-AETHERIA/pull/143) 已合并、[Issue #142](https://github.com/lgw2023/U-AETHERIA/issues/142) 已 Completed，受测与合并树一致。工作装累计 W01、WP01–WP14 共 15 张已验静态。本机实看八原件及 15 板，实收 88 对，8 次新端点返回全图零差；60 次可信改选形成 8 条/64 阶段观察，生命周期与最终四组均通过。[阶段记录](../quality/qiguang-work-book-exit-c03-r01-2026-11-28.md)。
8. **已完成的 ART-W04 独立放书时序 R01。** 已完成的 [#144](https://github.com/lgw2023/U-AETHERIA/issues/144) 提供独立 `work-putdown` 单次放书：WP03→WP06→WP07→WP08→WP09→WP10→WP11→WP12→WP13→WP14→W01，共 11 相位，本机实播保留 1860 ms。普通选组与 Stop 回 W01，Play 从 WP03 开始，自然完成及活动减少动态保持 W01；原件正常时钟八轮通过，工程回执见 PR #145。[放书时序 brief](qiguang-work-book-putdown-timing-brief.md) · [本机任务](prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [阶段记录](../quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md)。 本机实收 44 对静态、8 轮实播/8 完成 JSON、40 项接缝观察，控制与清理单独计数。
9. [#146 工作装合书至空手完整串接 R01](qiguang-work-close-putdown-brief.md) 将十四相位放在同一时间线上。四条件原件实播保留 2820 ms，共享 WP03 驻留 540 ms 后直接下放，W01 驻留 360 ms 后结束。[实播与控制记录](../quality/qiguang-work-close-putdown-r01-2026-11-29.md)。
10. **其他专项。** 生产绑定、分层建模分别落实。物理 2× 屏幕、真实系统减少动态、WindowServer 呈现时钟与 iPhone 独立排期，其余七款扩展继续暂缓。

[本地预览器](../../spikes/avatar/art-preview/README.md)默认空舞台，导入角色原图后用于构图对照；旧几何角色与栖光中性提示词均不再作为当前角色制作入口。工作包进度归[交付计划](delivery-plan.md)，DeepSeek 细项归[主线计划](deepseek-primary-asset-plan.md)，操作归[本机说明](../../spikes/avatar/pet/README.md)，本轮结果归[外观复核报告](../quality/avatar-appearance-review-2026-11-25.md)。场景定义仍在[美术质量验收](asset-quality-standard.md)，事实归口遵循[文档协调规范](../implementation/documentation-coordination.md)。

栖光单图与八表情继续复用既有预览/捕获；多姿势使用独立 `pose-preview.html`。R01 `cycle` 三条与原四组十二条已验收配置保持，复用同一调度、来源缓存与完整画布；R01依赖分别15/14/25，P03可缺省。已验收 `cycle-r02` 在相同总时长中插入 M01/M02，依赖 16/15/27；六图增量与已验收 R01 的 26 原件已在本机组合为 28 图目录并通过审阅。换组取消旧时序并保留确认原图，制作标签/审阅 JSON 不写入公共契约。A8、DeepSeek 与原生路径保留；实际工程、离线和本机状态见[R02 报告](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)；[R01 报告](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)保留 18 逻辑/25 Chromium 等历史证据，历史 16 逻辑/23 浏览器与下沿实看见[下沿报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md)。现有原生图库和手动播放循环固定支持已审计 DeepSeek 输入，不能将栖光单图改名塞入 `--pack`，也不能继承 DeepSeek 的通过状态。原件核验归[输入记录](../quality/qiguang-reference-intake-2026-11-25.md)，C01–C03 制作、离线校样及浏览器任务归[母版执行记录](../quality/qiguang-master-candidate-2026-11-25.md)。

项目现按[本地检查与工程交付](../delivery/ci-cd.md)在最终干净提交完成四组检查与适用专项，GitHub Actions 保持关闭。上文托管 CI 链接仅保留历史证据；图稿目视与合成工具结果分别记录。

工作装 WP02 已通过本机静态阅读验收。WP01 ↔ WP02 与 W01 ↔ WP02 在两档浅深底均可往返，8 次返回旧图的截图逐像素恢复。其[阶段记录](../quality/qiguang-work-reading-c03-r01-2026-11-27.md)保留已完成结论；WP03 腰前合书、WP04 合拢、WP05 转书换握、#126 正常时钟网页合书、#128 独立原生样本和 #131 两衣装工作室均已验收。WP06 的 34 对、8 次返回零差、4 条观察、生命周期和最终四组均已完成，[PR #135](https://github.com/lgw2023/U-AETHERIA/pull/135) 已合并、[#134](https://github.com/lgw2023/U-AETHERIA/issues/134) 已 Completed，受测与合并树一致；该静态结果不承担工作装完整离场。WP07 单侧撤托也已验收合并，[PR #139](https://github.com/lgw2023/U-AETHERIA/pull/139) 与 [#137](https://github.com/lgw2023/U-AETHERIA/issues/137) 保留完成结论；WP08 #140 / PR #141 与 WP09–WP14 #142 / PR #143 均已完成；当前 #144 的新放书时序按实际实播与控制结果单独记证。A15 [PR #132](https://github.com/lgw2023/U-AETHERIA/pull/132) 已合入并保留，A16 [#136](https://github.com/lgw2023/U-AETHERIA/issues/136)、iOS [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 与生产 Binding 各有独立范围。
