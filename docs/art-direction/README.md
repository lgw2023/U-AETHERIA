# 宠物外观与角色美术

**日期：2026-11-25 · 状态：主线进度与制作基线；未决制作建议仍为 Proposed · Feature：AVA-001 · Module：MOD-13。**

本目录把外观需求转成美术、动画、建模和界面设计可共同使用的交付要求。目标是让角色在桌面小尺寸下容易辨认，在待机、表情、动作和衣装之间保持连续，并形成适合长期陪伴的表现节奏。

## 1. 当前起点

审查基线为 `main@eb85fd32d534809b968b8e726535416e9e1d1285`（已合并 PR #54、#55）。当前重点是完成 DeepSeek 原画的窗口视觉审阅与长时驻留；动作、会话联动和原生回归已有实现及执行证据。下表是已有资源能力，具体执行环境和结果以对应报告为准。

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

依据：[AVA-001](../product/feature-specifications/AVA-001-avatar.md)、[本机操作](../../spikes/avatar/pet/README.md)、[DeepSeek 主线计划](deepseek-primary-asset-plan.md)、[既有真实素材回归](../quality/avatar-workshop-macos-regression-2026-11-24.md)、[原生动作增量回归](../quality/avatar-workshop-native-regression-2026-11-25.md)。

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
| [栖光 v0.2 样张记录](qiguang-review-v0.2.md) | 中性概念稿的历史记录；不作为正式女性形象的制作输入或完成证据 |
| [独立演进方式](independent-evolution.md) | 同仓内的制作节奏、工具与资源版本，以及正式接入时的协作点 |
| [推进与交付计划](delivery-plan.md) | 工作顺序、每步产物、依赖、责任领域和完成条件 |

## 3. 独立预览工具

[外观独立预览器](../../spikes/avatar/art-preview/README.md) 是可直接打开的静态 Web 工具。当前默认舞台为空，导入本地原图后才显示角色。工具提供单图与 4 × 2 表情板导入、固定 3:4 舞台、深浅背景、锚点与安全区、播放/停止/减少动态，以及检查设置导出。186 × 248 CSS px 用于构图对照，放大模式用于看细节；原生窗口与实际屏幕 scale 另行验证。

几何默认角色已移除。单图不具备未绘制的表情，整图 CSS 运动不代表序列帧动画或模型；4 × 2 导入也不能直接解析 DeepSeek 的 8 × 1 原始表情板，原生裁切映射见主线计划。工具的 6 项逻辑与 8 项 Chromium 历史回归见[执行记录](../quality/avatar-art-preview-review-2026-11-24.md)，当前主线的预览器 CI 结果见[原生增量回归报告](../quality/avatar-workshop-native-regression-2026-11-25.md)。角色美术判断按实际原图另行记录。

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

## 6. 当前交付状态与下一步

| 工作 | 已有证据 | 剩余工作 |
|---|---|---|
| DeepSeek 原始素材与真实包接入（P0） | 固定 Release 原图/GIF、素材审计；PR #54 的 macOS 真实包与会话联动验证已合并 | 继续使用相同原始素材进行视觉复核 |
| 原生动作与切换（P0） | PR #55：8 组 AppKit 合成用例、38 项 Python、12 项 Node 测试及 4 项 CI 检查通过 | 核对原画在实际尺寸下的裁切、位置、透明边缘与过渡 |
| 长时运行（P0） | 1000 次合成播放迭代中缓存保持有界、无重复资源读取、结束后无活动计时器 | 数小时独立工坊驻留仍待执行并记录 |
| 独立预览工具 | 本地导入、构图对照、静止控制与导出已有实现；默认空舞台 | 按真实素材记录逐项美术判断 |
| 栖光女性辅助角色（P1） | 两张用户提供的正式女性 PNG 已指定 | 女性母版、正式八表情、正侧背、匹配半身与建模均未完成 |
| 八模型拟人化扩展 | 既有八款资源保留 | 新角色设计与动作补齐暂缓，后续独立排期 |

下一步先用 [workshop_visual.py](../../spikes/avatar/pet/workshop_visual.py)生成固定原图的离屏原生审阅图，再用 [workshop_residency.py](../../spikes/avatar/pet/workshop_residency.py)执行独立工坊驻留。审阅图的 1×/2× 表示离屏原生渲染密度，实际屏幕 backing scale 另行检查。本轮 CI 已完成 121.97 秒合成素材驻留，12 类场景共 31 次，另通过 8 组原生视图检查和 164 张审阅图生成；两小时原画驻留仍待使用真实精选包以 `--seconds 7200` 执行。

命令与参数归[本机操作](../../spikes/avatar/pet/README.md)，新增结果归[本轮外观复核报告](../quality/avatar-appearance-review-2026-11-25.md)，P0 明细归[DeepSeek 主线计划](deepseek-primary-asset-plan.md)，整体工作包归[交付计划](delivery-plan.md)。发现具体视觉缺口后按原素材最小修正；合成回归通过不代替原画视觉判断或数小时驻留结论。

栖光制作以[女性角色设计参考 Release](https://github.com/lgw2023/U-AETHERIA/releases/tag/untagged-eb05dfe7a0daed5a6e71)中的 `qiguang-female-companion-design-specification-01.png`（2,624,129 bytes）和 `qiguang-character-design-and-project-update-02.png`（2,810,855 bytes）为依据。先核对这两张原图，再制作女性母版与八表情；历史 v0.2 中性稿和旧提示词不作为返修底稿。ART-QA 场景仍在[美术质量验收](asset-quality-standard.md)定义，实际结果保留在各执行报告。
