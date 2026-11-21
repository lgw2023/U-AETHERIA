# Database Ownership & Transaction Contract

**状态：Proposed database engineering standard；生产 Schema 仍待编号 migrations。**

## 1. Authority

SQLite 是 macOS Companion Core 的业务权威存储。只有对应 Domain Service 可写入自己的权威表；其他模块通过窄接口、事务命令或 Outbox Event 协作。iPhone 只保存获准缓存和 pending_local 草稿。DSH 自己管理 Agent Session/Profile/Tool runtime 数据，Core 保存必要关联 ID 和产品侧操作记录。

## 2. Data ownership matrix

| 数据域 | 权威写入者 | 其他模块允许 | 禁止 |
|---|---|---|---|
| Owner/Character/Actor | Identity | 读取 Projection、提交身份命令 | 按显示名合并 |
| Conversation/Turn/Message | Conversation | Memory 消费已提交消息 | DSH 直接写 Core 表 |
| Experience/Evidence/Memory | Memory/Experience | 接收候选和引用 | 未验证候选直接入长期记忆 |
| Persona Version/Field Policy | Personality Core | 用户提交编辑命令；接收 Reflection Candidate | DSH/Memory/用户界面直接写 Persona 表 |
| Relationship | Relationship | 消费证据、提供投影 | 关系值控制权限/同意 |
| Emotion/Behavior | Emotion/Behavior | 消费事件和投影 | 将短期状态写成长期人格 |
| Goal/Commitment | Goal | Scheduler/Proactive 只读和触发候选 | Goal 直接执行工具 |
| Permission/Consent/Policy | 对应 Policy Core | 接收检查请求 | UI/模型自报授权 |
| 已接受 Observation | Core Observation 服务 | Perception Provider 提供受控摘要/引用 | Provider 直写 Core 表；原始媒体进入通用 Event Bus |
| Proactive Decision/Delivery | Proactive/Delivery | 消费 Trigger、返回实际回执 | 生成候选即视为已送达 |
| Asset Package/Manifest | Asset Manager | Renderer 读取已验证资源 | Renderer 任意加载路径 |
| Active Presentation Binding | Presentation/Core | Renderer 返回 receipt | Renderer 回执改写角色认知 |
| Pairing/服务端同步进度 | Pairing/Sync Core | Client 原子应用本地缓存/cursor并报告进度 | iPhone 写 Mac 权威表 |
| Operation/Idempotency/Outbox | Core Infrastructure | Domain Service 请求登记 | 业务模块自行绕开幂等/事务 |

## 3. Transaction boundaries

以下组合必须在同一 SQLite transaction 中提交：
- 领域状态变化 + 对应 domain event Outbox；
- idempotency ledger 受理记录 + operation/resource 创建；
- event inbox 消费标记 + 领域状态更新（同库同事务时）；
- 客户端本地缓存事件应用 + cursor 前进；
- tombstone/permission watermark + 需要立即失效的权威状态标记。

跨进程、Provider、Renderer、DSH 和 iPhone 操作不能包进 SQLite transaction；使用 Operation/Saga 状态、Outbox/Inbox、稳定 ID、超时、对账和补偿步骤管理。

## 4. Referential integrity

- 角色私有实体必须有 owner_id 与 character_id。
- 复合外键证明 owner_id + character_id/actor_id 属于同一 Owner。
- 子表不能只凭单一 character_id FK 就宣称隔离完整。
- SQLite 每条连接启用 foreign_keys；负向测试覆盖跨 Owner/Character/Actor。
- 不可由 FK 表达的 actor_type、平台角色、scope、状态机约束使用受控事务/触发器，并有负向测试。
- 数据迁移不得静默修正 owner_id；异常行进入 quarantine report。

## 5. Versioning and history

用户可见的认知对象（Persona、Memory、Relationship、Consent/Permission 等）按各自版本语义管理。版本号在对应实体/Owner scope 内单调递增；回滚创建新版本，不删除审计历史。事件时间与记录时间分离；事实时间有效区间不得用 updated_at 替代。

## 6. Derived data

FTS、Embedding、摘要缓存、thumbnail、Context Snapshot 和 iPhone cache 均为派生/缓存数据，必须记录来源版本、scope、expiry 和删除水位。已提交 Summary MemoryItem 是权威认知版本，不能与摘要缓存混为一类；重新总结按 Memory 新版本提交。派生数据不得成为唯一事实副本。重建前先应用 tombstone/permission watermark。

## 7. Deletion and retention

Correct、Forget、Delete Source、Full Delete、Archive、Pairing Revoke、Asset Uninstall 是不同命令。删除流程必须定义目标范围、派生依赖、备份/缓存水位、第三方 Provider 边界、操作回执和保留例外。实际期限在 Retention Policy 批准前不写死。

## 8. Migration gates

生产 migration 必须有编号、checksum、from/to version、备份/恢复、兼容窗口、回填/隔离、索引/触发器重建、foreign_key_check、integrity_check、业务负向测试和恢复演练。Schema Draft/relational constraint draft 不是生产 migration。

## 9. Freeze checklist

每个实体须明确：Owner、primary key、composite key/FK、unique/check/index、sensitivity、source/provenance、version、retention、delete semantics、writer、readers、transaction boundary、derived refs、sync policy 和 test fixtures。
