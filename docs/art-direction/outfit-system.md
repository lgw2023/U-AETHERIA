# 衣装与饰品设计

**Feature / Module：** AVA-001 / MOD-13

**状态：** Proposed art specification · 2026-11-29。ART-W04 的 W01、WP01–WP14 共 15 张静态原画、#126 网页合书、#128 原生样本和 #131 两衣装工作室均已验收。PR #143 已合并、#142 已 Completed，受测与合并树一致。已完成的 #144 提供独立网页放书时序与控制；1860 ms 已通过本机原件实播，最终提交门禁见 PR #145。衣装主题、完整制作组合和生产组织方式继续按各自评审推进。当前 DeepSeek 默认形象与八款外观保持现状。

## 1. 设计目标与现有入口

衣装应让用户认出同一位伙伴，同时改变生活场景、材质和情绪表达的轻重。换装时优先保持脸型、发型轮廓、主要识别色及角色标记；具体固定项以每个角色的[设定页](character-design.md)为准。

现有原型已使用独立模型包验证同一角色换装，见 [M2.0 实测](../implementation/m20-live2d-renderer.md)；八款工坊形象通过启动参数选择，并非八套可组合衣柜。[资源绑定规范](../specifications/outfit-and-presentation-binding.md)定义换装语义；[当前桌宠说明](../../spikes/avatar/pet/README.md)定义已接入的菜单能力。

## 2. 首轮衣装设计范围

先为选定试制角色完成一套基础外观，再做一套轮廓仍清楚的替换衣装。此顺序是制作建议，不改变功能优先级；完整外观编辑页面仍按 [Appearance Studio](../ui-ux/screens/avatar-appearance-studio.md) 的 Proposed 契约推进。

| 衣装主题 | 视觉设计方向 | 动作设计重点 | 制作顺序建议 |
| --- | --- | --- | --- |
| 日常基础 | 简洁主色块，脸周留白，固定识别物清楚 | 待机、招呼与基础表情均易读 | 先完成，作为比例与回退基准 |
| 书桌工作 | 短外套、卷袖或围裙；用品集中在一个操作区 | 手部与工具分离，能回到空手待机 | 第二套候选，检验道具遮挡 |
| 轻松休息 | 柔软材质、低对比辅色，轮廓仍保持精神 | 低幅度姿态，静止时也完整 | 在基础动态完成后评审 |
| 纪念变化 | 一枚胸针、缎带或小挂件，保留大面积原色 | 有无饰品都不遮住脸和手势 | 与[视觉成长](visual-growth.md)候选联动 |

主题描述属于美术工作分类，不是资源包枚举或已有的自动情境换装规则。首轮无需同时制作四套。

## 3. 造型层级

以下部位用于原画、遮挡关系和成本估算，**不是新增运行时衣装槽位**。当前实现可把某一组合输出为完整衣装包。

| 美术层级 | 可变化内容 | 连续性要求 |
| --- | --- | --- |
| 头部装饰 | 发夹、帽子、耳饰 | 保留眼眉和主发型识别轮廓；记录左右位置 |
| 主体衣装 | 上衣、下装、连体服、外套 | 头身比例、肩线和脚底基准与基础版一致 |
| 手脚配件 | 手套、鞋、袜、袖口 | 握持与落脚姿势完整，关节处有补绘 |
| 身上小物 | 胸针、挂件、腰包 | 静止缩小后仍可辨认；不靠密集小字说明意义 |
| 手持道具 | 书、杯、工具 | 提供持有和放下姿势；和手掌建立明确前后关系 |
| 附属生物部件 | 尾、耳、鳍、翼等角色固有部件 | 作为角色识别结构记录，换装不随意消失或换位置 |

建议每套衣装只设置一个视觉主变化，配饰围绕它展开。主色、轮廓和标志物同时大幅改变时，先用缩略图与基础版并排复核身份辨识。

## 4. 衣装设定页交付

每套衣装提交一页可供原画与建模共用的说明，至少包括：

- 基础版与新衣装的正面并排图，标出保持不变的角色识别点。
- 正、侧、背视图和左右非对称部位；衣服背面及被道具遮住的身体有结构说明。
- 颜色与材质样本，注明布、金属、玻璃等质感区分及高光范围。
- 脚底锚点、头顶范围和动作安全区，引用 [Q 版规格](chibi-design.md)的同一版画布。
- 手持物、头饰及尾部的前后遮挡图；大幅转身时说明是否需要额外视角素材。
- 八种表情在新领口、帽沿或发饰下的适配检查，以及衣装的静态回退图。
- 该衣装的动作能力表，标明与基础版共用、需重做和暂不提供的动作。

源文件应保留可编辑图层；预览图不替代分层稿。衣装名称、修订号、引用角色设定、画布和能力差异属于**制作记录，不是新增运行字段**。

