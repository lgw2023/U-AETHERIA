# 文档协同与概念一致性规范

**整理日期：2026-11-21。** 本页统一已有文档的阅读、引用和变更规则，不批准未决产品默认值，不冻结技术契约。当前工程执行范围为 D7 [M2.2 macOS Perception L1](m22-macos-perception.md)，基于 [M2.1 桌宠](m21-macos-pet-window.md)。阶段定义见[文档建设路线图](documentation-roadmap.md)。

## 1. 每类事实只有一个定义入口

“权威来源”表示该类事实应在哪里维护，不表示该文件中的草案已经获批。具体字段存在于 Schema，也不能反向证明整个功能已经承诺或实现。

| 要回答的问题 | 定义入口 | 其他文档的协作方式 |
|---|---|---|
| 这项功能属于什么优先级、是否承诺 | [Feature Catalog](../product/feature-catalog.md) | 引用 Feature ID；页面、路线图和验收不得自行升级范围 |
| 用户具体能做什么、失败后看到什么 | [Feature Specs](../product/feature-specifications/README.md)及对应产品政策 | UI/领域/API 分别映射行为；缺路由不等于删除产品需求 |
| 哪项产品或架构选择已经确认 | [ADR 索引](../decisions/README.md)及对应 ADR 的决定部分 | 区分已确认方向与候选实现；后续决定明确写明取代范围 |
| 尚未决定什么、由谁整理、何时必须决定 | [Open Decisions](open-decisions.md) | 统一引用 OD-ID；其他目录只列影响和链接，不另设默认答案 |
| 认知对象分别是什么 | [Companion Cognition Glossary](../backend/companion-cognition-glossary.md) | 各领域模型细化其拥有的对象，不把认知用途强制变成表 |
| 谁决定、谁写入、谁执行 | [Module Responsibility Matrix](../architecture/module-responsibility-matrix.md) | 逻辑领域决定在 Core 事务边界提交；模块数不等于进程数 |
| HTTP 当前实际声明了什么 | [OpenAPI](../api/openapi.yaml) | 路径、method、operationId、字段与枚举精确引用；未声明部分标为设计缺口 |
| IPC/域事件当前声明了什么 | [Command Registry](../protocols/command-registry.json)、[Event Registry](../protocols/event-registry.json)及所引 Schema | Catalog 解释用途与协作；旧示例不能成为第二套规范 |
| 跨模块业务状态怎样解释 | [End-to-End Interaction Contract](../architecture/end-to-end-interaction-contract.md)及领域状态机 | API/WS/IPC/投递/UI 各自给出映射，不强求枚举一一相同 |
| 实体以后落在哪、如何迁移 | [Entity-to-Table Mapping](../database/production-entity-table-map.md)、[Migration Plan](../database/migration-sequence-plan.md) | 当前 SQL 均为设计草案；生产物理结构需批准后的编号 migration |
| 页面和组件怎样体现业务状态 | [UI/UX Specs](../ui-ux/README.md) | 交互状态映射权威回执；Figma/token source 建立后管理视觉值 |
| 角色怎样画、怎样制作和检查视觉连续性 | [Art Direction](../art-direction/README.md) | 管理造型、比例、表情、动作、衣装与美术验收；候选由 OD-041 归口，不替代功能范围、运行时契约或 UI Token |
| 应验证什么、什么已经通过 | [Acceptance Matrix](acceptance-matrix.md)、各领域验收表与实际证据报告 | 场景定义和执行结果分开；测试名或计划不等于 Passed |
| 当前 CI 实际做了什么 | [docs-contracts workflow](../../.github/workflows/docs-contracts.yml)及所调用脚本 | [CI/CD 文档](../delivery/ci-cd.md)分别说明已存在检查和目标门禁 |
| 历史设计、上游行为来自哪里 | [Evidence Index](../evidence/README.md) | 保留来源快照；上游或旧端证据不转换为当前项目实现结果 |

**发生冲突时：** 先识别是否为不同层次、平台、用途或版本；再查适用范围内已确认决定及其替代关系。明确的引用错误直接修正。涉及未批准语义时登记 OD，保留候选并标明差异，不能因文件更新更晚、篇幅更长或机器可解析就自动胜出。已接受决定的实际变更按 ADR 流程评审；本轮编辑性澄清不产生新的产品批准。

