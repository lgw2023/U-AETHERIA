# 宠物外观与角色美术

## 绘图与回传

本地 Codex 统一负责四线开发。R 系列维护 AVATAR-STUDIO 的通用建模、渲染和动作能力，推进 Q 版栖光与[蓝色大肥鱼](feiyu-studio.md)的分层建模、连续动作和互动。H 系列独立推进栖光类真人角色的造型、多视角原画、分层和动态适配。通用工具通过测试后，仍需用 H 系列实际资产验证角色效果。

需要 Gemini 新画、补绘或返修时，按[项目开发约定](../../AGENTS.md)执行。

1. 本地 Codex 把可复制的提示词和已核对使用范围的参考文件一起交给用户。按上传顺序说明每张图的用途，写清保留项、改动部位、画幅、背景和输出格式。
2. 用户在 Gemini 中提交提示词和参考图，将生成的原件发回。本地 Codex 不操作 Gemini，也不代传素材。
3. 本地 Codex 保留原件和版本信息，核对格式、尺寸与摘要，对照参考图检查角色一致性和实际显示效果。需要返修时，给用户更新后的提示词和相应参考图。美术验收与工程验收分别记录。

下方历次制作简报、工具调用和阶段任务词供追溯与复现。复用时按上述分工执行。

**本机 PetWindow 当前能力**　默认卡可从已登记八模型精选 ZIP 安装或修复 24 件 DeepSeek 原件及原始索引。退出并重开后优先载入本机私有安装。默认 DeepSeek 与两套栖光衣装共用[原生管理窗](../../spikes/avatar/pet/README.md#默认-deepseek-外观管理)。栖光基础装 E02 与工作装 W01 均支持静态绑定、首帧确认与重开恢复。各自可安装并显式播放一次完整动作。基础装取书、阅读、放书共 32 相位、8360 ms，工作装合书至空手共 14 相位、2820 ms。已确认基础装可安装全身八表情，工作装可安装三表情。两套衣装手选后均静态保持，可随时恢复平静。绑定会话后可显式启用平静、认真与自然微笑的静态跟随。[会话跟随 R01](../quality/qiguang-pet-state-follow-r01.md) · [八表情实接](../quality/qiguang-pet-base-expressions-r01.md) · [操作入口](../../spikes/avatar/pet/README.md#已绑定基础装的取书阅读放书) · [实窗记录](../quality/qiguang-pet-base-motion-r01.md)

**历史制作记录 · 2026-11-29：C03 基础装 ART-W06/W07、工作装六张静态原画及 #126 网页合书时序均已验收；工作装原生样本 PR #129 已合并、#128 已 Completed；#131 工作室工作装合书 R02 已通过本机原件网页专项，最终提交回执归 PR #133；#150 接入十四姿势完整动作，本机专项与最终门禁归 PR #151；未决制作建议仍为 Proposed · Feature：AVA-001 · Module：MOD-13。**

本目录把外观需求转成美术、动画、建模和界面设计可共同使用的交付要求。目标是让角色在桌面小尺寸下容易辨认，在待机、表情、动作和衣装之间保持连续，并形成适合长期陪伴的表现节奏。

当前三套外观共用原生选包、独立预览、资源详情、桌宠轻触及显示与交互设置。原画审阅、运行能力、本机平台实测和发行资格见[macOS 阶段能力矩阵](../quality/macos-avatar-integrated-r01.md)。

## 1. 制作阶段记录

WP04 在 WP01 展开书与 WP03 腰前闭书之间补上窄 V 页口和左指开始换握的一步。本机 34 对网页证据、8 次返回零像素差、4 条顺序观察及生命周期均已完成；最终干净 head 四组全 0，受测树与合并树一致。[PR #119](https://github.com/lgw2023/U-AETHERIA/pull/119) 已合并为 `3286fd314580b5410ac5a14440750e2a074d8c52`，[Issue #118](https://github.com/lgw2023/U-AETHERIA/issues/118) 已 Completed。见[WP04 制作 brief](qiguang-work-book-closing-production-brief.md)与[阶段记录](../quality/qiguang-work-book-closing-c03-r01-2026-11-28.md)。

**WP05 已完成：** [Issue #123](https://github.com/lgw2023/U-AETHERIA/issues/123) 已 Completed，[PR #125](https://github.com/lgw2023/U-AETHERIA/pull/125) 已合并。第二稿在 `WP04→WP05→WP03` 中补金脊向画面左侧转、左指沿书缘下移握脊和右掌随底角承托，头脚、E02 与身份通过静态原画审阅。本机实看 15 板，收齐 34 对真实 PNG/UI JSON、8 次返回零差及 4 条三姿势顺序观察；最终门禁与合并回执归 PR #125。[制作 brief](qiguang-work-book-turn-production-brief.md) · [原本地任务](prompts/qiguang-work-book-turn-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-book-turn-c03-r01-2026-11-28.md)。

**四姿势合书时序 R01 已完成：** [Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126) 已 Completed，[PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127) 已合并。WP01/WP04/WP05/WP03 复用原件，`work-close` 保持 240/240/180/540 ms；660 ms 进入闭书、1200 ms 完成后保持 WP03。16 对静态、8 轮正常时钟实播及 8 份完成 JSON、12 项接缝、22 个控制场景均通过，六次 Stop 返回 WP01 零像素差。最终 DCO head `8b48b842cfe940814451d90b2bf9d7fda8d8390d` 四组全 0、`clean_commit=true`，合并树与受测树一致。旧六组 P00 与时间表保留。[时序 brief](qiguang-work-book-closing-timing-brief.md) · [本地任务](prompts/qiguang-work-book-closing-timing-local-codex-2026-11-28.md) · [阶段 MD](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.json)。

**原生样本 R01 已完成：** [PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129) 已合并，[Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128) 已 Completed。四原件和共享时序进入独立四 route AppKit 样本，复用既有 `WorkshopPlayer` / `PortraitView`。四次静态 snapshot 的 16 PNG / 4 份配对 JSON、两轮完整原件实播及控制清理已通过；最终 DCO head `ab476951b3bca40db868e1462dfdac6ff83d07c6` 四组全 0、`clean_commit=true`，受测树与合并树一致。[原生 brief](qiguang-work-closing-native-production-brief.md) · [本机任务](prompts/qiguang-work-closing-native-local-codex-2026-11-28.md) · [阶段 MD](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) / [JSON](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.json)。

**外观工作室 R03** 在同页提供工作装的四图合书和十四图合书至空手。新样本入口和应用首帧为 W01，完整动作 2820 ms。[制作 brief](appearance-studio-work-close-putdown-brief.md) · [本机任务](prompts/appearance-studio-work-close-putdown-local.md) · [质量记录](../quality/appearance-studio-work-close-putdown-r03.md)

**外观工作室 R02：** [Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131) 在同一 `studio-preview.html` 保留基础装与工作装两个已导入 profile，加入四静态姿势、1200 ms 单次合书和跨衣装演示应用。基础装单图、43 route / 42 PNG 完整样本及 R02 完整轮继续保留；工作装只开放自身四姿势能力。本机实采 16 对静态 PNG/UI JSON、24 个双向往返阶段，完成 4 轮工作合书和 1 轮基础完整轮。回执、控制与清理见阶段记录。[工作室 R02 brief](appearance-studio-work-closing-production-brief.md) · [本机任务](prompts/appearance-studio-work-closing-local-codex-2026-11-28.md) · [阶段 MD](../quality/appearance-studio-work-closing-r02-2026-11-28.md) / [JSON](../quality/appearance-studio-work-closing-r02-2026-11-28.json)。

本轮接续 `main@0bb4758bd27f46c6287a191699519fbe6220fb3b`，保留 A14 [PR #121](https://github.com/lgw2023/U-AETHERIA/pull/121) 和全部既有成果；A15 [Issue #130](https://github.com/lgw2023/U-AETHERIA/issues/130) 与 iOS [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 沿各自范围并行推进。工作室应用仍为演示，生产 Binding 单独交付；提交与取证前继续核对实际 head。

WP03 交付时的整合基线为 `main@048091e3782b6f18d44f6795634546b73ef643ba`，已含 WP02 [PR #112](https://github.com/lgw2023/U-AETHERIA/pull/112) 及 A12 [PR #113](https://github.com/lgw2023/U-AETHERIA/pull/113)。[Issue #114](https://github.com/lgw2023/U-AETHERIA/issues/114) 已完成腰前合书静态姿势 WP03，左手握脊、右掌托底和短袖遮挡通过审阅。15 张离线板、34 对网页证据和 8 次返回逐像素恢复均已核对；最终四组与合并树回执归 [PR #116](https://github.com/lgw2023/U-AETHERIA/pull/116)。[合书 brief](qiguang-work-book-close-production-brief.md) · [本地任务](prompts/qiguang-work-book-close-local-codex-2026-11-27.md) · [阶段记录](../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)

WP02 制作基于 `main@030e643736f226f8c467bf9a5e996bb3e39597ed`。第一稿已验收为垂眸提页的静态阅读姿势，交付 15 板及原件 ZIP，34 对网页证据和 8 次旧端点恢复保留已通过结论。[阅读 brief](qiguang-work-reading-production-brief.md) · [本机验收](../quality/qiguang-work-reading-c03-r01-2026-11-27.md)

WP01 启动基线为 `main@0e459a69de5452f13c2673d3bf44df617a190cb2`，已含 W01 [PR #107](https://github.com/lgw2023/U-AETHERIA/pull/107) 与 A11。[Issue #109](https://github.com/lgw2023/U-AETHERIA/issues/109) 已完成工作装持书 WP01：身份取已验收 W01，书形和托手取 P04。本次上传的 P04 参考副本已实看，WP01 第一稿已通过本机 30 对网页原画审阅，另有 4 对历史原件补拍。见[持书 brief](qiguang-work-book-production-brief.md)、[本地验包／原画审阅任务](prompts/qiguang-work-book-local-codex-2026-11-27.md)及[阶段记录](../quality/qiguang-work-book-c03-r01-2026-11-27.md)。

W01 启动基线为 `main@08326e5dc72da95d2d9323781e8e83a411b17ffe`（PR #103）。[Issue #105](https://github.com/lgw2023/U-AETHERIA/issues/105)推进 ART-W04「书桌工作装」E02 首稿：以已验收 C03 和两张正式参考为输入，交付透明全身候选与基础装同尺度对照。规格见[工作装 brief](qiguang-work-outfit-production-brief.md)，实际制作与审阅状态见[阶段记录](../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)，复验步骤见[简版／完整 Codex 任务](prompts/qiguang-work-outfit-local-codex-2026-11-27.md)。

[Issue #101 / PR #103](https://github.com/lgw2023/U-AETHERIA/pull/103)已完成并合并[外观工作室原型](appearance-studio-production-brief.md)：导入 C03 单图或完整 W06 样本，按实际能力预览，并演示“首帧→绑定确认→当前使用”的反馈。本机原件和合成验收结果保留在[记录](../quality/appearance-studio-prototype-r01-2026-11-27.md)，复现步骤见[Codex 任务](prompts/appearance-studio-local-codex-2026-11-27.md)。

[Issue #97](https://github.com/lgw2023/U-AETHERIA/issues/97)已完成仓库外素材准备器、共用播放器/视图的独立AppKit入口及macOS原件专项；复现步骤见[原生brief](qiguang-native-sample-production-brief.md)，实际证据见[原生记录](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)。其1×实窗、双形态八表情、32段原件播放和退出清理均保留已验收结论。

交付时已整合 `main@3b9572aa34ecb7ca3e46d9ca912d509810e18162`（PR #96），保留[A9真实文字路由与获准记忆](../quality/avatar-a9-live-memory-acceptance.md)的实现及本机结论。

本轮选型证据归集基线为 `main@a08f5db2fb177c8a7a6d310c14166396ab4f5702`，已包含 #93、#91、#88 和 [A8 流式连续显示](../quality/avatar-a8-stream-continuity-acceptance.md)，保留 [A7](../quality/avatar-a7-live-dialogue-acceptance.md)、[PR #72](https://github.com/lgw2023/U-AETHERIA/pull/72) 的 [AVA-A5 记忆模块](../quality/avatar-a5-memory-acceptance.md)实现与证据。DeepSeek 原画视觉审阅、手动动作、绑定会话与连续 **2325.037 秒**常驻已完成；完整常驻标准为 **1800 秒（30 分钟）**。PR #57/#58 的原画与工具成果、[A3](../quality/avatar-a3-quick-chat-acceptance.md)和[A4](../quality/avatar-a4-receipt-acceptance.md)继续分别保留各自实测证据。

栖光母版 [Issue #61](https://github.com/lgw2023/U-AETHERIA/issues/61)与八表情 [Issue #69](https://github.com/lgw2023/U-AETHERIA/issues/69)均已完成。C03 原件保留为 E02，八表情 R01 的 64 组主视图、16 组参考线与同舞台 13 步切换均通过实际网页审阅；最终干净提交的四组本地检查均为 0，依据见[八表情报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)与 [PR #71](https://github.com/lgw2023/U-AETHERIA/pull/71)。

当前基线包含 `65b461a7`，继续保留 [PR #76 / AVA-A6](https://github.com/lgw2023/U-AETHERIA/pull/76) 的认知预览与按回合记忆依据成果。

[Issue #73](https://github.com/lgw2023/U-AETHERIA/issues/73) 已随 [PR #74](https://github.com/lgw2023/U-AETHERIA/pull/74) 完成：侧视 S04、背视 B02 与八张固定视窗半身通过 100 组网页场景、25 步同舞台切换及最终四组本地验收，无待返修项；正面继续复用 C03。[跨形态报告](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md)

[Issue #77](https://github.com/lgw2023/U-AETHERIA/issues/77) 已随 [PR #78](https://github.com/lgw2023/U-AETHERIA/pull/78) 完成：六类关键姿势通过两档静态、五段实播与控制复核，最终四组本地检查通过。P00 保留 C03 原件，原图、72 格离线初审与 147 组本机证据保留在[阶段报告](../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md)。

[Issue #81](https://github.com/lgw2023/U-AETHERIA/issues/81) 已随 [PR #82](https://github.com/lgw2023/U-AETHERIA/pull/82) 完成：九张书本输入、三段时序与控制通过 237 对本机 PNG/UI JSON、14 项纯逻辑、19 组 Chromium 及最终四组检查。保留 B04 第五稿及已接受的轻微下沉，实际结论归[书本过渡报告](../quality/qiguang-book-transitions-c03-r01-2026-11-26.md)。

[Issue #83](https://github.com/lgw2023/U-AETHERIA/issues/83) 已随 [PR #84](https://github.com/lgw2023/U-AETHERIA/pull/84) 完成：六张接触新图、四原件、120 格离线和 297 对网页证据通过，48/48 基准恢复、40 次中断、15 项逻辑/21 组 Chromium 与最终四组门禁通过。T01 横移、T06 回撤及最大 +8 源 px 靴底差异按局部分镜接受，结论归[接触阶段报告](../quality/qiguang-book-contact-c03-r01-2026-11-26.md)。

已完成 [Issue #86 / PR #88](https://github.com/lgw2023/U-AETHERIA/pull/88)：书从固定源 y=1448 下沿画外通道、在腿靴前方进出，十一 U/D 新图与五原件、4×4 表及 192 格离线实看完成；本机 430 对证据、70/70 基准恢复、60 次改选/Stop 与最终四组通过。规格归[下沿 brief](qiguang-book-boundary-production-brief.md)，实际结论归[下沿报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md)，旧差异按原结论保留。

已完成 [Issue #89](https://github.com/lgw2023/U-AETHERIA/issues/89)：复用 26 原件，P03 仅静态对照，25 图组织完整取书、放书和一轮节奏。三段配置为 3480/3180/8360 ms，两档 96 面板静态、两份离线 MP4、本机 25 组 Chromium、两档 6 次正常速度实播与 389 对网页证据均通过，该轮提出的 `J12（B05→P00）` 与 `J03（U06→T01）` 补帧已由 R02 完成。规格归[完整节奏 brief](qiguang-book-cycle-production-brief.md)，实际结果归[阶段报告](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)，复现见[简版/完整本地任务](prompts/qiguang-book-cycle-local-codex-2026-11-26.md)。

已完成 [Issue #92 / PR #93](https://github.com/lgw2023/U-AETHERIA/pull/93)：M01 第四稿空手半收、M02 第一稿闭书入掌桥接各保留 120 ms，R02 三段仍为 3480/3180/8360 ms。两档六次 R02 与六次 R01 对照、123 对原画证据、64/64 同页像素比较和 16 次选定阶段中断通过；最终受测 `603a1c1` 的四组均为 0，合并树与受测树相同。规格与复现入口保留在 [R02 brief](qiguang-book-cycle-r02-production-brief.md)、[R02 记录](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md)和[阶段任务](prompts/qiguang-book-cycle-r02-local-codex-2026-11-26.md)。

[Issue #94](https://github.com/lgw2023/U-AETHERIA/issues/94) 已完成 C03 原件核对与两档选型对照。ART-W06 按[制作基线第 6 节](qiguang-c03-selection-review.md#6-下一交付art-w06-最小资源交接)接收静态回退、表情及首个有限动作，实施归[#97 brief](qiguang-native-sample-production-brief.md)。逐件来源见[审阅索引](qiguang-c03-review-index.json)，既有观察与证据摘要见[本机对照记录](../quality/qiguang-c03-selection-2026-11-27.md)。

下表记录已有工坊资源能力，原画实测范围见 [AVA-A2 报告](../quality/avatar-a2-native-acceptance.md)。

| 外观 | 桌宠待机资源 | 当前动作 | 当前表情 |
|---|---|---|---|
| DeepSeek（默认） | 透明 Q 版正面帧，蓝色大肥鱼 | 四向原地行走、休闲、工作、等待确认 | 八种半身表情 |
| GPT | 透明 Q 版帧 | 同上 | 八种半身表情 |
| Gemini | 透明 Q 版帧 | 同上 | 八种半身表情 |
| Claude | 透明 Q 版帧 | 同上 | 八种半身表情 |
| Kimi | 透明 Q 版帧 | 同上 | 八种半身表情 |
| Grok | 透明 Q 版帧 | 同上 | 八种半身表情 |
| Qwen | 白底全身立绘 | 无工坊动作 | 八种半身表情 |
| GLM | 白底全身立绘 | 无工坊动作 | 八种半身表情 |

菜单可手动控制桌宠表情和动作；显式绑定 Core、角色与会话的 DeepSeek 原生桌宠已可跟随当前会话状态，手动选择后由用户明确恢复自动模式。前台预览仍显示所选静态形象。六款序列帧与 Live2D 是不同的资源实现；Hiyori/YUI 的 Live2D 验证不代表八款形象已有 Live2D 模型。

**DeepSeek 蓝色大肥鱼的桌宠回归基准是项目已有素材：实际为蓝发、女仆装、带鲸尾特征的女性 Q 版鲸鱼娘形象；不得另行重画、替换或自行设计一套。** 原始依据为[八模型精选包 Release 草稿](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-5887282df95f6fd0dc90)：`eight-model-workshop-assets-2026-11-24.zip`（48,224,120 bytes）以及 `deepseek-pet-window.gif`（600,172 bytes）。现有桌宠沿用这两份交付，R 系列高清研究使用[已核验的 E02 样本](feiyu-studio.md)；任何派生、补帧或适配必须引用原素材并保留对照，不得另起炉灶。

依据：[AVA-001](../product/feature-specifications/AVA-001-avatar.md)、[本机操作](../../spikes/avatar/pet/README.md)、[DeepSeek 主线计划](deepseek-primary-asset-plan.md)、[AVA-A2 原画与绑定常驻](../quality/avatar-a2-native-acceptance.md)、[既有真实素材回归](../quality/avatar-workshop-macos-regression-2026-11-24.md)、[PR #55 原生动作增量回归](../quality/avatar-workshop-native-regression-2026-11-25.md)。

## 2. 阅读与制作入口

| 文档 | 交付时解决的问题 |
|---|---|
| [美术基准](art-bible.md) | 画风、轮廓、色彩、材质、背景适配与整体氛围 |
| [角色设计](character-design.md) | 角色识别点、设定板、多形态对应和角色档案 |
| [Q 版桌宠](chibi-design.md) | 比例、画布、脚底锚点、缩放和半身切换 |
| [表情库](expression-library.md) | 八表情的眉眼口设计、强度、用途和静态替代 |
| [动作库](motion-library.md) | 分镜、时序、循环、打断、镜像与恢复 |
| [衣装体系](outfit-system.md) | 衣装主题、层次、识别点和交付粒度 |
| [ART-W07 工作室工作装合书 R02 brief](appearance-studio-work-closing-production-brief.md) | #131：两衣装同页预览、四姿势合书、固定应用首帧与演示回执 |
| [ART-W07 工作室 R02 本机任务](prompts/appearance-studio-work-closing-local-codex-2026-11-28.md) | 16 静态对、24 往返阶段、4 合书轮与基础完整轮，跨衣装控制/清理另计 |
| [ART-W07 工作室 R02 阶段记录](../quality/appearance-studio-work-closing-r02-2026-11-28.md) | 本轮工具、原件网页、生命周期和最终四组的实际执行状态 |
| [ART-W06 工作装合书原生 brief](qiguang-work-closing-native-production-brief.md) | #128：复用四原件、共享节拍、独立四 route 原生样本与回退政策 |
| [ART-W06 工作装合书本机任务](prompts/qiguang-work-closing-native-local-codex-2026-11-28.md) | 准备/校验、16 PNG / 4 JSON、至少两轮原件实播、控制与最终门禁 |
| [ART-W06 工作装合书阶段记录](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) | 分别记录工具、合成、原件渲染、实播、控制清理和最终 macOS 四组 |
| [ART-W04 四姿势合书时序 brief](qiguang-work-book-closing-timing-brief.md) | #126：四原件 1200 ms 单次时序、固定回退和打断/恢复 |
| [ART-W04 合书时序本地任务](prompts/qiguang-work-book-closing-timing-local-codex-2026-11-28.md) | 15 板、16 对静态源、8 轮实播、12 项接缝及最终门禁，分别计数 |
| [ART-W04 合书时序阶段记录](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md) | 工具合成、真实时钟、原画实播/控制和最终四组的实际状态 |
| [ART-W04 转书与下移握脊 WP05 brief](qiguang-work-book-turn-production-brief.md) | WP04→WP05→WP03 的金脊迁移、手指接触与承托要求 |
| [ART-W04 WP05 本地任务](prompts/qiguang-work-book-turn-local-codex-2026-11-28.md) | 新包、15 板、34 对、8 次恢复、4 条顺序观察与最终门禁 |
| [ART-W04 WP05 阶段记录](../quality/qiguang-work-book-turn-c03-r01-2026-11-28.md) | 原件、生成、离线、本机与工程的实际状态 |
| [ART-W04 腰前合书 WP03 brief](qiguang-work-book-close-production-brief.md) | #114：闭书体积、双手接触与遮挡、同尺度对照 |
| [ART-W04 WP03 本地任务](prompts/qiguang-work-book-close-local-codex-2026-11-27.md) | 15 板与包核验、34 对网页及 8 次恢复、最终门禁 |
| [ART-W04 工作装闭书放下与下沿离场](../quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md) | 十一源、1860 ms 网页实播、四条件接缝、控制与清理 |
| [ART-W04 WP03 阶段记录](../quality/qiguang-work-book-close-c03-r01-2026-11-27.md) | 原件、候选、离线和本机各自的实际状态 |
| [ART-W04 WP02 阅读验收](../quality/qiguang-work-reading-c03-r01-2026-11-27.md) | #111 / PR #112 已完成静态原画与网页审阅 |
| [ART-W04 工作装持书 brief](qiguang-work-book-production-brief.md) | #109：WP01 持书等待、P04 输入、短袖／手／书遮挡和后续审阅 |
| [ART-W04 持书本地任务](prompts/qiguang-work-book-local-codex-2026-11-27.md) | 先核验交付及 P04 副本，再执行 WP01 原画网页验收 |
| [ART-W04 工作装首稿 brief](qiguang-work-outfit-production-brief.md) | #105：C03 同角色换装、正式参考取舍、W01 与能力差异 |
| [ART-W04 工作装阶段记录](../quality/qiguang-work-outfit-c03-r01-2026-11-27.md) | 原件、生成候选、同尺度对照与本机审阅的实际状态 |
| [ART-W04 本地 Codex 任务](prompts/qiguang-work-outfit-local-codex-2026-11-27.md) | 两张单图两档四背景、同台往返、回写与最终门禁 |
| [视觉成长候选](visual-growth.md) | 用纪念物、习惯动作和偏好表达长期陪伴 |
| [Live2D 制作交接](live2d-production.md) | 原画分层、遮挡补绘、建模、能力映射和回退 |
| [外观工作室原型](appearance-studio-production-brief.md) | C03真实资源能力、预览与当前使用、两阶段应用反馈演示及本机交接 |
| [美术质量验收](asset-quality-standard.md) | 唯一的 ART-QA 场景、检查方法和证据要求 |
| [DeepSeek 蓝色大肥鱼主线计划](deepseek-primary-asset-plan.md) | 默认 Q 版鲸鱼娘/女仆形象的现有素材盘点、原生能力、证据与 P0 剩余任务 |
| [栖光女性角色设定](official-character.md) | 项目原创女性辅助角色的正式 brief，以用户提供的两张 Release 设计图为视觉基准 |
| [ART-W06 栖光原生样本 brief](qiguang-native-sample-production-brief.md) | #97 已验收：中性首帧、全/半身八表情与32段完整取放书的独立原生入口 |
| [ART-W06 本地 Codex 任务](prompts/qiguang-native-sample-local-codex-2026-11-27.md) | 可粘贴任务、原件准备、Mac专项、实际目视、回写及最终门禁 |
| [ART-W06 执行记录](../quality/qiguang-native-sample-c03-r01-2026-11-27.md) | 分别记录工具检查、合成原生、原件运行与人工审阅 |
| [栖光 C03 选型证据与制作基线](qiguang-c03-selection-review.md) | 当前 OD-041 材料归集：已验收的基础装、表情、跨形态和 R02 样片，以及后续交接范围 |
| [栖光 C03 审阅索引](qiguang-c03-review-index.json) | 逐件版本、完整文件名与摘要来源，区分背视 B02 和书本 B02 |
| [栖光 C03 选型本地 Codex 任务](prompts/qiguang-c03-selection-local-codex-2026-11-27.md) | 核对本机已有材料、新编排审阅、记录回写与最终门禁 |
| [栖光取放书 R02 brief](qiguang-book-cycle-r02-production-brief.md) | 已完成 #92：M01/M02 选稿、六图增量交付与保持总时长 |
| [栖光取放书 R02 记录](../quality/qiguang-book-cycle-c03-r02-2026-11-26.md) | 原件接收、真实生成/选稿、离线与本机专项分项状态 |
| [栖光取放书 R02 本地任务](prompts/qiguang-book-cycle-r02-local-codex-2026-11-26.md) | 已完成 #92 / PR #93 的六图增量接收、实际网页和最终四组复现步骤 |
| [栖光取放书 R02 真实生成追溯](prompts/qiguang-book-cycle-r02-imagegen-2026-11-27.md) | 5次真实调用、完整提示词、三份弃稿与两份选稿 |
| [栖光完整取放书节奏 brief](qiguang-book-cycle-production-brief.md) | 已完成 #89：复用 26 原件，三条整段时序、十二接缝和回待机 |
| [栖光完整节奏 R01 记录](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md) | 输入追溯、离线校样/视频、本机 25 组 Chromium、两档三段实播与 389 对证据结果 |
| [栖光完整节奏本地 Codex 任务](prompts/qiguang-book-cycle-local-codex-2026-11-26.md) | 可复制简版和完整版；两档三段实播、接缝、控制与最终四组 |
| [栖光书本下沿出入 brief](qiguang-book-boundary-production-brief.md) | 已完成 #86：下沿画外通道、十一补图、五原件、遮挡与两条时序 |
| [栖光书本下沿 R01 记录](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md) | 30 次生成、十六图摘要、192 格离线实看；160 对网页静态与四次正常速度实播已验收 |
| [栖光下沿实际制作追溯](prompts/qiguang-book-boundary-imagegen-2026-11-26.md) | 30 次真实调用、11 选稿、19 弃稿与完整提示词/来源链 |
| [栖光书本下沿本地 Codex 任务](prompts/qiguang-book-boundary-local-codex-2026-11-26.md) | 可复制简版和完整版；原图、边界/靴 ROI、实播/控制、最终四组与回写 |
| [栖光接触中间图 brief](qiguang-book-contact-production-brief.md) | 已完成 #83：六张接近/接触/离手图、四原件与两条局部分镜 |
| [栖光接触中间图 R01 记录](../quality/qiguang-book-contact-c03-r01-2026-11-26.md) | 13 次生成与六选稿、十图摘要、120 格离线实看、本机审阅及工程结果 |
| [栖光接触阶段本地 Codex 任务](prompts/qiguang-book-contact-local-codex-2026-11-26.md) | 十图 100 对静态、两段实播/控制与最终四组门禁复核步骤 |
| [栖光书本过渡 brief](qiguang-book-transitions-production-brief.md) | 已完成 #81：取书、合书放下、视线落页补图与三段离散时序 |
| [栖光书本过渡 R01 记录](../quality/qiguang-book-transitions-c03-r01-2026-11-26.md) | 选稿、原图摘要、网页目视、三段实测与控制清理 |
| [栖光书本过渡本地 Codex 任务](prompts/qiguang-book-transitions-local-codex-2026-11-26.md) | 九图 90 组静态捕获、真实时序与换组复核、最终四组检查及回写 |
| [栖光关键姿势与时序 brief](qiguang-keyposes-timing-production-brief.md) | 已完成 #77：六类身体关键姿势、同书连续性、离散时序与实际缺帧 |
| [栖光关键姿势 R01 记录](../quality/qiguang-keyposes-timing-c03-r01-2026-11-26.md) | 原件与候选摘要、离线目视、本机静态截图、实播时长及控制事件 |
| [栖光关键姿势本地 Codex 任务](prompts/qiguang-keyposes-timing-local-codex-2026-11-26.md) | 六图静态捕获、真实时序/lifecycle 复核、最终四组本地检查及结果回写 |
| [栖光关键姿势实际生成提示词](prompts/qiguang-keyposes-generation-2026-11-26.md) | 五张新图的直接输入、原始提示词和修改链 |
| [栖光正侧背与匹配半身 brief](qiguang-turnaround-halfbody-production-brief.md) | 正面复用、侧背新画、同视窗半身派生及跨形态审阅要求 |
| [栖光正侧背与匹配半身 R01 记录](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md) | 本阶段实际候选、来源、视窗、审阅结果与待完成项 |
| [栖光正侧背与匹配半身本地任务](prompts/qiguang-turnaround-halfbody-local-codex-2026-11-26.md) | 接收新候选，从本地已验收 R01 包派生半身、实际预览及结果回写；与 [#73](https://github.com/lgw2023/U-AETHERIA/issues/73)同步 |
| [栖光母版首轮制作 brief](qiguang-master-production-brief.md) | 两图逐项对照、色板取样、首轮母版要求与小尺寸审阅方法 |
| [栖光母版制作与审阅](../quality/qiguang-master-candidate-2026-11-25.md) | C01–C03 修改链、实际文件/alpha、十组离线校样、十组网页证据与八表情交接 |
| [栖光八表情制作 brief](qiguang-expression-production-brief.md) | 保留 C03 / E02，同底稿制作另外七种表情、同尺度对照及审阅要求 |
| [栖光八表情制作与审阅](../quality/qiguang-expressions-c03-r01-2026-11-25.md) | 首轮实际素材、逐件摘要、视觉结论与待修订项；配套[机器记录](../quality/qiguang-expressions-c03-r01-2026-11-25.json) |
| [栖光八表情本地 Codex 任务](prompts/qiguang-expressions-local-codex-2026-11-25.md) | 已完成的 #69 / PR #71 阶段任务与复现入口 |
| [栖光八表情生成提示词](prompts/qiguang-expressions-generation-2026-11-25.md) | 同一母版的表情编辑范围、保持项与逐件生成要求 |
| [栖光母版阶段本地任务](prompts/qiguang-master-c01-local-codex-2026-11-25.md) | 已完成的 C03 接收与网页审阅交接；[原件获取任务](prompts/qiguang-master-local-codex-2026-11-25.md)保留为历史阶段 |
| [栖光 v0.2 样张记录](qiguang-review-v0.2.md) | 中性概念稿的历史记录；不作为正式女性形象的制作输入或完成证据 |
| [独立演进方式](independent-evolution.md) | 同仓内的制作节奏、工具与资源版本，以及正式接入时的协作点 |
| [推进与交付计划](delivery-plan.md) | 工作顺序、每步产物、依赖、责任领域和完成条件 |

## 3. 独立预览工具

[外观独立预览器](../../spikes/avatar/art-preview/README.md) 是可直接打开的静态 Web 工具。当前默认舞台为空，导入本地原图后才显示角色。工具提供单图与 4 × 2 表情板导入、固定 3:4 舞台、深浅背景、锚点与安全区、播放/停止/减少动态，以及检查设置导出。186 × 248 CSS px 用于构图对照，放大模式用于看细节；原生窗口与实际屏幕 scale 另行验证。

几何默认角色已移除。单图不具备未绘制的表情，整图 CSS 运动不代表序列帧动画或模型；4 × 2 导入也不能直接解析 DeepSeek 的 8 × 1 原始表情板，原生裁切映射见主线计划。工具的 6 项逻辑与 8 项 Chromium 历史回归见[执行记录](../quality/avatar-art-preview-review-2026-11-24.md)，PR #55 的预览器 CI 结果见[原生增量回归报告](../quality/avatar-workshop-native-regression-2026-11-25.md)。角色美术判断按实际原图另行记录。

制作文档、工具代码与概念素材在同仓内按各自版本持续交付。它们可先于 Core 和主应用演进；原画分层、建模、资源打包及正式显示需要对应后端配合，具体分工见[独立演进方式](independent-evolution.md)。

新增 [workshop_visual_gallery.py](../../spikes/avatar/pet/workshop_visual_gallery.py) 为原生离屏审阅提供 41 个场景、164 张 PNG 与可填写的 HTML 记录，使用当前播放器的裁切、背向帧放置和镜像实现。它与主线 [workshop_visual.py](../../spikes/avatar/pet/workshop_visual.py) 的实窗取图、逐次赋图证据入口并存。每次新生成的图库默认未审阅，不自动沿用 A2 的通过结论。

## 4. 本轮设计取向

1. 蓝色大肥鱼是默认主角与 P0 主线；栖光是 U-AETHERIA 原创女性辅助角色（P1）；DeepSeek Q 版已进入 R 系列，其余七款保留已有设计并独立排期。角色体系定位见 [OD-041](../implementation/open-decisions.md#od-041) 与 [ADR-0005](../decisions/0005-avatar.md)。
2. 桌宠优先提供完整、透明、比例稳定的 Q 版形象；聊天和角色查看可以使用匹配的半身或全身立绘。多展示 Profile 的首发范围仍由 OD-010 决定。
3. 同一角色的识别点跨衣装、Q 版和立绘保持对应。不同社区角色可以保留自己的画风，兼容要求集中在画布、能力、交互和交付质量。
4. 表情和动作设计先做静态可读、动作可停止、回退完整，再按选定资源实现增加动态层次。
5. 未经单独审阅的比例、色板、时长与尺寸建议仍为制作候选；C03 及各已验收版本按其报告保留实际比例、配色和时序。现有代码行为另列为现状，美术工作标记不新增 API、IPC 枚举或 manifest 字段。

## 5. 与现有规格的分工

| 内容 | 定义入口 |
|---|---|
| 功能范围、首发优先级 | [Feature Catalog](../product/feature-catalog.md)、[AVA-001](../product/feature-specifications/AVA-001-avatar.md) |
| 美术造型、制作样张与质量要求 | 本目录；视觉决定归 [OD-041](../implementation/open-decisions.md#od-041) |
| 何时触发、停止、恢复，状态怎样映射 | [Presentation Coordinator](../specifications/avatar-presentation-coordinator.md)、[表现映射](../specifications/avatar-state-to-expression-mapping.md) |
| 试穿、应用、版本与首帧提交 | [Outfit Binding](../specifications/outfit-and-presentation-binding.md) |
| 页面、控件、预览与应用状态 | [Appearance Studio](../ui-ux/screens/avatar-appearance-studio.md)、[Design Handoff](../ui-ux/design-handoff.md) |
| 包字段、导入、校验和安装 | [Asset Pipeline](../specifications/asset-pipeline.md) |
| 资源权利与渠道 | [社区资产政策](../product/avatar-asset-community-policy.md)、[逐件审计](../quality/avatar-workshop-asset-rights-audit-2026-11-24.md) |

样张与成品附对应的来源和版本记录。美术审查、技术加载和发行资源审查分别记录实际结果，生产资源继续由现有流水线管理；本地预览和制作标注不新增公共契约。

## 6. 当前交付状态与下一步

| 工作 | 已有证据 | 剩余工作 |
|---|---|---|
| DeepSeek 原画视觉（P0） | A2 已核对原画、1× 实窗、2× 离屏位图与深浅背景；已修正背向并腿帧下移 20 源像素、镜像颜色和表情裁切 | 后续修订继续使用相同原素材对照；物理 2× 屏幕与 iPhone 另列专项 |
| 原生动作与切换（P0） | A2 手动三轮吃饭、四向行走、工作/等待、八表情和绑定会话切换通过；整合 CI 的 9 组原生与 8 组 PortraitView 检查通过 | 后续代码与资源修订按此基线持续回归 |
| 绑定会话常驻（P0） | 连续 2325.037 秒、76 组样本；满足 1800 秒完整标准；原生窗口和测试进程已收尾 | 保留完整实测结论，后续回归按 30 分钟标准执行 |
| 独立预览与合成工具 | 整合 CI 已通过；图库 41 场景/164 张 PNG；独立手动循环请求 120 秒、实测 123.083205 秒 | 工具可用于后续制作；新图库仍需逐项审阅，短时合成结果单独归档 |
| 栖光母版与全身八表情（P1） | #61 / #69 已完成；C03 / E02 原件保留；R01 离线、实际网页 64+16 组与 13 步切换通过；最终四组本地检查通过 | 保留 [PR #71](https://github.com/lgw2023/U-AETHERIA/pull/71) 的原图及验收基线，后续资源派生继续逐件记录 |
| 栖光正侧背与匹配半身（P1） | #73 / PR #74 已完成；S04、B02、八张半身的逐像素派生、网页目视、同舞台切换与最终本地检查通过 | 保留[已验收跨形态基线](../quality/qiguang-turnaround-halfbody-c03-r01-2026-11-26.md) |
| 栖光关键姿势与时序（P1） | #77 / PR #78 已完成；六图、五段实播、控制及最终四组本地检查通过 | 保留原六图及五段分镜的验收基线 |
| 栖光书本过渡（P1） | #81 / PR #82 已完成；九图、三段时序、237 对本机证据、14 项纯逻辑/19 组浏览器及最终四组通过 | 保留[已验收书本基线](../quality/qiguang-book-transitions-c03-r01-2026-11-26.md)与 B04 第五稿 |
| 栖光接触中间图（P1） | #83 / PR #84 已完成；十图、297 对网页证据、48/48 恢复、40 次中断及最终四组通过 | 保留[接触报告](../quality/qiguang-book-contact-c03-r01-2026-11-26.md)与全部端点原件及接受差异 |
| 栖光书本下沿出入（P1） | #86：十一 U/D 图＋五原件、4×4 表与192格离线技术/实看完成 | 工作树 16 逻辑＋3 源码 VM 通过；本机 23 组浏览器、160 对静态与八/七段实播通过，见[下沿报告](../quality/qiguang-book-boundary-c03-r01-2026-11-26.md) |
| 栖光完整取放书节奏 R01（P1） | #89 复用 26 原件；18 逻辑/25 Chromium、两档 6 次正常速度实播与 389 对证据通过 | 保留[完整节奏报告](../quality/qiguang-book-cycle-c03-r01-2026-11-26.md)；其 J12/J03 建议已由 R02 完成 |
| 栖光两处补帧及完整节奏 R02（P1） | #92 / PR #93 已完成；两图各 120 ms，20 逻辑/27 Chromium、两档实播及最终四组通过 | 作为 [OD-041 制作基线](qiguang-c03-selection-review.md)的已验收网页样片；栖光原生资源接入另列 |
| 栖光 C03 制作基线（P1） | #94 / PR #95 已完成；51语义对象/50唯一摘要、9张静态与6张录像取样对照板已有实际核对 | 按该基线准备原生样本输入，旧原画结论保留 |
| ART-W06 原生样本（P1） | #97 / PR #99已完成：43路/42文件的准备器、原件与独立 AppKit 窗口已核验 | [实测记录](../quality/qiguang-native-sample-c03-r01-2026-11-27.md)；本机静态绑定见[运行时记录](../quality/qiguang-pet-work-expressions-r01.md) |
| ART-W07 外观工作室原型 | #101 / PR #103 的 C03 原型已完成；R02 加入四姿势合书，R03 加入十四姿势完整动作与 W01 演示首帧 | R01 [记录](../quality/appearance-studio-prototype-r01-2026-11-27.md)保留；R02 [原件网页和专项记录](../quality/appearance-studio-work-closing-r02-2026-11-28.md)，[最终门禁回执](https://github.com/lgw2023/U-AETHERIA/pull/133) |
| ART-W04 工作装静态与合书 | W01、WP01、WP02、WP03、WP04、WP05 已验收；#126 / PR #127 四姿势网页合书与最终四组完成 | 保留[时序验收](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)；下放和空手表情已接入 2820 ms 工作装及三表情样本。视角和分层继续分项制作 |
| ART-W06 工作装合书原生样本 | #128 已 Completed，PR #129 已合并；四原件与 1200 ms 共享时序的独立样本已验收 | 原生 16 PNG / 4 JSON、两轮原件实播、控制清理与最终四组已通过，见[阶段记录](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md) |
| 八模型拟人化扩展 | 既有八款资源保留 | R 先做 DeepSeek Q 版分层与连续动作，其余七款暂缓扩展 |

主线 [workshop_residency.py](../../spikes/avatar/pet/workshop_residency.py)继续负责 Host/Core/DSH 与绑定会话的完整常驻；新增 [workshop_playback_residency.py](../../spikes/avatar/pet/workshop_playback_residency.py)负责独立手动场景循环，默认同为 1800 秒。图库的 1×/2× 表示离屏原生渲染密度；A2 已实测物理 1× 窗口，物理 2× 屏幕、WindowServer 呈现时钟与 iPhone 仍需各自专项。

最终整合的 [Avatar CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 三个 job 与 [Docs CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203) 均通过，最新 468 × 552 表情裁切与 `frame_drop` 检查已覆盖。123.083205 秒是合成短时回归，完整常驻仍以 A2 的 2325.037 秒为证；整合前 `ee8dcb1` 证据在本轮报告中保留。

当前按[C03 选型证据与制作基线](qiguang-c03-selection-review.md)核对各阶段材料的版本、来源与可复现入口；R01/R02 已通过本机验收，完整画布、人物完整与前景书/靴诊断沿用既有结论。原生命令与参数归[本机操作](../../spikes/avatar/pet/README.md)，A2 实测归[原生验收报告](../quality/avatar-a2-native-acceptance.md)，独立原生工具及整合结果归[外观复核报告](../quality/avatar-appearance-review-2026-11-25.md)，P0 明细归[DeepSeek 主线计划](deepseek-primary-asset-plan.md)，整体工作包归[交付计划](delivery-plan.md)。

栖光制作以[女性角色设计参考 Release](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-eb05dfe7a0daed5a6e71)中的 `qiguang-female-companion-design-specification-01.png`（2,624,129 bytes）和 `qiguang-character-design-and-project-update-02.png`（2,810,855 bytes）为依据。首轮八张全身图均为 1086 × 1448 RGBA，E02 与 C03 字节一致，另外七种表情已制作；E07 首稿眉势偏怒，选用重做的第二稿。无标签 4 × 2 表为 4344 × 2896，各格解码 RGBA 与单件一致。十张同尺度八格离线页覆盖两档、五背景共 80 次呈现，离线与实际网页目视均通过。历史 v0.2 中性稿和旧提示词不作为返修底稿。ART-QA 场景仍在[美术质量验收](asset-quality-standard.md)定义，实际结果保留在各执行报告。

2026-11-25 本机已下载并核验两张原件，完成短发与长发等造型差异的目视对照，详见[栖光输入核对](../quality/qiguang-reference-intake-2026-11-25.md)。#61、#69、#73、#77、#81、#83、#86、#89、#92、#94 的素材、审阅记录及对应本地任务均作为已完成阶段保留。C03 选型核对结果见[本机对照记录](../quality/qiguang-c03-selection-2026-11-27.md)。DeepSeek图库保持原输入；栖光网页使用原独立预览器，原生使用[#97专用样本](qiguang-native-sample-production-brief.md)，各自按实际结果登记。

[capture-review.cjs](../../spikes/avatar/art-preview/capture-review.cjs) 支持单图 8+2 组及 4 × 2 表情板 64+16 组实际网页取证，并绑定输入及输出摘要。C03、R01 八表情、S04/B02、八张半身、六张关键姿势、九张书本及十张接触输入均保留已完成实看。已验收下沿组十六原图与192格离线已实看，160 对网页静态与两档八/七段正常速度实播已完成；完整节奏阶段聚焦首次整段接缝与时长，不重计旧静态证据。

以上 CI 链接保留历史整合证据。当前及后续 PR 按[本地检查与工程交付](../delivery/ci-cd.md)执行，GitHub Actions 保持关闭；工具通过、原图目视与平台专项分别记录。

[栖光本机静态外观绑定 R01](../quality/qiguang-local-binding-r01.md)记录桌宠 E02、W01 原件的入库、显示与 Core 恢复。

[栖光本机工作装完整动作 R01](../quality/qiguang-pet-work-motion-r01.md)记录已绑定 W01 上的十四相位单次播放、停止及恢复。

[栖光原生外观管理窗口 R01](../quality/qiguang-appearance-manager-r01.md)汇集本机衣装、表情、动作和会话表现。管理窗的[独立预览](../quality/qiguang-appearance-preview-r01.md)使用自己的舞台。实际桌宠绘制并经 Core 确认后更新成功绑定。

工作装空手表情已验收 W01 平静、E01 自然微笑、E07 认真。三张原件已接入完整工作装样本、实窗手选、独立管理窗预览及会话跟随。[工作装运行时验收](../quality/qiguang-pet-work-expressions-r01.md) · [本机原画记录](../quality/qiguang-work-expressions-c03-r01-2026-11-30.md)
