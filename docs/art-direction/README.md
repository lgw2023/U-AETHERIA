# 宠物外观与角色美术

**日期：2026-11-25 · 状态：主线进度与制作基线；未决制作建议仍为 Proposed · Feature：AVA-001 · Module：MOD-13。**

本目录把外观需求转成美术、动画、建模和界面设计可共同使用的交付要求。目标是让角色在桌面小尺寸下容易辨认，在待机、表情、动作和衣装之间保持连续，并形成适合长期陪伴的表现节奏。

## 1. 当前起点

本轮核对基线为 `main@d064f8975850cd2de63c48216ed42e372acc037b`，已保留 PR #57/#58 的原画与工具成果，并整合 A3 快捷聊天、A4 回执结算及 PR #67 的 C03 网页审阅。DeepSeek 原画视觉审阅、手动动作、绑定会话与连续 **2325.037 秒**常驻已完成；完整常驻标准为 **1800 秒（30 分钟）**。[A3](../quality/avatar-a3-quick-chat-acceptance.md)和[A4](../quality/avatar-a4-receipt-acceptance.md)继续分别保留各自实测证据。栖光母版阶段 [Issue #61](https://github.com/lgw2023/U-AETHERIA/issues/61)已完成：两张 PNG 已实际查看，C03 通过两档五背景离线目视及两档四背景与参考线的本地网页审阅。[Issue #69](https://github.com/lgw2023/U-AETHERIA/issues/69)的首轮八表情及同尺度对照板已制作、离线目视已完成，保留 C03 原件为 E02；实际网页 64 组主视图与 16 组辅助视图、最终干净提交的本地四组验收待执行。实际结果见[新阶段报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)。下表记录已有资源能力，原画实测范围见 [AVA-A2 报告](../quality/avatar-a2-native-acceptance.md)。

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