## 2. 必须保持一致的概念边界

### 产品、身份与运行位置

| 概念 | 统一解释与适用边界 | 详细来源 |
|---|---|---|
| Local-first / Mac-host | Mac Core 是角色资料权威主机；不等于全部推理离线。获准数据仍可交给配置的 DSH/Provider | [ADR-0021](../decisions/0021-macos-ios-client-architecture.md)、[Provider Register](../privacy/provider-processing-register.md) |
| macOS Host / DSH Host plugin | 前者管理应用进程生命周期；后者转发已配对工作事件。名称中的 Host 不能互换 | [ADR-0002](../decisions/0002-harness.md)、[Module Map](../architecture/system-module-map.md) |
| iPhone Client / DSH Client plugin | 前者是配对移动应用；后者是 DSH 界面扩展职责，不是第二台权威 Core | [ADR-0021](../decisions/0021-macos-ios-client-architecture.md)、[Extension SDK](../specifications/extension-sdk.md) |
| Owner / Character / Actor / Principal | 资料所有者、稳定角色、事件/认知主体、调用认证主体分别建模；名称、设备和模型不能替代它们 | [Identity and Actor Model](../backend/identity-and-actor-model.md)、[Security Contract](../security/identity-permission-and-secret-contract.md) |
| 本地同步 / 快照迁移 / 云同步 | 配对 iPhone 接收获准投影并提交命令；快照迁移是显式导入导出；云 Core/官方 Relay 不在首版 | [ADR-0020](../decisions/0020-multi-character-and-sync.md)、[Local Sync](../database/mac-iphone-sync-protocol.md) |
| P0 / 目标架构能力 | AVA-001 文本/视觉闭环不依赖 VOI-001；关系方向已承诺但 REL-001 是 P1，GROW-001 首发优先级待定 | [Feature Catalog](../product/feature-catalog.md) |
| 技术候选 / 平台决定 | macOS Host+iPhone 已确认；Electron/Vue、Python/FastAPI、桌面 IPC、iOS Live2D 后端仍需各自验证 | [OD-014](open-decisions.md#od-014)、[OD-015](open-decisions.md#od-015)、[OD-024](open-decisions.md#od-024) |

### 认知、感知与授权

| 概念 | 统一解释与适用边界 | 详细来源 |
|---|---|---|
| Observation / Experience / Evidence / Memory | 观察是有时效的获准信号；经历记录发生了什么；证据关联来源；记忆是经评估、可纠正的认知。前者不自动晋升后者 | [Cognition Glossary](../backend/companion-cognition-glossary.md)、[Observation Lifecycle](../backend/observation-domain-and-lifecycle.md) |
| Persona / Emotion / Behavior | 长期人设版本、角色短期情绪、当次行为选择分别管理；表现动作不能反向制造人格事实 | [Cognition Model](../product/companion-cognition-model.md) |
| 自动演化能力 / 默认自动提交 | 已确认可以演化；默认模式、字段例外和控制粒度仍为 OD-001。`user_only` 或自动模式均不能被夹具/页面默认为已批准 | [OD-001](open-decisions.md#od-001) |
| 字段锁定 / 可见范围 | 锁定限制自动写入；有效且获准的锁定字段仍可进入 Context。锁定不替代 scope/permission 过滤 | [Persona Schema](../backend/persona-schema-and-evolution.md) |
| Goal / Commitment / Task / Operation | 目标是意图，承诺需要适当接受/送达依据，Task/Operation 跟踪实际执行；角色提出目标不授予现实执行权限 | [Goal Model](../backend/goal-and-commitment-domain-model.md) |
| Relationship / Consent / Permission / Eligibility | 关系亲密度、当前互动同意、数据/动作授权、平台内容资格分别判断；一项不能授予其余三项 | [Relationship Policy](../product/relationship-experience-policy.md)、[Permission Contract](../security/identity-permission-and-secret-contract.md) |
| L1 / L2 / L3 | L1 是分项授权的 App/空闲等元数据；L2 是有界屏幕内容理解；L3 是粗粒度输入活动统计、首版不纳入 P0。系统音频另作 PER-004 候选 | [Perception Scenarios](../product/perception-scenarios.md)、[ADR-0006](../decisions/0006-perception.md) |
| 授权提示 / OS grant / 应用 grant | 看过 tip 不等于授权；系统允许不替代应用按用途/范围/接收方授权；配对也不一并授权采集、外发、长期记忆或主动通道 | [Permission Flow](../ui-ux/user-flows/permissions.md) |
| 撤权 / 遗忘 / 删除 / 归档 | 撤权阻断对应用途并使依赖该 grant 的在途结果失效；遗忘停止认知使用；删除清理选定数据并传播 tombstone；归档保留资料且停止活跃行为 | [Deletion & Propagation](../database/deletion-and-propagation-matrix.md) |
| 关闭采集 / 已有历史 | 关闭采集不隐含删除独立获准保存的旧历史；也不能继续用于已撤回的用途。保留、展示、再发送、遗忘分别核对 | [ADR-0011](../decisions/0011-data-permissions.md) |
| 静默 / 主动表达 | 静默是无用户投递的正常决定；不能用一条“我先不打扰”的通知代替静默。忽略/拒绝影响打扰策略，不扣关系或惩罚人格 | [Proactive Policy](../product/proactive-companion-policy.md) |

### 提交、同步与表现

| 概念 | 统一解释与适用边界 | 详细来源 |
|---|---|---|
| Command / Event / Projection / Receipt | 请求改变状态、已经发生的领域事实、可再建的读取视图、通道执行证据分别建模 | [E2E Contract](../architecture/end-to-end-interaction-contract.md) |
| accepted / committed / delivered / displayed / played / read | 接受命令不等于持久提交；提交不等于送达；送达不证明显示、播放或已读。角色承诺另需完整语义及适当送达依据 | [ADR-0009](../decisions/0009-dialogue-and-audio.md)、[E2E Contract](../architecture/end-to-end-interaction-contract.md) |
| 消息持久化 / 流式显示 | Core 保存消息不等待 UI 回执；临时 delta 不天然等于可恢复历史。客户端按消息 ID/序号恢复，不能用显示进度代替提交事实 | [E2E-02](../architecture/end-to-end-scenario-catalog.md#e2e-02-日常陪伴自由对话到视觉表达) |
| 打断表现 / 取消任务 / Unknown | 停止语音或生成不能撤销已发生的工具副作用；取消需独立执行回执；Unknown 先查询原操作，不盲目重试 | [DIA-002](../product/feature-specifications/DIA-002-turn-control.md) |
| request_id / idempotency_key / operation_id / event_id | 请求关联、同逻辑命令去重、异步执行、不可变事件身份不同；不能用文本相同或 cursor 相同判断重复 | [API Standard](../api/engineering-contract-standard.md)、[IPC Standard](../protocols/ipc-command-contract-standard.md) |
| version / generation / cursor / watermark | 资源并发版本、运行/会话/表现代次、流读取位置、快照或删除边界分别比较；须写全字段名，不能统称“版本号” | [Local Sync](../database/mac-iphone-sync-protocol.md)、[Transactions](../backend/transactions-and-repositories.md) |
| pending_local / 服务端 queued | 前者仅在设备暂存草稿或获准待提交命令；后者需服务端受理。未发送草稿不因重连自动发送；用户已明确提交的获准命令才按规则恢复。iPhone 离线不能显示记忆/人格已生效 | [DEV-001](../product/feature-specifications/DEV-001-device-sync.md) |
| 配对撤销 / 离线清理 | Host 立即拒绝撤销凭据；离线客户端无法被承诺即时远程擦除，按获知撤销后的清理和缓存密钥方案处理 | [Device Pairing](../security/device-pairing.md)、[OD-029](open-decisions.md#od-029) |
| 衣装 Preview / Active Binding | 预览不改变权威外观；最新表现代次首帧成功回执后才确认绑定，失败保留最后确认的衣装 | [Outfit Binding](../specifications/outfit-and-presentation-binding.md) |
| 恢复 / 回滚 / 重放 | 恢复要先合并删除/撤权水位；人格回滚创建新版本；重放旧事件不能复活遗忘事实、权限或重复副作用 | [Backup Policy](../operations/backup-encryption-and-recovery-policy.md)、[ADR-0010](../decisions/0010-character-growth.md) |

## 3. 状态使用不同维度，不能互相推导

| 维度 | 例子 | 不代表什么 |
|---|---|---|
| 功能优先级 | P0/P1/P2/TBD | 不代表开发进度；TBD 不计入已承诺 P0 数量 |
| 产品范围状态 | Committed / Proposed / Deferred | Committed 表示方向承诺，不表示实现或验收完成 |
| 决策状态 | 已确认方向 / Proposed / Superseded | 一个 ADR 内仍可有待验证实现细节，需逐项限定 |
| 契约成熟度 | Draft → In Review → Approved → Validated → Frozen | PR 合并或 lint 通过不自动推进状态 |
| 工程交付 | Implemented / Verified / Released | 必须有对应代码、测试或发行证据 |
| 验收执行 | Planned / Passed / Failed 等 | Planned 表示计划；报告须绑定实际提交和环境 |
| 设计阶段 / 工作包 | D0–D7 / WP-01–WP-12 | D 是阶段，WP 是工作内容；有文档不表示阶段退出 |
| 历史参考验证 | 旧端/上游某提交的测试结果 | 不代表当前 U-AETHERIA 平台、运行时和数据契约已验证 |

冻结条件统一见 [Contract Freeze & Readiness Matrix](contract-freeze-and-readiness-matrix.md)。同一个功能可同时是 `P0 + Committed + API Draft + Test Planned`，这些描述不冲突。

## 4. 修改一处定义，需要联动哪些文档

| 变化入口 | 必须检查的联动范围 |
|---|---|
| 功能范围/优先级 | Catalog → Feature Spec → P0 Closure → UI Coverage → Feature Traceability → E2E/Acceptance → Roadmap |
| 主体/认知/生命周期 | 领域模型 → Glossary → ADR 差异说明 → DB Dictionary/Mapping → API/IPC/Event → UI 状态 → 正负向验收 |
| 权限、遗忘、撤销、内容资格 | Policy/ADR → Data Inventory → Provider Register → Context/Perception/Proactive → Sync/Backup → UI → 安全验收 |
| API/IPC/Event 名称或字段 | 先审查机器契约 → Standard/Map → 客户端与模块引用 → fixtures/compatibility计划 → 追踪矩阵 |
| 平台或技术栈 | ADR → 平台/架构/前端 → 部署与安全 → 能力矩阵 → Spike 计划与平台验收 |
| UI 状态或文案 | 页面/流程/组件 → 实际业务回执和错误 → 离线/冲突/撤回路径 → E2E；不得用文案补造接口能力 |
| 角色美术或制作规格 | Art Direction → AVA-001 / Appearance Studio → Asset Pipeline / Handoff → ART-QA；若改变默认形象，联动 OD-041 与 ADR-0005；若改变 Profile 或自动表现，联动 OD-010 |
| 待决事项关闭 | OD 记录选择/决策人/依据 → 对应 ADR/主规范 → 所有候选表述与引用 → 撤下旧默认；技术验证另记 |
| CI 或验证能力变化 | 实际 workflow/script → CI/CD 说明 → 验收证据；不能只改文档就宣称自动化已启用 |

## 5. 每轮协同检查的最小流程

1. 固定审查提交，记录覆盖目录；历史材料与现行规范分开阅读。
2. 检查定义所属层次、平台、scope、状态、时间范围和权威源，避免把同名但不同对象强行合并。
3. 直接修复旧路径、错误枚举、职责冲突和已决定范围的漂移；需要新选择的内容登记稳定 OD-ID。
4. 更新相关映射和验收；为新出现的真实语义补设计场景，不把文档工作扩展成应用实现。
5. 检查内部文件/锚点、Feature/ADR/模块/验收引用，以及当前路由、operationId、Registry 名称。对拟议名称明确标注缺口。
6. 复核 diff、记录实际执行的检查与结果，按既有 PR 流程提交。审查结果放[概念一致性复核](../quality/documentation-consistency-review.md)，历史阶段审计保留原日期并指向当前结论。

新增平行说明前，先扩展已有定义入口。除历史记录、生成文档和必要示例外，不在多个目录复制整套字段或默认值。
