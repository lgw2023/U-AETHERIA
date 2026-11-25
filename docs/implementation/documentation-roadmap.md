# 产品设计与文档建设路线图

**文档工作范围：** D0–D5 产品与工程设计、模块分工、契约收敛和交付规划。D6/D7 运行时证据与当前工程阶段见[实施路线](roadmap.md)。

**评审口径：** 正式应用范围按阶段授权，Reference Core 与契约 CI 分别提供局部验证。

**状态：Proposed planning baseline；阶段退出需 Founder 确认。**

## 1. 阶段划分

| 阶段 | 工作重点 | 主要交付 | 退出条件 |
|---|---|---|---|
| D0 产品方向 | 愿景、目标用户、产品原则、边界、差异化 | Product Vision、目标用户、非目标、Feature Catalog | 产品目标和首发边界无重大冲突 |
| D1 功能体系 | 功能分层、用户旅程、角色成长、陪伴行为、感知、成人边界 | PRD、Feature Specs、用户旅程、验收标准 | P0/P1/P2 范围和依赖清晰 |
| D2 交互体验 | IA、页面、组件、状态、平台交互和内容文案 | UI/UX Specs、低保真流程、Figma Handoff | 每个 P0 场景有完整状态和页面入口 |
| D3 系统架构 | 模块地图、职责、依赖、数据所有权、运行拓扑 | Architecture Overview、Module Specs、ADR | 无双写入者、无未解释循环依赖 |
| D4 工程契约 | API、IPC、Event、DB、权限、异常、迁移、同步 | OpenAPI、JSON Schema、Data Dictionary、Migration Design | 关键 P0 契约可追踪且相互一致 |
| D5 交付规划 | 工作分解、模块先后、风险、验收、维护与发布流程 | WBS、Milestone Plan、Risk Register、Release Plan | 每项工作有 Owner、输入、输出和验收 |
| D6 技术可行性 | DSH、Live2D、平台、配对和认知 Spike 计划/执行 | Spike Brief、证据报告、ADR 更新 | 高风险技术选择有证据；未通过项有替代方案 |
| D7 正式实现 | Monorepo、模块实现、集成、Beta 和发行 | 代码、测试、构建、发行产物 | 依据发布门禁完成 |

D6 [Spike A](../spikes/spike-a-dsh-runtime.md) 已完成两轮实测。2026-11-23 获准启动 D7 [窄范围 M0](m0-runtime.md)。其余 Spike 和 D7 项目按各自门槛推进。

## 2. 当前文档成熟度基线

| 领域 | 已有基础 | 当前主要工作 |
|---|---|---|
| 产品战略 | 愿景、目标用户假设、Feature Catalog | 明确成功指标和首发范围 |
| 陪伴智能 | Memory、Personality、Relationship、Goal、Proactive 规格 | 统一领域术语、状态、策略和相互影响 |
| 环境感知 | Perception Policy、权限版本和验收 | 明确每种观察的触发、采样、保存和外发规则 |
| Avatar/Voice | Live2D、语义行为、资源流水线、音频规格 | 统一角色表现状态与 UI 场景；Voice 仍是 Proposed P1 |
| UI/UX | 页面规格、组件契约、交互流程 | 补全全部页面映射和低保真线框；Figma 尚未完成 |
| 架构 | ADR、总览、模块边界 | 完成模块级规格与责任/依赖基线 |
| API/DB/IPC | OpenAPI、Schema、数据库草案和追踪矩阵 | 解决剩余语义待决项；不宣称生产契约已冻结 |
| 平台 | macOS/iOS 能力矩阵 | 补全平台场景和限制文案 |
| 开源/运维 | 治理、CI/CD、发行和许可文档 | 明确维护承诺、资产治理和运营责任 |

## 3. 工作分解结构（WBS）

每项模块设计任务按以下结构拆分：
- WBS ID / Feature IDs / Module ID
- 问题与目标 / 非目标
- 前置输入 / 相关 ADR
- 产品行为和用户流程
- 领域模型和状态机
- API / IPC / Event / DB 影响
- UI 页面和组件影响
- 权限、隐私、渠道与许可影响
- 异常、降级、恢复
- 验收标准 / 证据
- Owner / Reviewer / 决策人
- 状态 / 阻塞项 / 变更记录

## 4. 文档完成状态