**DeepSeek 蓝色大肥鱼的唯一视觉基准是项目已有素材：实际为蓝发、女仆装、带鲸尾特征的女性 Q 版鲸鱼娘形象；不得另行重画、替换或自行设计一套。** 原始依据为[八模型精选包 Release 草稿](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-5887282df95f6fd0dc90)：`eight-model-workshop-assets-2026-11-24.zip`（48,224,120 bytes）以及 `deepseek-pet-window.gif`（600,172 bytes）。后续 DeepSeek 的外观、动作和桌宠窗口表现先以这两份既有交付为准；任何派生、补帧或适配必须引用原素材并保留对照，不得另起炉灶。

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
| [视觉成长候选](visual-growth.md) | 用纪念物、习惯动作和偏好表达长期陪伴 |
| [Live2D 制作交接](live2d-production.md) | 原画分层、遮挡补绘、建模、能力映射和回退 |
| [美术质量验收](asset-quality-standard.md) | 唯一的 ART-QA 场景、检查方法和证据要求 |
| [DeepSeek 蓝色大肥鱼主线计划](deepseek-primary-asset-plan.md) | 默认 Q 版鲸鱼娘/女仆形象的现有素材盘点、原生能力、证据与 P0 剩余任务 |
| [栖光女性角色设定](official-character.md) | 项目原创女性辅助角色的正式 brief，以用户提供的两张 Release 设计图为视觉基准 |
| [栖光母版首轮制作 brief](qiguang-master-production-brief.md) | 两图逐项对照、色板取样、交给 ChatGPT 的母版要求与小尺寸审阅方法 |
| [栖光母版制作与审阅](../quality/qiguang-master-candidate-2026-11-25.md) | C01–C03 修改链、实际文件/alpha、十组离线校样、十组网页证据与八表情交接 |
| [栖光八表情制作 brief](qiguang-expression-production-brief.md) | 保留 C03 / E02，同底稿制作另外七种表情、同尺度对照及审阅要求 |
| [栖光八表情制作与审阅](../quality/qiguang-expressions-c03-r01-2026-11-25.md) | 首轮实际素材、逐件摘要、视觉结论与待修订项；配套[机器记录](../quality/qiguang-expressions-c03-r01-2026-11-25.json) |
| [栖光八表情本地 Codex 任务](prompts/qiguang-expressions-local-codex-2026-11-25.md) | 本阶段工具、实际网页取证、目视复核和状态回写；与 [Issue #69](https://github.com/lgw2023/U-AETHERIA/issues/69)同步 |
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

1. 蓝色大肥鱼是默认主角与 P0 主线；栖光是 U-AETHERIA 原创女性辅助角色（P1）；八模型拟人角色保留已有设计，新增制作暂缓并后续独立排期。角色体系定位见 [OD-041](../implementation/open-decisions.md#od-041) 与 [ADR-0005](../decisions/0005-avatar.md)。
2. 桌宠优先提供完整、透明、比例稳定的 Q 版形象；聊天和角色查看可以使用匹配的半身或全身立绘。多展示 Profile 的首发范围仍由 OD-010 决定。
3. 同一角色的识别点跨衣装、Q 版和立绘保持对应。不同社区角色可以保留自己的画风，兼容要求集中在画布、能力、交互和交付质量。
4. 表情和动作设计先做静态可读、动作可停止、回退完整，再按选定资源实现增加动态层次。
5. 本目录中的比例、色板、时长与尺寸建议是制作候选；现有代码行为另列为现状。美术工作标记不新增 API、IPC 枚举或 manifest 字段。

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
| 栖光女性辅助角色（P1） | C03 离线与本地网页审阅通过；原件保留为 E02；首轮八表情和对照板已制作，十页离线目视完成 | [#69](https://github.com/lgw2023/U-AETHERIA/issues/69)待实际网页 64+16 组复核与最终干净提交本地四组验收，见[新报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)；正侧背、匹配半身与建模后续推进 |
| 八模型拟人化扩展 | 既有八款资源保留 | 新角色设计与动作补齐暂缓，后续独立排期 |

主线 [workshop_residency.py](../../spikes/avatar/pet/workshop_residency.py)继续负责 Host/Core/DSH 与绑定会话的完整常驻；新增 [workshop_playback_residency.py](../../spikes/avatar/pet/workshop_playback_residency.py)负责独立手动场景循环，默认同为 1800 秒。图库的 1×/2× 表示离屏原生渲染密度；A2 已实测物理 1× 窗口，物理 2× 屏幕、WindowServer 呈现时钟与 iPhone 仍需各自专项。

最终整合的 [Avatar CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 三个 job 与 [Docs CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203) 均通过，最新 468 × 552 表情裁切与 `frame_drop` 检查已覆盖。123.083205 秒是合成短时回归，完整常驻仍以 A2 的 2325.037 秒为证；整合前 `ee8dcb1` 证据在本轮报告中保留。

下一步复核同一首轮八表情的实际网页呈现，并在最终干净提交完成本地四组验收。命令与参数归[本机操作](../../spikes/avatar/pet/README.md)，A2 实测归[原生验收报告](../quality/avatar-a2-native-acceptance.md)，独立工具及整合结果归[本轮外观复核报告](../quality/avatar-appearance-review-2026-11-25.md)，P0 明细归[DeepSeek 主线计划](deepseek-primary-asset-plan.md)，整体工作包归[交付计划](delivery-plan.md)。

栖光制作以[女性角色设计参考 Release](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-eb05dfe7a0daed5a6e71)中的 `qiguang-female-companion-design-specification-01.png`（2,624,129 bytes）和 `qiguang-character-design-and-project-update-02.png`（2,810,855 bytes）为依据。首轮八张全身图均为 1086 × 1448 RGBA，E02 与 C03 字节一致，另外七种表情已制作；E07 首稿眉势偏怒，选用重做的第二稿。无标签 4 × 2 表为 4344 × 2896，各格解码 RGBA 与单件一致。十张同尺度八格离线页覆盖两档、五背景共 80 次呈现，目视后无本轮返工项，可进入实际网页复核。历史 v0.2 中性稿和旧提示词不作为返修底稿。ART-QA 场景仍在[美术质量验收](asset-quality-standard.md)定义，实际结果保留在各执行报告。

2026-11-25 本机已下载并核验两张原件，完成短发与长发等造型差异的目视对照，详见[栖光输入核对](../quality/qiguang-reference-intake-2026-11-25.md)。#61 的 C03 与[审阅记录](../quality/qiguang-master-candidate-2026-11-25.md)作为已完成的制作基线保留；八表情阶段的 [#69](https://github.com/lgw2023/U-AETHERIA/issues/69)与[本地 Codex 提示词](prompts/qiguang-expressions-local-codex-2026-11-25.md)已建立。现有 DeepSeek 原生图库尚不接受栖光任意 PNG，八表情静态审阅使用独立预览器。

新增 [capture-review.cjs](../../spikes/avatar/art-preview/capture-review.cjs) 可将单图预览的两档 CSS 尺寸、四背景和实际导出 JSON 批量取证，并绑定输入及输出摘要。工具默认不替代目视结论；本轮 C03 的八组无参考线、两组有参考线网页截图均已完成目视，离线校样另行记证。

以上 CI 链接保留历史整合证据。当前及后续 PR 按[本地检查与工程交付](../delivery/ci-cd.md)执行，GitHub Actions 保持关闭；工具通过、原图目视与平台专项分别记录。
