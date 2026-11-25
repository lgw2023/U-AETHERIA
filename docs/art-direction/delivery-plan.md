# 宠物外观推进与交付计划

**日期：2026-11-25 · 状态：A2/A3/A4 与 PR #58 成果已保留；首轮八表情及对照板已制作、离线目视完成，E02 原件保留；实际网页 64+16 组及最终干净提交本地四组验收待执行；未决制作建议仍为 Proposed · 关联：AVA-001 / MOD-13。**

本计划以 `main@d064f8975850cd2de63c48216ed42e372acc037b` 为核对基线，保留 [A3 快捷聊天](../quality/avatar-a3-quick-chat-acceptance.md)与 [A4 回执结算](../quality/avatar-a4-receipt-acceptance.md)。DeepSeek A2 原画视觉、手动及绑定会话回归、2325.037 秒常驻已完成；完整常驻标准为 1800 秒（30 分钟）。离屏图库与独立手动播放工具已按[独立演进方式](independent-evolution.md)完成整合和历史 CI。栖光女性母版首轮 [Issue #61](https://github.com/lgw2023/U-AETHERIA/issues/61)已完成，八表情阶段由 [Issue #69](https://github.com/lgw2023/U-AETHERIA/issues/69)跟踪，并配套[本地 Codex 任务](prompts/qiguang-expressions-local-codex-2026-11-25.md)。此计划与感知工程分别维护验收记录和交付节奏。

## 1. 工作包与完成条件

ART-W 是本目录的工作包编号，不是新 Feature 或新决策 ID。责任列表示所需职责，具体人员由项目安排。

| 工作包 | 交付物 | 责任领域 | 完成条件 | 当前状态 |
|---|---|---|---|---|
| ART-W01 制作基线 | 美术、造型、Q 版、表情、动作、衣装、建模、验收、原创 brief 和交付索引 | 文档协调 / 产品 / 美术 | 内部链接与现行规格一致；建议和实现可区分 | 已成文；本轮对齐 PR #57 完成状态、30 分钟标准及新旧工具分工 |
| ART-W02 同角色样张 | 一套 Q 版正侧背、匹配半身、八表情及显示模式对照 | 角色美术 / UX | 在目标尺寸上确认识别点、脚底锚点、脸部位置和背景表现 | v0.2 中性历史样张已归档；首轮八表情及同尺度对照板已制作、离线目视完成，E02 保留 C03 原件；实际网页复核待执行，正侧背与匹配半身后续推进 |
| ART-W03 新角色动作样片 | 栖光等新制作角色的待机、轻回应、思考、工作、等待、休闲关键姿势与时序；需要时补四向行走 | 动画 / Avatar | 入口、保持、出口、打断及静止姿态齐全；资源能力可说明 | Planned；栖光女性母版之后开展；DeepSeek 既有动作归 ART-W09 |
| ART-W04 衣装样例 | 同角色一套基准衣装与一套替代衣装，附识别点和遮挡对照 | 角色美术 / 建模 | 两套可辨认为同一角色，预览和应用交接清楚 | Planned；不作为 DeepSeek A2 完成的前置条件 |
| ART-W05 栖光女性辅助角色制作 | 依据两张正式女性 PNG 制作女性 Q 版母版、八表情与跨形态对照 | 美术 / UX | 与正式参考图一致；跨形态保持已核验的身份识别点；不替换默认主角 | #61 已完成 C03 网页审阅与底稿选定；#69 首轮素材及离线审阅完成，实际网页 64+16 组和最终提交本地四组待执行，见[首轮报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md) |
| ART-W06 新制作资源交接 | 被选中资源的原画源文件、静态回退、序列帧或 Live2D 文件、映射与来源清单 | 美术 / 建模 / Avatar | ART-QA 逐项有实际结果；资源能在指定客户端显示 | Planned；栖光建模与交接未完成；DeepSeek 原生接入归 ART-W09 |
| ART-W07 外观工作室视觉稿 | 资源选择、试穿、应用、失败保留旧外观的页面和组件 | UX / 客户端 | Figma/原型入口可复核，页面状态对应实际能力和回执 | Planned |
| ART-W08 独立交互预览器 | 本地 HTML/CSS/SVG/JS；单图/表情板、固定舞台、背景、锚点、静止控制与检查记录 | Avatar / UX | 本地运行、导入与切换可复现；停止/减少动态有效；导出记录对应实际画面 | 已实现；默认空舞台、导入原图后显示；6 项逻辑与 8 项 Chromium 历史回归见[工具复核](../quality/avatar-art-preview-review-2026-11-24.md) |
| ART-W09 DeepSeek 默认主角资产完善 | 现有鲸鱼娘/女仆 Q 版素材盘点、GIF 时间线、动作/表情映射、原生窗口验收 | Avatar / macOS / 美术审查 | 与 Release 原素材一致；不自行重画；路径、hash、时序、回执和截图有证据 | DeepSeek 原素材窗口视觉、手动及绑定回归通过，常驻 2325.037 秒完整验收，见 [AVA-A2](../quality/avatar-a2-native-acceptance.md) |

ART-W09 继续沿用 DeepSeek 蓝色大肥鱼现有鲸鱼娘/女仆 Q 版素材，保留 A2 已验证的画面与运行修复。ART-W02 / ART-W05 为 P1，必须以用户提供的两张正式女性 PNG 制作栖光母版、表情与跨形态资源，旧中性稿不作为底稿。八模型拟人角色保留既有资源，新增设计与补齐动作暂缓，不纳入本轮完成条件。对既有资源做适配时记录原件与派生件，不覆盖固定回归输入。

本轮已将独立原生图库与手动播放循环整合到 PR #57 基线上并通过 CI。[本地预览器](../../spikes/avatar/art-preview/README.md)仍用于单图或已整理的 4 × 2 表情板构图检查，默认不显示角色；整图 CSS 运动不计为原生动作。浏览器功能、原画判断、绑定会话常驻与合成 CI 分别记录。[栖光 v0.2 记录](qiguang-review-v0.2.md)仅作历史资料，不计为正式女性资源完成。

## 2. DeepSeek 原生交付

默认待机、行走、吃饭、工作/等待及八表情已在 186 × 248 pt 原生视图核对。1× 实窗、2× 离屏位图、深浅背景与回合打断按独立记录验收。[现有资产盘点与完善计划](deepseek-primary-asset-plan.md)

A2 已修正背向并腿过渡帧下移 20 个源像素、镜像颜色以及 DeepSeek 表情裁切；连续绑定会话实测 2325.037 秒，76 组样本。原画审阅和 30 分钟常驻均已完成，数值及实际收尾过程以 [A2 报告](../quality/avatar-a2-native-acceptance.md)和[常驻摘要](../quality/avatar-a2-native-residency.json)为准。

| 阶段 | 本轮交付与下一步 | 完成条件与当前状态 |
|---|---|---|
| 已完成 | 保留主线 `workshop_visual.py` / `workshop_residency.py`，整合 [workshop_visual_gallery.py](../../spikes/avatar/pet/workshop_visual_gallery.py) 与 [workshop_playback_residency.py](../../spikes/avatar/pet/workshop_playback_residency.py) | 代码头 `7c371a0dc89cc4f97f22adba6a660b13831c68b9` 的 Avatar 三个 job 与 Docs CI 均通过，包含最新裁切与 `frame_drop` |
| 已完成 | 独立审阅图库与合成播放回归 | 9 组原生、8 组 PortraitView 检查通过；图库 41 场景/164 张 PNG，默认未审阅；手动循环请求 120 秒、实测 123.083205 秒，属于合成短测；完整标准仍为 1800 秒 |
| 待网页复核 | 栖光同底稿八表情（P1） | C03 原件为 E02，另外七张全身图及同尺度对照板已制作、离线目视完成；实际网页 64+16 组与最终干净提交本地四组待执行，见[#69 报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md) |
| 专项 | 物理 2× 屏幕、WindowServer 呈现时钟与 iPhone | 独立排期；2× 离屏图不计为物理 2× 验证，不阻塞日常工具与美术迭代 |

完整常驻按[项目开发约定](../../AGENTS.md)执行连续实测 1800 秒，并记录实际起止、资源指标和退出清理。主线入口测绑定会话与 Host/Core/DSH；新增播放入口测独立手动场景，分别记证。命令归[本机操作](../../spikes/avatar/pet/README.md)，独立工具及整合证据归[本轮外观报告](../quality/avatar-appearance-review-2026-11-25.md)。

最终执行见 [Avatar CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662213) 与 [Docs CI](https://github.com/lgw2023/U-AETHERIA/actions/runs/45534662203)。整合前 `ee8dcb1` 证据在本轮报告中归档，原画与完整绑定常驻继续引用 A2。

以上为历史整合结果；当前及后续 PR 按[本地检查与工程交付](../delivery/ci-cd.md)运行最终提交的四组本地检查与适用专项，GitHub Actions 保持关闭。

## 3. 栖光女性辅助角色样张任务单

本阶段执行入口为[八表情制作 brief](qiguang-expression-production-brief.md)、[生成提示词](prompts/qiguang-expressions-generation-2026-11-25.md)和[本地 Codex 任务](prompts/qiguang-expressions-local-codex-2026-11-25.md)，统一由 [#69](https://github.com/lgw2023/U-AETHERIA/issues/69)跟踪。[输入登记](qiguang-reference-assets.json)已记录原件摘要、尺寸与实际查看结果；#61 的 C01–C03 制作、离线审阅和 C03 真实网页复核均已完成，见[母版记录](../quality/qiguang-master-candidate-2026-11-25.md)。本轮保留同一 C03 原件为 E02，另制七种表情，其中 E07 选重做的第二稿。八张 1086 × 1448 RGBA 与 4344 × 2896 无标签 4 × 2 表已交付，逐格解码 RGBA 一致；十页同尺度八格离线目视覆盖两档、五背景共 80 次呈现，当前无返工项。下一步为实际网页 64 组主视图与 16 组辅助视图复核，以及最终干净提交的本地四组验收。实际素材与验证结果见[新阶段报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)和[机器记录](../quality/qiguang-expressions-c03-r01-2026-11-25.json)。

| 项目 | 具体要求 |
|---|---|
| 输入 | [原创 brief](official-character.md)指定的两张已核验正式女性 PNG 与已选定 C03；保留 C03 / E02 原件，沿用[角色设计](character-design.md)与[Q 版规范](chibi-design.md)；旧中性图和提示词不作为视觉依据 |
| 设定板 | 后续阶段补正面、侧面、背面；轮廓、主辅色、稳定识别点；保留真实画布与锚点标注 |
| 表情板 | 本阶段制作 E01、E03–E08，与原件 E02 组成八格同尺寸对照；保持同一女性脸型、身体、衣装和落点；表情工作名见[表情库](expression-library.md) |
| 显示模式 | 本阶段使用 Q 版全身；匹配半身在后续阶段补齐，分别说明在桌面、聊天、角色详情中如何出现 |
| 背景 | 浅色、深色、中间灰与复杂桌面底图；底图使用合成或可用的无个人数据背景 |
| 尺寸 | 浏览器先用 186 × 248 CSS px 和放大视图检查构图；原生阶段再以 186 × 248 逻辑点检查 1×/2× backing scale。记录所用单位，不能用放大图替代小尺寸评审 |
| 动作 | 每个动作提交关键姿势、帧顺序、每帧停留、是否循环、终止姿态；先检查静态构图，再输出样片 |
| 证据 | 资源版本、制作源文件版本、预览尺寸和截图/视频入口；按[质量验收](asset-quality-standard.md)填写实际结果 |

首轮栖光评审聚焦三个问题：小尺寸下是否忠实保留正式参考图中的女性角色身份；哪些轮廓、配色、服装和配饰经原图核验后成为稳定识别点；切换表情/衣装时脸型、位置和比例是否连续。不得预设折页翘发、披肩、书签扣等旧文字稿候选特征一定存在。蓝色大肥鱼主线不等待栖光或八模型角色制作完成。评审结果直接回写对应制作页和 OD，不只保留在聊天结论中。

## 4. 先行处理的具体缺口

| 缺口 | 下一步设计产物 | 对应决策/验收 |
|---|---|---|
| 物理 2× 屏幕与 iPhone 未实测 | 单独的平台观察记录，注明实际设备与 backing scale | OD-011 / OD-015；ART-QA |
| 栖光跨姿势与衣装的锚点连续性待样张验证 | 同画布、脚底线、面部区域与道具边界的制作记录 | OD-010 / OD-041 |
| DeepSeek 本机绑定会话 | WorkshopFollower 自动映射最新回合，手动与 Stop 优先。跨平台映射继续评审 | OD-010；[表现映射](../specifications/avatar-state-to-expression-mapping.md) |
| 八表情首轮已制作及离线目视；实际网页待复核 | 同一输入摘要的 64+16 组实际网页证据、逐项目视结论，以及最终干净提交本地四组结果；#61 母版成果继续保留 | OD-041 / #69；不改变蓝色大肥鱼默认主角 |
| 六款透明 Q 版与 Qwen/GLM 白底立绘的能力差异 | 保留现状记录，新增透明 Q 版与动作后续独立排期 | OD-041；不纳入当前完成条件 |
| 可用素材与可发行资源不同 | 对选中成品建立逐件来源与渠道记录 | OD-012；[资产政策](../product/avatar-asset-community-policy.md) |

## 5. 决策与依赖

- **OD-041**：蓝色大肥鱼主角、栖光女性辅助角色、八模型拟人化角色的体系边界与优先级；栖光女性造型、比例、色板和跨形态识别点。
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

每个后续工程阶段同时维护对应 Issue 和可直接粘贴的本地 Codex 提示词。已有对应 Issue 时更新原单；提示词写明目的、最新基线、输入、必读文档、修改步骤、产物、验证命令、完成条件和回报格式。本阶段已建立 [#69](https://github.com/lgw2023/U-AETHERIA/issues/69)与[八表情本地任务](prompts/qiguang-expressions-local-codex-2026-11-25.md)。原件结果见[输入核对](../quality/qiguang-reference-intake-2026-11-25.md)，母版与十组校样结果见[母版制作审阅](../quality/qiguang-master-candidate-2026-11-25.md)，八表情实际结果见[首轮报告](../quality/qiguang-expressions-c03-r01-2026-11-25.md)。
