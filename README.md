# U-AETHERIA

U-AETHERIA 是一个面向个人 AI 陪伴的开源平台。它以稳定角色身份、长期记忆、人格演化和关系成长为核心，通过模型拟人化形象呈现角色，并使用独立配置的 DeepSeek Harness（DSH）承担 Agent 对话、工具与插件执行。

## 产品方向与本机预览

- **主机：** macOS Companion Host，拥有 Companion Core、SQLite、感知服务和陪伴专用 DSH 的生命周期。
- **移动端目标：** iPhone 客户端保留本机预览。产品已移除局域网设备发现与直连。后续设备配对或同步在选定连接方式后另订需求和验收。[产品范围](docs/decisions/0023-device-pairing-and-local-sync.md)
- **发行目标：** macOS 独立发行，iOS 计划经 TestFlight 测试后进入 App Store。正式发行处于规划阶段。
- **视觉：** 默认显示 DeepSeek 蓝色大肥鱼。macOS 桌宠与前台预览可以从八款拟人形象中选择，桌宠支持六款逐帧动作与全部八款的八种表情。前台预览显示所选角色的静态形象。[启动与切换](spikes/avatar/pet/README.md)
- **代码许可：** 自有软件采用 Apache-2.0。第三方代码、SDK、模型、美术、语音和角色资源分别授权。
- **治理：** Founder-led；社区欢迎贡献，项目方向、官方发布和维护者任命由 Founder 最终负责。
- **复用：** Hybrid，按能力决定复用、适配或重写。
- **人格成长：** 产品方向允许日常习惯、性格和核心人设随经历演化；Core Persona 的默认自动提交范围仍待 Founder 决策，用户可查看、修改和回滚。

## 四线开发

本地 Codex 统一负责 A 系列（macOS 与 Core）、R 系列（AVATAR-STUDIO）、H 系列（栖光类真人角色）和 iOS 系列的开发、联调与验收。需要 Gemini 绘图时，本地 Codex 提供提示词和参考素材，用户出图并回传原件，本地 Codex 复核和接入。详见[项目开发约定](AGENTS.md)与[美术流程](docs/art-direction/README.md)。

## 公开审阅

