# 事件目录（Event Catalog）

**状态：Proposed。** 本目录是事件语义注册表；具体 JSON 字段以 `docs/protocols/event-envelope.schema.json` 和各事件 payload schema 为准。新增事件前须检查是否可复用现有事件。

## 1. 通用规则

每个事件必须符合 `docs/protocols/event-envelope.schema.json`：包含稳定 `event_id`、`event_type`、`schema_version`、`occurred_at`、`received_at`、`source`、`payload` 和 `payload_hash`。`owner_id`、`character_id`、`actor_id`、`turn_id` 按事件类型的 payload/注册表 scope 条件要求。不得将 cursor 当作事件 ID。

- 事件由领域唯一写入者产生；消费者不能伪造其他领域的事实。
- 事件与业务状态、Outbox 在同一 SQLite 事务提交。
- 消费者按 `event_id + consumer_id` 幂等；相同 ID 不同 payload hash 是协议冲突。
- 事件 schema 采用向前兼容的可选字段策略；语义破坏性变化提升主版本或新增事件类型。
- 原始感知数据不进入通用事件广播；事件只携带经授权的最小摘要或受控资源引用。
- 消费失败进入有限重试和 dead-letter 记录；副作用结果 Unknown 时先对账。

## 2. 事件分类

| 事件类型 | 生产者 | 主要消费者 | 语义/约束 |
|---|---|---|---|
| `identity.character.created` | Identity | UI、Memory | 新角色建立稳定 ID |
| `identity.character.updated` | Identity | UI、Sync | 资料更新，不改变角色身份 |
| `dialogue.turn.accepted` | Conversation/Core | DSH Adapter、UI | 回合已受理，不代表完成 |
| `dialogue.message.committed` | Conversation | Memory、Sync | 已提交消息 |
| `dialogue.turn.interrupted` | Conversation | UI、Scheduler | 生成中断；工具状态独立 |
| `agent.tool.status_changed` | DSH Adapter | Conversation、UI | 工具状态来自 DSH 回执 |
| `memory.candidate.created` | Memory pipeline | Validation | 候选不等于已保存记忆 |
| `memory.item.committed` | Memory | Retrieval、Sync | 通过验证的记忆版本 |
| `memory.item.corrected` | Memory | Retrieval、UI | 纠正并使依赖项重评估 |
| `memory.item.forgotten` | Memory/Permission | Retrieval、Backup、Sync | 增加删除水位，阻止旧数据复活 |
| `personality.evolution.proposed` | Reflection | Personality | 带证据的人格候选 |
| `personality.version.committed` | Personality | Context、UI | 新人格版本已提交 |
| `relationship.state.changed` | Relationship | Context、UI | 关系变化有来源且幂等 |
| `emotion.state.updated` | Emotion | Proactive、Avatar | 短期状态，不自动成为人格事实 |
| `goal.state.changed` | Goal | Scheduler、UI | 目标生命周期变化 |
| `perception.observation.created` | Perception | Policy、Proactive | 带权限版本、来源和过期时间 |
| `permission.grant_changed` | Permission | Perception、DSH、Delivery | 权限版本递增，迟到结果失效 |
| `proactive.decision.created` | Proactive | Delivery、Diagnostics | 必须记录 send/suppress 原因 |
| `proactive.delivery.completed` | Delivery | Conversation、Analytics-local | 真实送达回执，不等于用户已读 |
| `avatar.presentation.requested` | Core/Asset | Renderer | 语义表现命令 |
| `avatar.presentation.receipt` | Renderer | Core、UI | generation、状态、错误码 |
| `device.pairing.activated` | Pairing | Sync、Audit | Mac 端显式批准后生效 |
| `device.pairing.revoked` | Pairing | API、Sync、Client | 后续请求立即拒绝 |
| `sync.cursor.advanced` | Sync | Client | 缓存事务成功后推进 |
| `asset.package.installed` | Asset Manager | Avatar、UI | 校验通过并安装完成 |

以上名称为提议注册名，正式实现前须与现有代码和 Schema 对齐。

## 3. 机器可读注册表

[\`event-registry.json\`](../protocols/event-registry.json) 是本目录事件名称、生产者、消费者、敏感级别、scope 和回放策略的机器可读提案。注册表当前的 payload_schema_ref 为 null，代表事件专属 payload schema 尚未冻结；不得将 envelope schema 当作所有事件 payload 的完整定义。事件命名批准后，注册表应成为唯一事件名称清单。

## 4. 事件消费登记

实现时建立 machine-readable registry，字段至少包括：
- event_type / schema_version
- producer_service / authoritative_owner
- payload_schema_ref
- sensitivity / visibility_scope
- retention_class
- idempotency_key
- ordering_key
- consumers
- retry_policy / dead_letter_policy
- replay_allowed
- permission_requirements

## 5. 禁止的隐式副作用

- 任务完成事件不能直接增加好感或信任。
- Avatar 播放回执不能修改人格或关系。
- DSH assistant 输出不能自动触发无界主动对话。
- 记忆检索不能直接提交人格变化。
- 权限被查看或提示被关闭不等于授权。
- APNs/系统通知受理不等于用户已读。
- 重放事件不得重复执行工具、发送通知或生成关系结算。

## 6. 验收

每个事件至少有 schema validation、重复投递、乱序、未知版本、同 ID 不同 payload、消费者崩溃和权限撤回测试。事件注册表与 JSON Schema 的一致性应进入 CI。

## 7. 跨模块事件成熟度与回执语义

当前 `event-registry.json` 的 registry_version 为 `0.1.0-draft`，所有已登记事件的 `payload_schema_status` 均为 `proposed`。因此：
- 事件名称可用于设计讨论和追踪，不应作为已冻结的外部兼容承诺。
- 每个事件的 producer/consumer/scope/sensitivity/replay policy 需要领域 Owner 审核。
- payload schema 必须定义 required fields、版本兼容、敏感字段和保留策略。
- Event Envelope 的合法性不代表业务 payload 的语义已批准。

### Event 与 Receipt 的语义区别

| 事实 | 代表什么 | 不代表什么 |
|---|---|---|
| dialogue.message.committed | 消息已由 Conversation Core 提交 | Avatar 已显示、音频已播放 |
| avatar.presentation.requested | Core 已请求表现 | Renderer 已接受或显示 |
| avatar.presentation.receipt | Renderer 报告实际状态 | 用户已注意或理解 |
| proactive.decision.created | 已有投递/抑制决策 | 内容已显示 |
| proactive.delivery.completed | Delivery 按当前定义完成其投递动作 | 用户已读/已回复 |
| device.pairing.revoked | Host 侧 Pairing 已撤销 | 离线 iPhone 缓存已立即清理 |
| sync.cursor.advanced | 客户端已原子应用事件并推进 cursor | 所有设备都已同步 |
| memory.item.forgotten | Tombstone/遗忘状态已提交 | 所有派生索引和离线缓存已清理完成 |

需要跨多个消费者完成的清理/同步流程，应通过 Operation 和分阶段 Receipt 表达，不能只依赖一个领域事件名称。

