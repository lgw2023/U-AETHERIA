# 宠物外观与角色美术

**日期：2026-11-24 · 状态：Proposed 制作与评审基线 · Feature：AVA-001 · Module：MOD-13。**

本目录把外观需求转成美术、动画、建模和界面设计可共同使用的交付要求。目标是让角色在桌面小尺寸下容易辨认，在待机、表情、动作和衣装之间保持连续，并形成适合长期陪伴的表现节奏。

## 1. 当前起点

基线为 `main@1dd01dfbc7b5b2185fd7b31609d450b4edf419b4`。下面记录仓库规格、代码与既有报告中的能力，本轮没有重新观看私有原图或执行 macOS 实窗验收。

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

当前菜单表情只作用于桌宠窗口；前台预览显示所选静态形象。六款序列帧与 Live2D 是不同的资源实现。Hiyori/YUI 的 Live2D 验证不能当作八款形象已有 Live2D 模型的证据。

依据：[AVA-001](../product/feature-specifications/AVA-001-avatar.md)、[本机操作](../../spikes/avatar/pet/README.md)、[WorkshopPlayer](../../spikes/avatar/pet/WorkshopPlayer.mm)、[既有回归](../quality/avatar-workshop-macos-regression-2026-11-24.md)。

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
| [原创角色候选](official-character.md) | 一套可用于首轮概念稿的具体角色 brief |
| [推进与交付计划](delivery-plan.md) | 工作顺序、每步产物、依赖、责任领域和完成条件 |

## 3. 独立预览工具

[栖光外观独立预览器](../../spikes/avatar/art-preview/README.md) 是本轮新增的无依赖 Web 原型，可单独打开，切换八种表情、六种示意动作、三种衣装色彩、缩放、安全区与减少动态。它用于提前验证交互入口与画面布局，不依赖 Core、Renderer、素材包或私人资源。

预览器中的 SVG 是原创几何占位稿，CSS 动作不是生产动画。不能把它当成最终原画、Live2D 模型或已通过 ART-QA 的素材。正式接入仍须替换成经评审的原画/序列帧，并完成资源权利、能力和平台验收。

## 4. 本轮设计取向

1. 当前默认形象和八款外观沿用 [ADR-0005](../decisions/0005-avatar.md)。新增原创角色先进入概念评审。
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

美术审查通过、技术加载通过和发行资源审查是不同结论。当前本机精选包的公开发行白名单为空；本轮提交制作文档，不复制素材附件。未来样张与成品按对应资源的来源记录交付。

## 6. 当前交付状态

本轮已起草制作基线、原创角色文字候选和独立交互预览器。概念图、角色三视图、表情样张、动画样片、PSD/模型与 Figma 视觉稿分别按 [交付计划](delivery-plan.md) 产出；ART-QA 场景当前均为 Planned。目录合入不代表角色、制作参数或新运行能力已经批准和验收。
