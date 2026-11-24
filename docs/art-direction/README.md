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

**DeepSeek 蓝色大肥鱼的唯一视觉基准是项目已有素材：实际为蓝发、女仆装、带鲸尾特征的女性 Q 版鲸鱼娘形象；不得另行重画、替换或自行设计一套。** 原始依据为[八模型精选包 Release 草稿](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-5887282df95f6fd0dc90)：`eight-model-workshop-assets-2026-11-24.zip`（48,224,120 bytes）以及 `deepseek-pet-window.gif`（600,172 bytes）。后续 DeepSeek 的外观、动作和桌宠窗口表现先以这两份既有交付为准；任何派生、补帧或适配必须引用原素材并保留对照，不得另起炉灶。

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
| [DeepSeek 蓝色大肥鱼主线计划](deepseek-primary-asset-plan.md) | 默认 Q 版鲸鱼娘/女仆形象的现有素材盘点、关键帧与 P0 完善计划 |\n| [栖光女性角色设定](official-character.md) | 项目原创女性辅助角色的正式 brief，以用户提供的两张 Release 设计图为视觉基准 |
| [栖光 v0.2 样张记录](qiguang-review-v0.2.md) | 本轮概念图稿、生成输入与实际观察；图像通过本地导入查看 |
| [独立演进方式](independent-evolution.md) | 同仓内的制作节奏、工具与资源版本，以及正式接入时的协作点 |
| [推进与交付计划](delivery-plan.md) | 工作顺序、每步产物、依赖、责任领域和完成条件 |

## 3. 独立预览工具

[外观独立预览器](../../spikes/avatar/art-preview/README.md) 是可直接打开的静态 Web 工具。本轮 v0.2 提供本地单图与 4 × 2 表情板导入、固定 3:4 舞台、深浅背景、锚点与安全区、播放/停止/减少动态，以及检查设置导出。186 × 248 CSS px 用于构图对照，放大模式用于看细节；原生窗口与实际屏幕 scale 另行验证。

几何测试稿提供八表情、六种动作姿态和三套示意配色，供交互回归使用；栖光概念图作为另一类素材单独查看。单图不具备未绘制的表情，整图 CSS 运动也不代表已有动画或模型。工具的 6 项逻辑与 8 项 Chromium 回归已通过，见[执行记录](../quality/avatar-art-preview-review-2026-11-24.md)；素材 ART-QA 结果分别记录。

制作文档、工具代码与概念素材在同仓内按各自版本持续交付。它们可先于 Core 和主应用演进；原画分层、建模、资源打包及正式显示需要对应后端配合，具体分工见[独立演进方式](independent-evolution.md)。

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

## 6. 当前交付状态\n\nDeepSeek P0 主线已建立独立资产盘点与验收计划，详见[DeepSeek 蓝色大肥鱼主线计划](deepseek-primary-asset-plan.md)。用户提供的 GIF 关键帧截图已确认与现有审计中的待机→钢盆吃饭→半身表情→回待机时间线一致。后续以精选包原图和 GIF 为基准，不再生成替代形象。\n

制作基线与栖光女性角色 brief 已更新。栖光的视觉依据以用户上传的[女性角色设计参考 Release](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-eb05dfe7a0daed5a6e71)中的两张原始 PNG 为准：`qiguang-female-companion-design-specification-01.png`（2,624,129 bytes）与 `qiguang-character-design-and-project-update-02.png`（2,810,855 bytes）。此前 v0.2 中性稿仅作历史记录；后续设计必须先核对并遵循这两张图，不得再从旧中性提示词或自行发明的视觉方向重建栖光。蓝色大肥鱼保持 P0 主线；栖光为 P1 辅助角色；八模型拟人角色暂缓新增制作。ART-QA 场景仍按实际资源逐项验收，角色定位见 OD-041。