本节为阅读摘要；契约成熟度及证据条件以[冻结矩阵](contract-freeze-and-readiness-matrix.md)为准。Feature产品承诺、ADR决策、文档成熟度、工程交付和验收执行是不同维度，见[文档协同规范](documentation-coordination.md)。

- Draft：初稿，未完成交叉检查。
- In Review：领域和跨模块评审中。
- Approved：Founder/授权负责人确认设计基线。
- Validated：技术证据已支持关键假设。
- Frozen：对应机器契约已批准、验证、版本化并有兼容规则；当前草案尚未达到。
- Superseded：被新决策替代，保留历史。
- Implemented / Verified / Released：仅用于后续真实工程状态。

文档状态不能仅因 PR 合并而变为 Approved 或 Validated。

## 5. 近期建议工作包

### WP-01 全局模块蓝图
交付：系统模块地图、职责矩阵、依赖关系、模块规格模板。  
退出：每个模块有唯一权威数据域、明确上下游和不负责事项。

### WP-02 P0 功能闭环
交付：P0 功能逐项用户旅程、UI 状态、API/IPC、事件、数据、权限、异常和验收。  
退出：Feature Traceability 中每个 P0 行不再有未解释 TBD。

### WP-03 陪伴智能行为规则
交付：记忆提取/冲突/遗忘规则、人格字段演化策略、关系维度候选、主动打扰策略、Goal 生命周期。  
退出：正常、拒绝、撤回、冲突和静默路径一致。

### WP-04 平台体验与视觉设计
交付：macOS 桌宠/Chat/Studio、iPhone Companion/Chat/Memory 的完整页面与流程；Figma Handoff。  
退出：P0 页面状态覆盖完整，平台不支持能力有明确降级。

### WP-05 工程规格收敛
交付：OpenAPI/IPC/Event/DB 契约审计、错误语义、权限和同步契约。  
退出：权威来源清晰、契约无冲突、所有 TBD 有负责人和决策门槛。

## 6. 项目管理规则

- 先做依赖前置的设计，不按文档目录顺序机械推进。
- 每个工作包先审查已有文档，再决定更新或新增。
- 设计提案和已确认产品决策分开标记。
- 每次跨模块变更更新 Feature Traceability 和 ADR。
- 只在一组文档形成完整闭环后创建 PR；最终提交的本地检查通过且没有阻断问题时可直接合并。
- 不为追求文档数量而创建重复说明；每类事实指定唯一权威来源。

### WP-06 角色认知系统深化

交付：
- Identity/Actor 主体模型；
- Experience/Evidence/Memory 的认知分类与领域对象分离；
- 记忆提取、冲突、检索、时间有效性和遗忘策略；
- Persona 字段模型、版本演化、用户编辑和回滚规则；
- Relationship、Consent、Emotion、Behavior、Goal、Commitment 的边界；
- Context Assembly 与角色成长端到端流程；
- 对应数据字典、验收用例和待决事项。

退出：角色自我认知、用户认知、关系认知和短期状态不混淆；每项认知变化有来源、主体、scope、权限和版本；自动演化默认策略的冲突已提交 Founder 决策。

### WP-07 环境感知与主动行为闭环

交付：按观察源划分的用户场景、观察生命周期、感知到 Experience/Memory 的边界、Proactive Trigger/Decision/Delivery 的完整流程、勿扰/忙碌/静默规则和用户控制。

退出：任何主动表达都能解释来源和抑制原因；权限撤回/过期后迟到数据不能进入记忆或投递；静默为正常结果。

### WP-08 具身表现与角色表达

交付：
- Avatar Presentation Coordinator：语义状态、表达意图、表现通道和回执；
- Persona/Emotion/Behavior/Dialogue 到动作/表情的映射原则；
- Outfit/Presentation Binding、资源 generation 和失败回退；
- Avatar Interaction：点击、拖动、注视、静止和触控边界；
- macOS Appearance Studio、Asset Library、iOS Avatar Experience 页面规格；
- 资源社区许可、审核、撤回和发行渠道政策；
- 数据字典、Feature Traceability 和验收矩阵更新。

退出：表现意图不依赖模型参数名；同一 Character 换装不改变身份；动作/口型/表情冲突有协调规则；无 Voice/无模型时有静态降级；iOS 后台限制清晰；资源权利和分发渠道可追溯。




### WP-09 跨模块协作与端到端体验