## 5. 三种制作组织的选择

| 方式 | 适合的视觉变化 | 制作工作与取舍 |
| --- | --- | --- |
| 同一模型内切换 | 脸、发、身体及运动结构基本共用 | 重用动作较方便；需处理可见性、遮挡和未显示图层的资源成本 |
| 独立模型衣装包 | 外套、裙摆、发型或肢体结构变化较大 | 可单独校准；每包都需确认表情、锚点和语义映射，不能只替换纹理 |
| 多部件组合 | 需要自由搭配多件饰品或服装 | 需先定义互斥、遮挡顺序、依赖和兼容性；当前为后续设计候选 |

本轮建议先用完整衣装包完成一组基础版/替换版对比。最终采用模型内还是独立包由 [OD-011](../implementation/open-decisions.md#od-011)结合模型与渲染实测决定；独立饰品组合也需补齐产品和契约评审。

## 6. 预览、应用与恢复

美术交付应同时支持“看得见变化”和“确认还是同一角色”：预览阶段固定相同机位、比例与背景，允许切换浅色、深色和棋盘格背景检查透明边缘。

应用成功遵循既有[首帧确认流程](../specifications/outfit-and-presentation-binding.md)。试穿只改变预览；加载新衣装时保留旧衣装。美术侧为每套衣装准备完整中性姿态，供动作缺失、减少动态或模型暂不可用时使用。

恢复默认应指向角色当前配置的默认衣装，而不是在美术文档中另指定一套全局外观。用户手动选衣装不自动改变角色性格、关系或长期记忆。

## 7. 可直接启动的试制任务

1. 选定获准试制的一个角色与基础外观，完成同画布正面设定。
2. 绘制一套“书桌工作”主题替换稿，控制为主体衣装加一个道具。
3. 对比八种表情、待机与操作道具的关键姿势，记录需要新增或重做的素材。
4. 输出两套静态回退图和能力差异表，再选择是否进入 Live2D 制作。
5. 按[美术质量验收](asset-quality-standard.md)完成视觉检查；应用、失败恢复和缺失能力另走现有运行时验收。

造型选择汇入 [OD-041](../implementation/open-decisions.md#od-041)，交付顺序见[推进计划](delivery-plan.md)。

## 8. 当前试制：栖光 C03 书桌工作装

[Issue #105](https://github.com/lgw2023/U-AETHERIA/issues/105)将上面的第二套候选落实为 E02 正面静态首稿。两张正式角色板的工作装已经给出月白短袖、深色短马甲、金扣与深蓝短裤，因此本稿按参考制作，不采用主题表中的围裙等通用候选。保留 C03 的短发、脸型、星饰与腿带侧别、双靴和空手站姿，衣装变化集中在躯干及袖口。

W01 已通过两档四底、参考线及四轮同台往返的本机原画审阅；交付规格见[brief](qiguang-work-outfit-production-brief.md)，实际状态见[记录](../quality/qiguang-work-outfit-c03-r01-2026-11-27.md)，操作见[本地任务](prompts/qiguang-work-outfit-local-codex-2026-11-27.md)。W01 的验收范围为正面空手 E02；后续 WP01/WP02 各自的静态持物能力另列，基础装的表情、半身、视角与动作不自动成为工作装能力。

本次用通用单图预览进行基础／替代装同尺度对照。W07 固定样本目录和生产 Binding 保持各自范围；已完成持书与阅读静态姿势，继续交付取放书过渡、表情、侧背和真实分层源稿，ART-W04 总项仍在进行中。

工作装持书切片 [#109](https://github.com/lgw2023/U-AETHERIA/issues/109) 已生成 WP01 第一稿：以 W01 服装和本次上传的 P04 参考副本绘制双手持书、E02 正视等待，短袖、裸露前臂与腕饰分别可见。副本身份与候选实际状态见[阶段记录](../quality/qiguang-work-book-c03-r01-2026-11-27.md)，制作与本机复核见[brief](qiguang-work-book-production-brief.md)和[本地任务](prompts/qiguang-work-book-local-codex-2026-11-27.md)。该静态姿势已通过本机 30 对网页审阅及 4 对历史补拍，阅读目光已随 WP02 完成；取放过渡继续分项制作。

工作装早期 W01 空手、WP01 正视持书与 WP02 垂眸提页三张已验收静态原画。WP02 的左指尖接页，右掌托底，双靴底比 WP01 低 2 源像素。[阅读姿势规格](qiguang-work-reading-production-brief.md) · [两档实测](../quality/qiguang-work-reading-c03-r01-2026-11-27.md)

腰前合书切片 [#114](https://github.com/lgw2023/U-AETHERIA/issues/114) 从 WP01 编辑 WP03，保留 E02 正视、短袖马甲和站位，重点核对左手握住金脊、右掌托底与闭合页块的遮挡。本机已审阅 15 张离线板和 34 对真实网页证据，8 次返回零差，最终门禁见 PR #116。[合书 brief](qiguang-work-book-close-production-brief.md) · [本地任务](prompts/qiguang-work-book-close-local-codex-2026-11-27.md) · [阶段记录](../quality/qiguang-work-book-close-c03-r01-2026-11-27.md)

WP04 在 WP01 展开书与 WP03 腰前闭书之间补上窄 V 页口和左指开始换握的一步。本机 34 对网页证据、8 次返回零像素差、4 条顺序观察及生命周期均已完成；最终干净 head 四组全 0，受测树与合并树一致。[PR #119](https://github.com/lgw2023/U-AETHERIA/pull/119) 已合并为 `3286fd314580b5410ac5a14440750e2a074d8c52`，[Issue #118](https://github.com/lgw2023/U-AETHERIA/issues/118) 已 Completed。见[WP04 制作 brief](qiguang-work-book-closing-production-brief.md)与[阶段记录](../quality/qiguang-work-book-closing-c03-r01-2026-11-28.md)。

**WP05 已完成：** [Issue #123](https://github.com/lgw2023/U-AETHERIA/issues/123) 已 Completed，[PR #125](https://github.com/lgw2023/U-AETHERIA/pull/125) 已合并。第二稿以 WP04 为编辑起点、WP03 为终点结构参考，保持头脚、E02 与身份，补金脊向画面左侧转、左指下移握脊和右掌随底角承托。本机实看 15 板、34 对真实 PNG/UI JSON、8 次返回零差及 4 条三姿势顺序观察均完成，最终门禁归 PR #125。[制作 brief](qiguang-work-book-turn-production-brief.md) · [本地任务](prompts/qiguang-work-book-turn-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-book-turn-c03-r01-2026-11-28.md)。

**四姿势合书时序 R01 已完成：** [Issue #126](https://github.com/lgw2023/U-AETHERIA/issues/126) 已 Completed，[PR #127](https://github.com/lgw2023/U-AETHERIA/pull/127) 已合并，受测与合并树逐文件一致。WP01/WP04/WP05/WP03 以 240/240/180/540 ms 正常速度完成单次合书。Stop/普通复位 WP01、自然完成及活动分镜减少动态 WP03；旧六组 P00 规则保留。16 对静态源、8 轮真实播放及 8 份完成 JSON、12 项接缝、22 个控制场景均通过，六次 Stop 返回零像素差；最终干净 head 四组全 0。[时序 brief](qiguang-work-book-closing-timing-brief.md) · [本地任务](prompts/qiguang-work-book-closing-timing-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-book-closing-timing-c03-r01-2026-11-28.md)。

**工作装合书原生样本 R01 已完成：** [Issue #128](https://github.com/lgw2023/U-AETHERIA/issues/128) 已 Completed，[PR #129](https://github.com/lgw2023/U-AETHERIA/pull/129) 已合并，受测树与合并树一致。直接复用已验收 ZIP 四原件与共享节拍，使用独立 `qiguang-work-closing-sample/v1` 工具样本和四条 `work/WPxx` route。原生入口复用共用播放器/视图；正常入包与 Stop 为 WP01，完成及活动减少动态为 WP03，隐藏取消后保持，恢复不续播，本片无暂停/恢复。16 PNG / 4 份配对 JSON、两轮完整原件实播、控制清理与最终干净 head 四组均已通过。[原生 brief](qiguang-work-closing-native-production-brief.md) · [本机任务](prompts/qiguang-work-closing-native-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-closing-native-c03-r01-2026-11-28.md)。

**工作室 R02 已完成：** [Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131) 已 Completed，[PR #133](https://github.com/lgw2023/U-AETHERIA/pull/133) 已合并，最终受测与合并树相同。同一工作室保留基础装和工作装两个已导入 profile，提供四姿势静态、单次合书和演示应用。工作装只开放四个全身姿势，不附带基础装半身、八表情或完整取放书能力。普通卡片入选为 WP01，已启用减少动态时预览为 WP03；Apply 演示首帧始终为 WP01，基础装则固定全身 E02。只有本次请求的首帧与确认均匹配，才改变“当前使用（演示）”。原件网页与最终干净 head 四组通过结果见[阶段记录](../quality/appearance-studio-work-closing-r02-2026-11-28.md)，最终回执见 [PR #133](https://github.com/lgw2023/U-AETHERIA/pull/133)。[R02 brief](appearance-studio-work-closing-production-brief.md) · [本机任务](prompts/appearance-studio-work-closing-local-codex-2026-11-28.md)。

**WP06 下放初段静态已完成：** [Issue #134](https://github.com/lgw2023/U-AETHERIA/issues/134) 已 Completed，[PR #135](https://github.com/lgw2023/U-AETHERIA/pull/135) 已合并，受测与合并树一致。书保持完整直立、左握金脊和右托底，书与双手较 WP03 下移。三原件及 15 板完成本机实看，single 实收 34 对，8 次返回全图零差；4 条观察、坏图保留与真实重载/关页清理通过，最终干净 head 四组全 0。实际回执见[阶段记录](../quality/qiguang-work-book-lowering-c03-r01-2026-11-28.md)。

**WP07 单侧撤托静态已完成：** [Issue #137](https://github.com/lgw2023/U-AETHERIA/issues/137) 已 Completed，[PR #139](https://github.com/lgw2023/U-AETHERIA/pull/139) 已合并，受测树与合并树一致。WP07 保留 WP06 的正前书路、高度、体积与完整直立闭书，左手握金脊独立承重，右掌从底角撤开。WP06／WP07／W01 三原件及 15 板实看、34 对 single、8 次返回全图零差、4 条观察、生命周期和最终干净 head 四组均已完成。[制作 brief](qiguang-work-book-support-release-production-brief.md) · [本机任务](prompts/qiguang-work-book-support-release-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-book-support-release-c03-r01-2026-11-28.md)。

**WP08 最后离手初段静态已完成：** [PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141) 已合并、[Issue #140](https://github.com/lgw2023/U-AETHERIA/issues/140) 已 Completed。该阶段接续左手解除最后握脊、双手均离书和闭书小幅下移。第三稿经三次真实生成后的主审与独立离线审阅选定：左肘仍弯，右手延续 WP07，书仍遮中央带扣、底略过短裤翻边；两档可见左指与金脊的间隙及连续封边。三原件和全部 15 板已实看，20 PNG 完整解码、原尺寸三格逐 RGBA 相等。WP07/W01 原字节复用；第三次工具输入仅 WP07，W01 用于衣装、身份、锚点与最终目标对照。本机实收 34 对，8 次切入有变化、8 次返回全图零差，4 条可信点选观察及生命周期通过。最终四组与合并树见[PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141)。[制作 brief](qiguang-work-book-hand-release-production-brief.md) · [本机任务](prompts/qiguang-work-book-hand-release-local-codex-2026-11-28.md) · [阶段记录](../quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.md)。

**下降与下沿静态组已完成：** WP09–WP14 六张静态已验收，[PR #143](https://github.com/lgw2023/U-AETHERIA/pull/143) 已合并、[Issue #142](https://github.com/lgw2023/U-AETHERIA/issues/142) 已 Completed，受测与合并树一致。工作装累计 W01、WP01–WP14 共 15 张已验静态。本机实看八原件及 15 板，实收 88 对，8 次新端点返回全图零差；60 次可信改选形成 8 条/64 阶段观察，生命周期与最终四组均通过。[阶段记录](../quality/qiguang-work-book-exit-c03-r01-2026-11-28.md)。三金扣、中心腰扣、两侧双铆钉斜片、短裤翻边和靴饰继续以已验原件为准。

**当前放书时序：** 已完成的 [#144](https://github.com/lgw2023/U-AETHERIA/issues/144) 提供独立 `work-putdown` 单次放书：WP03→WP06→WP07→WP08→WP09→WP10→WP11→WP12→WP13→WP14→W01，共 11 相位，本机实播保留 1860 ms。普通选组与 Stop 回 W01，Play 从 WP03 开始，自然完成及活动减少动态保持 W01；原件正常时钟八轮通过，工程回执见 PR #145。[放书时序 brief](qiguang-work-book-putdown-timing-brief.md) · [本机任务](prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [阶段记录](../quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md)。本轮十一原件来源表属于审阅资料；已验原件按名称、大小与摘要复用。

A14 [PR #121](https://github.com/lgw2023/U-AETHERIA/pull/121)、A15 [PR #132](https://github.com/lgw2023/U-AETHERIA/pull/132) 及既有主线成果已保留；A16 [#136](https://github.com/lgw2023/U-AETHERIA/issues/136) 与 iOS [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 独立推进。15 张工作装静态、网页合书、独立原生样本与工作室演示均已有完成证据；当前 #144 仅增加独立网页放书时序与控制，原生放书、生产衣装 Binding、表情、视角和分层各自交付。

[#146 工作装合书至空手完整串接 R01](qiguang-work-close-putdown-brief.md) 将十四相位放在同一时间线上。四条件原件实播保留 2820 ms，共享 WP03 驻留 540 ms 后直接下放，W01 驻留 360 ms 后结束。[实播与控制记录](../quality/qiguang-work-close-putdown-r01-2026-11-29.md)。

工作装空手表情已验收 W01 平静、E01 自然微笑、E07 认真。三图制包与运行时接入列入下一阶段。[本机原画记录](../quality/qiguang-work-expressions-c03-r01-2026-11-30.md)
