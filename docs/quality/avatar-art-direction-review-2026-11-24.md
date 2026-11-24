# 宠物外观制作文档审查

**日期：2026-11-24 · 范围：AVA-001 / MOD-13 的角色美术制作文档。**

核查基线为 [`main@1dd01dfbc7b5b2185fd7b31609d450b4edf419b4`](https://github.com/lgw2023/U-AETHERIA/commit/1dd01dfbc7b5b2185fd7b31609d450b4edf419b4)。本轮阅读现行产品、UI、资源与表现规范，并对照工坊代码和既有报告；新增内容为 Markdown 制作规范、原创文字 brief、工作包与验收定义。

## 1. 交付与定义归属

[Art Direction](../art-direction/README.md)包含 10 份专题制作文档、目录和[交付计划](../art-direction/delivery-plan.md)。新增 [OD-041](../implementation/open-decisions.md#od-041) 统一管理角色美术与原创形象选择，并联动 AVA-001、Appearance Studio、Asset Pipeline、设计交接、社区贡献、路线图和验收入口。

| 内容 | 本轮结论 |
|---|---|
| 角色与 Q 版 | 固定识别点、跨形态一致性、候选比例与画布、透明背景及锚点形成制作输入 |
| 表情与动作 | 八表情细化到眉眼口和身体；区分当前整图替换及实际时序与后续分层/语义候选 |
| 衣装与建模 | 衣装对照、遮挡补绘、分层原画、能力映射、静态后备和来源交接形成清单 |
| 原创与成长 | “栖光”形成具体文字 brief；纪念页签与习惯动作保留候选状态 |
| 验收与推进 | 16 项 ART-QA 集中定义，全部 Planned；7 个 ART-W 工作包列明产物与完成条件 |

新增美术方案为 Proposed。文档合入不表示原创角色、候选比例、色板或显示模式已选定，也不改变资源字段、功能优先级和运行时默认。

## 2. 现有事实核对

| 核对点 | 依据与结果 |
|---|---|
| 默认与选择范围 | [AVA-001](../product/feature-specifications/AVA-001-avatar.md)与[桌宠说明](../../spikes/avatar/pet/README.md)：默认 DeepSeek，保留八款外观；六款透明 Q 版具备工坊动作，Qwen/GLM 为白底立绘 |
| 表情呈现 | [WorkshopPlayer](../../spikes/avatar/pet/WorkshopPlayer.mm)：八种半身表情手动选择、整张图替换；新全身表情组和展示模式仍待制作/接入 |
| 动作时序 | [workshop.py](../../spikes/avatar/workshop.py)：正背行走 4×180 ms、侧向 8×150 ms、休闲 390/390/390/3390 ms、工作 3×360 ms、等待单帧持续；左向镜像且行走不移动窗口 |
| 逻辑点与像素 | [Q 版规范](../art-direction/chibi-design.md)：现原型首次 186×248 pt；1×/2× 对应 186×248 / 372×496 px；744×992 px 为候选母版，不改运行配置 |
| 预览与应用 | [Binding](../specifications/outfit-and-presentation-binding.md)：预览独立，最新代次首帧确认后再改变有效绑定；美术交接沿用这一规则 |
| 自动表现与口型 | [Coordinator](../specifications/avatar-presentation-coordinator.md)：自动表达仍按实际接入和 OD-010 评审，纯文字不伪造语音口型 |
| 历史证据 | [macOS 回归](avatar-workshop-macos-regression-2026-11-24.md)和[素材审计](avatar-workshop-asset-rights-audit-2026-11-24.md)保留原范围；本轮未观看八款原图或新增平台实测 |

## 3. 交叉审查修订

1. 将“多姿势与多衣装锚点不统一”改为“跨姿势与衣装的锚点连续性尚待样张验证”，避免把待查项目写成已经观察到的缺陷。
2. 明确决策联动：默认形象变化关联 OD-041 与 ADR-0005；Profile 或自动表现变化关联 OD-010。
3. 统一画布、锚点与头身比例的定义入口为 Q 版规范。各制作页引用该页；官方候选比例和色板不成为社区角色的统一画风要求。

## 4. 本轮静态检查

以下检查在本轮提交前执行，范围限本次变更；不代表已建立新的持续 CI 门禁。相对路径对照固定基线完整仓库树及本轮新文件，带锚点的目标另读取正文核对。

| 检查 | 结果 |
|---|---|
| 变更范围 | 28 份 Markdown：新增 12 份美术文档和本审查，联动 15 份既有文档；没有应用代码、协议、数据库、工作流或二进制素材变更 |
| Markdown 内部路径与锚点 | 855 处相对链接、201 个不同文件/目录目标，其中 292 处含锚点；缺失路径或锚点 0 |
| ART-QA 与 ART-W 编号 | 16 个唯一 ART-QA 编号，全部 Planned；7 个唯一 ART-W 工作包 |
| OD 队列 | 39 个唯一稳定锚点；36 Open、3 Deferred；原有迁移索引保持历史范围 |
| Markdown 结构与差异 | 每份文档一个主标题、代码围栏成对；`git diff --check` 通过 |

远端契约和资源边界检查以本次 PR 的实际 CI 记录为准。没有在本轮运行 macOS/iPhone 应用、导出新图像、制作 PSD/Live2D 模型或完成 Figma 交付；相应任务状态继续为 Planned。

## 5. 下一交付

按 [ART-W02 / ART-W05](../art-direction/delivery-plan.md)制作一套同角色三视图、八表情、Q 版/半身对照及关键动作稿，先在实际桌宠尺寸检查。记录选用方案与实际视觉结果后，再扩展衣装、动画和模型接入。