交付：
- 端到端交互契约：命令、事件、Projection、Operation、Receipt 和唯一权威写入者；
- E2E-01..E2E-09 场景目录，覆盖首次创建、日常对话、长期成长、主动搭话、记忆遗忘、换装、设备同步、权限撤回和部分故障；
- E2E API/IPC/Event 映射，严格对照当前 OpenAPI 路由和 Proposed Event Registry；
- 跨模块故障/恢复矩阵与统一 Operation/Capability 状态语义；
- 用户旅程、UI 交互流程、模块依赖图、时序图和验收矩阵对齐。

退出：每条核心用户旅程可追踪到模块、权威写入者、API/IPC/Event、UI 状态和验收；不存在把候选当事实、accepted 当 completed、通知 accepted 当 displayed、离线草稿当权威写入的语义混淆；跨模块部分失败有可解释恢复路径。


### WP-10 工程契约与数据体系收敛

以下记录该工作包的草案交付，是否批准/验证另由退出条件判断。

交付：
- HTTP API 工程契约标准：认证主体、scope、幂等、版本并发、分页、错误、异步 Operation 和兼容规则；
- OpenAPI 全部 operationId 唯一化，并为当前全部 13 个写操作补充 Idempotency-Key；
- API Operation ID / Idempotency / Pagination Matrix；
- IPC Command Contract Standard：命令、事件、回执、sender identity、replay、expiry 和 generation；
- Database Ownership & Transaction Contract：唯一写入者、复合约束、事务、Outbox/Inbox、派生数据和迁移门禁；
- Identity/Permission/Secret Handling Contract；
- WP-10 静态工程契约审计与 Contract Freeze Readiness Matrix。

退出：每个 P0 API 有唯一 operationId、精确 Schema、错误/幂等/并发语义；IPC 命令有发送方身份、权限、回执和重放策略；事件 payload 获得领域批准；生产 DB migration 可从支持版本顺序升级并可恢复；密钥和设备身份方案经过安全评审。当前文档新增不代表已达到退出条件。


### WP-11 数据库与 Mac/iPhone 同步体系深化

交付：
- 生产实体到物理表映射计划，区分 Authoritative Core、Operational Core、Derived、Device Cache、File Resource 和 External Runtime；
- SQLite 迁移阶段计划，覆盖 baseline、认知域、权限/感知、幂等/Operation、Outbox/Inbox、资源、配对同步、派生索引和审计保留；
- Mac/iPhone Snapshot、增量事件、Cursor、离线命令、冲突、Host instance 变化和撤销配对协议；
- Correct/Forget/Delete/Archive/Revoke/Uninstall 语义与跨索引、Context、缓存、备份传播矩阵；
- WP-11 静态审计和 35 项 Planned 数据库/同步验收。

退出：唯一 baseline schema 和编号 migration 序列获批；所有 owner-scoped 表有复合约束；Inbox/Outbox/Idempotency/Operation/Tombstone/Sync Cursor 的物理模型无重复权威；离线缓存加密与撤销策略经过安全评审；升级/恢复和跨设备冲突有可执行测试证据。


### WP-12 安全、隐私与运维体系深化

交付：
- Security Architecture & Trust Boundaries：进程/模块/外部服务信任区和数据流安全门禁；
- DSH Tool & Plugin Capability Policy：能力最小化、工具审批、Prompt Injection 和副作用分级；
- Provider Processing Register：外部接收方、数据类别、用途、区域、保留条款和用户控制；
- Backup Encryption & Recovery Policy：备份分类、加密要求、隔离恢复和 RPO/RTO 演练；
- Release Security & Privacy Gates：macOS/iOS 构建、签名、隐私声明、资源许可和供应链门禁；
- Security Incident Response Runbook 与 SEC/OPS 验收矩阵；
- 与 ADR-0011/0015/0024/0027、Privacy Inventory、Operations 和 Release Checklist 对齐。

退出：实际 Provider 名单与数据流可核验；进程和工具权限边界可测试；设备密钥/缓存加密方案获批；备份加密与恢复密钥可验证；RPO/RTO 由 Founder 确认并通过演练；macOS/iOS 发布证据包完整；安全响应责任人与私密披露渠道明确。当前文档新增不代表这些退出条件已达成。


## 7. 跨工作包的文档协同

WP-01–WP-12 按领域分工，不各自维护相冲突的术语、默认值与完成状态。共用[文档协同规范](documentation-coordination.md)、[统一待决队列](open-decisions.md)和[概念一致性复核](../quality/documentation-consistency-review.md)。各工作包按 D6/D7 启动条件推进。