从 [main 提交记录](https://github.com/lgw2023/U-AETHERIA/commits/main/)、[Issue](https://github.com/lgw2023/U-AETHERIA/issues?q=is%3Aissue)、[PR](https://github.com/lgw2023/U-AETHERIA/pulls?q=is%3Apr) 和 [公开发行记录](https://github.com/lgw2023/U-AETHERIA/releases) 核对开发状态。仓库关闭了 GitHub Actions。复核构建与测试时，请对照 PR 中的受测提交、平台和各组结果，按[本地检查说明](docs/delivery/ci-cd.md)运行[检查脚本](scripts/local_checks.py)。本机验收原件、私有素材与未发布草稿不在公开审阅范围内。

[Apache-2.0](LICENSE) 适用于项目自有软件。文档的单独许可仍[待确认](docs/decisions/0026-open-source-licensing-and-assets.md)。第三方依赖、字体、Live2D SDK、模型和美术资源需分别核对授权，参见 [NOTICE](NOTICE)、[渲染依赖](docs/implementation/m20-live2d-renderer.md)和[素材授权审计](docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.md)。贡献前请阅读[贡献指南](CONTRIBUTING.md)与 [DCO](DCO.txt)。

## 文档入口

- [文档协同规范](docs/implementation/documentation-coordination.md)：概念边界、权威来源、变更联动和状态语义。
- [概念一致性复核](docs/quality/documentation-consistency-review.md)：本轮冲突处理、剩余决策和静态检查结果。
- [统一待决队列](docs/implementation/open-decisions.md)：稳定决策 ID、责任领域、依赖和完成条件。

- [产品战略](docs/strategy/README.md)：愿景、目标用户与差异化假设。
- [架构决策](docs/decisions/README.md)：ADR-0001 至 ADR-0027。
- [产品规格](docs/product/README.md)：用户旅程、功能目录、角色成长和验收。
- [P0 功能闭环矩阵](docs/product/p0-feature-closure-matrix.md)：10 项首发核心功能的产品、UI、API/IPC、数据和验收覆盖。
- [架构设计](docs/architecture/README.md)：运行拓扑、模块地图、职责矩阵、端到端交互契约、依赖关系、状态机和时序图。
- [全局模块地图](docs/architecture/system-module-map.md)：20 个逻辑模块及四层架构分组。
- [模块职责矩阵](docs/architecture/module-responsibility-matrix.md)：领域责任、决策权和跨模块协作。
- [模块依赖关系](docs/architecture/module-dependency-map.md)：依赖图、数据流和禁止依赖。
- [模块规格模板](docs/architecture/module-spec-template.md)：后续逐模块深化的统一模板。
- [模块规格索引](docs/architecture/module-spec-index.md)：20 个模块的现有文档覆盖情况和深化顺序。
- [UI/UX](docs/ui-ux/README.md)：信息架构、交互状态、组件契约、P0 页面覆盖和设计评审规范。
- [宠物外观与角色美术](docs/art-direction/README.md)：美术基准、Q 版比例、表情动作、衣装、建模交付、原创角色候选和视觉验收。
- [前端工程](docs/frontend/README.md)：状态管理、API Client、组件和窗口规范。
- [后端工程](docs/backend/README.md)：领域层、记忆/证据、人格演化、关系、情绪、目标和上下文组装规格。
- [陪伴认知产品模型](docs/product/companion-cognition-model.md)：角色身份、记忆、人格、关系、情绪、目标与主动表达的整体闭环。
- [工程规格](docs/specifications/README.md)：NFR、事件目录、进程 IPC、扩展 SDK、Live2D、音频与资源流水线。
- [API 契约](docs/api/README.md)：OpenAPI、WebSocket、错误、工程契约标准和兼容。
- [数据库设计](docs/database/README.md)：实体到物理表映射、SQLite 迁移顺序、数据生命周期、Mac/iPhone 同步和复合关系约束。
- [平台工程](docs/platforms/README.md)：macOS Host、iOS Client 和能力矩阵。
- [部署运维](docs/operations/README.md)：安装、健康、加密备份、恢复、事故响应和安全发行门禁。
- [质量与 AI 回归](docs/quality/ai-regression.md)：认知质量、长期一致性和回归门禁。
- [AI 评测场景目录](docs/quality/ai-evaluation-scenarios.md)：记忆、人格、关系、主动行为、表现和同意边界的合成测试。
- [成人内容与同意机制](docs/product/adult-content-and-consent.md)：渠道策略、资格、同意与边界。
- [契约一致性审计](docs/quality/contract-audit.md)：跨 API、Schema、SQL、事件和 Feature 的问题清单。
- [WP-10 工程契约审计](docs/quality/wp10-engineering-contract-audit.md)：当前 API、IPC、Event、DB、安全和运维收敛状态。
- [WP-11 数据库与同步审计](docs/quality/wp11-database-sync-audit.md)：数据库草案重叠、迁移链、删除传播和双端同步缺口。
- [数据库与同步验收矩阵](docs/quality/database-sync-acceptance-matrix.md)：35 项 Planned 数据库与同步场景。
- [工程契约冻结矩阵](docs/implementation/contract-freeze-and-readiness-matrix.md)：Approved、Validated、Frozen、Implemented、Verified 的阶段门槛。
- [Feature 契约追踪矩阵](docs/quality/feature-contract-traceability.md)：功能到 API、事件、数据库、UI 和验收的追踪关系。
- [E2E 场景目录](docs/architecture/end-to-end-scenario-catalog.md)：九条核心端到端用户体验与模块协作场景。
- [E2E API/IPC/Event 映射](docs/architecture/e2e-api-ipc-event-map.md)：对照当前真实 OpenAPI 路由和事件注册表。
- [E2E 验收矩阵](docs/quality/end-to-end-acceptance-matrix.md)：九条端到端场景的 Planned 验收集合。
- [技术 Spike 计划](docs/spikes/README.md)：DSH、Live2D、设备配对、记忆与成长验证。
- [产品设计与文档建设路线图](docs/implementation/documentation-roadmap.md)：D0–D5 的设计与规划及 WP-01 至 WP-12 工作包。
- [本地检查与合并](docs/delivery/ci-cd.md)：在最终提交运行 `python3 scripts/local_checks.py`，以本地证据验收。
- [版本与发行](docs/delivery/release-management.md)：版本、发行和交付流程。
- [测试策略](docs/testing/README.md)：自动化测试、AI 评测和性能基线。
- [开发者指南](docs/development/README.md)：本地开发、Mock 服务和贡献流程。
- [隐私与安全](docs/privacy/README.md) · [安全架构与威胁模型](docs/security/README.md)
- [Provider 数据处理登记册](docs/privacy/provider-processing-register.md)：第三方接收方、处理目的、数据类别和披露要求。
- [WP-12 安全/隐私/运维验收矩阵](docs/quality/security-privacy-operations-acceptance.md)：计划中的安全与发布测试。
- [WP-12 安全/隐私/运维审计](docs/quality/wp12-security-privacy-operations-audit.md)：现有政策基线、关键阻塞项与发布门禁。
- [社区治理](docs/community/README.md) · [社区运营](docs/community/operations.md) · [上游复用矩阵](docs/references/upstream-matrix.md) · [规划证据](docs/evidence/README.md)

## 核心架构原则

1. Character Identity 与 DSH session、模型、衣装、设备解耦。
2. Mac Core 是首版角色状态和认知数据的权威写入者。
3. DSH 是 Agent 执行权威；Core 是角色上下文、记忆、关系和权限策略权威。
4. iPhone 通过 API 使用同一个角色，不运行第二套权威人格/记忆系统。
5. 感知、保存、模型处理、通知和主动展示分别授权。
6. 首版本地优先，不建设云端 Core 或强制云同步。
7. 软件许可不覆盖第三方 SDK、Live2D 模型、角色资源或用户数据。

## 项目状态

D6 [Spike A](docs/spikes/spike-a-dsh-runtime.md) 已完成两轮验证。D7 已获准进入窄范围 M0，接通 macOS Host、独立 Mac Core 与真实 DSH。M0.1 已验证由 Core 在新 DSH Session 重建近期对话。 [启动与复现](m0/README.md) · [M0.1 初验](docs/implementation/m01-conversation-history.md)

M0.2 实测旧 Session 批量对账和 V4-Flash 历史区块的 Tokenizer 校准。正式预算仍按 OD-006 评审。[M0.2 报告](docs/implementation/m02-context-reconciliation.md)

M1.0 已验证本机角色身份、角色隔离的文字对话和可恢复经历来源。SQLite v3 原地保留 M0 未分配历史。[M1.0 初验](docs/implementation/m10-identity-conversation.md) · [运行命令](m0/README.md#m10-角色文字对话)

M1.1 已验证本机经历提取、人工审核、版本化记忆和逻辑遗忘。运行库原地升级至 v4。[M1.1 评测与 macOS 实测](docs/implementation/m11-memory-pipeline.md) · [运行命令](m0/README.md#m11-本机记忆流程)

M1.2–M1.4 已在本机验证证据驱动的人格成长、关系和情绪状态以及显式启用的认知组合。Provider 证据限于各报告记录的真实 DSH 运行时和隔离合成端点。 [M1.2](docs/implementation/m12-personality-growth.md) · [M1.3](docs/implementation/m13-relationship-emotion.md) · [M1.4](docs/implementation/m14-cognitive-integration.md)

D7 M2.0 已有可独立运行的 macOS 与 iPhone Simulator 角色预览。 [Spike B 双端运行命令](spikes/avatar/README.md) · [实测与许可范围](docs/implementation/m20-live2d-renderer.md)

**本机 PetWindow 当前能力**　栖光基础装 E02 与工作装 W01 均支持静态绑定、首帧确认与重开恢复。各自可安装并显式播放一次完整动作。基础装取书、阅读、放书共 32 相位、8360 ms，工作装合书至空手共 14 相位、2820 ms。[操作入口](spikes/avatar/pet/README.md#已绑定基础装的取书阅读放书) · [实窗记录](docs/quality/qiguang-pet-base-motion-r01.md)

D7 M2.1 提供 macOS 常驻角色窗口、菜单栏恢复与可选的真实 Core 连接。[桌宠启动与回归](spikes/avatar/pet/README.md) · [本机验收](docs/implementation/m21-macos-pet-window.md)

绑定会话的原生桌宠可在思考转为回复时结算旧动作的赋图和中断，诊断可按命令追溯确认、拒绝及重试结果。[AVA-A4 验收](docs/quality/avatar-a4-receipt-acceptance.md)

M2.2 的本机 L1 预览已验证逐类授权、撤权、Helper 生命周期和主屏两小时驻留。虚拟扩展屏复跑仍待补证。[M2.2 报告](docs/implementation/m22-macos-perception.md)

M2.3 设计基线已合并，Founder/隐私决定和技术 Spike 验收待完成，生产实现未开始。[设计基线](docs/implementation/m23-screen-understanding-design.md) · [Spike 分项证据](docs/implementation/m23-screen-understanding-spike-2026-11-24.md) · [契约门禁](docs/implementation/contract-freeze-and-readiness-matrix.md#m23-screen-understanding-readiness)

Avatar Workshop 代码已合并，八形象可以从私有本机包加载。逐件审计已完成，公开发行白名单为空，发行所需权利待补齐。前台预览使用静态形象，桌宠在六个形象上提供原生逐帧动作。[素材权利](docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.md) · [本机回归](docs/quality/avatar-workshop-macos-regression-2026-11-24.md)

栖光工作装支持一次导入静态 W01、三表情与 2820 ms 合书动作。桌宠可手选或跟随绑定会话，外观管理窗可独立预览。[普通入口与完整样本](spikes/avatar/pet/README.md#工作装三表情与会话静态跟随) · [本机验收记录](docs/quality/qiguang-pet-work-expressions-r01.md)

角色美术制作基线已起草，包含同角色多形态、表情/动作样张要求及原创角色 brief。默认 DeepSeek 与八款外观沿用现状；新增视觉方案按 OD-041 评审。样张、动画、模型及外观工作室视觉稿的交付顺序见[美术推进计划](docs/art-direction/delivery-plan.md)。

栖光外观工作室工作装合书 R02 已随 [PR #133](https://github.com/lgw2023/U-AETHERIA/pull/133) 合并，[Issue #131](https://github.com/lgw2023/U-AETHERIA/issues/131) 已 Completed；两衣装预览与演示应用的完成记录见[报告](docs/quality/appearance-studio-work-closing-r02-2026-11-28.md)。WP06 闭书双手下放初段静态及最终四组已通过，[PR #135](https://github.com/lgw2023/U-AETHERIA/pull/135) 已合并、[#134](https://github.com/lgw2023/U-AETHERIA/issues/134) 已 Completed，受测树与合并树一致。[WP06 本机原画报告](docs/quality/qiguang-work-book-lowering-c03-r01-2026-11-28.md)。

WP07 闭书单侧撤托已完成本机 34 对 single 静态、生命周期及最终干净提交四组验收，[PR #139](https://github.com/lgw2023/U-AETHERIA/pull/139) 已合并、[Issue #137](https://github.com/lgw2023/U-AETHERIA/issues/137) 已 Completed，受测与合并树相同。左手握金脊独立承重、右托手撤开的静态结论保留。[WP07 阶段记录](docs/quality/qiguang-work-book-support-release-c03-r01-2026-11-28.md)。

WP08 闭书最后离手初段静态已验收；[PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141) 已合并、[Issue #140](https://github.com/lgw2023/U-AETHERIA/issues/140) 已 Completed，受测与合并树一致。三次真实生成后，第三稿经主审和独立离线审阅选定：左指全部离开金脊，右手延续撤托；左肘仍弯，完整直立闭书小幅下移，仍遮住中央带扣。三原件及全部 15 板已实看，20 PNG 完整解码、原尺寸三格逐 RGBA 相等；本机实收 34 对，8 次切入有变化、8 次返回全图零差，4 条可信点选观察及生命周期通过。最终四组与合并树见[PR #141](https://github.com/lgw2023/U-AETHERIA/pull/141)。[WP08 brief](docs/art-direction/qiguang-work-book-hand-release-production-brief.md) · [本机任务](docs/art-direction/prompts/qiguang-work-book-hand-release-local-codex-2026-11-28.md) · [阶段记录](docs/quality/qiguang-work-book-hand-release-c03-r01-2026-11-28.md)。

WP09–WP14 六张静态已验收，[PR #143](https://github.com/lgw2023/U-AETHERIA/pull/143) 已合并、[Issue #142](https://github.com/lgw2023/U-AETHERIA/issues/142) 已 Completed，受测与合并树一致。工作装累计 W01、WP01–WP14 共 15 张已验静态。本机实看八原件及 15 板，实收 88 对，8 次新端点返回全图零差；60 次可信改选形成 8 条/64 阶段观察，生命周期与最终四组均通过。[静态组记录](docs/quality/qiguang-work-book-exit-c03-r01-2026-11-28.md)。

已完成的 [#144](https://github.com/lgw2023/U-AETHERIA/issues/144) 提供独立 `work-putdown` 单次放书：WP03→WP06→WP07→WP08→WP09→WP10→WP11→WP12→WP13→WP14→W01，共 11 相位，原件实播保留 1860 ms。普通选组与 Stop 回 W01，Play 从 WP03 开始，自然完成及活动减少动态保持 W01；四条件八轮原件实播及 50 案通过，最终提交与工程回执见 [PR #145](https://github.com/lgw2023/U-AETHERIA/pull/145)。[放书时序 brief](docs/art-direction/qiguang-work-book-putdown-timing-brief.md) · [本机任务](docs/art-direction/prompts/qiguang-work-book-putdown-timing-local-codex-2026-11-29.md) · [阶段记录](docs/quality/qiguang-work-book-putdown-timing-c03-r01-2026-11-29.md)。

[#146 工作装合书至空手完整串接 R01](docs/art-direction/qiguang-work-close-putdown-brief.md) 将十四相位放在同一时间线上。四条件原件实播保留 2820 ms，共享 WP03 驻留 540 ms 后直接下放，W01 驻留 360 ms 后结束。[实播与控制记录](docs/quality/qiguang-work-close-putdown-r01-2026-11-29.md)。

四姿势 1200 ms 合书、原生样本、两衣装工作室与 15 张静态继续保留。当前网页放书使用既有原件；原生放书、生产 Binding 和平台专项各自交付。A15 [PR #132](https://github.com/lgw2023/U-AETHERIA/pull/132) 已保留，A16 [#136 / PR #138](https://github.com/lgw2023/U-AETHERIA/pull/138) 与 iOS [PR #124](https://github.com/lgw2023/U-AETHERIA/pull/124) 独立推进。

M3 iPhone 产品客户端、M4 主动行为与 M5 正式发行处于规划阶段。跨设备同步待产品选型。[阶段和退出条件](docs/implementation/roadmap.md) · [基线核查](docs/quality/documentation-consistency-review.md#7-2026-11-24-main-基线校准)

[#148 工作装合书至空手原生样本 R01](https://github.com/lgw2023/U-AETHERIA/issues/148) 使用独立十四源样本，显式 Play 从 WP01 开始，2820 ms 后回 W01。见[制包、构建及本机验收命令](docs/art-direction/prompts/qiguang-work-close-putdown-native-local-codex-2026-11-29.md)和[原件实窗记录](docs/quality/qiguang-work-close-putdown-native-r01-2026-11-29.md)。
