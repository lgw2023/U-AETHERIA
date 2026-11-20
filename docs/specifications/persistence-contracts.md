# 持久化、幂等与关系完整性契约

**状态：Proposed。** 本文补充 ADR-0003、ADR-0014 和数据库草案之间的落地映射，不是生产 migration。

## 1. 幂等记录模型

当前 API 约定所有非幂等写入携带 Idempotency-Key；现有 SQL 草案有局部 request ID 唯一约束。关系约束草案现已新增 `idempotency_records_v2` 与 `operations_v2`，但它们仍是设计表，不是编号生产 migration。

| 字段 | 语义 |
|---|---|
| idempotency_record_id | 内部主键 |
| owner_id | 认证上下文中的 Owner |
| principal_id | 发起请求的已认证主体 |
| operation_scope | 操作类别/路由范围 |
| idempotency_key_hash | 幂等键的安全摘要，不记录日志明文 |
| request_payload_hash | 规范化请求负载摘要 |
| character_id | 可空；若操作绑定角色则验证归属 |
| operation_id | 异步操作标识，可空 |
| result_resource_type / result_resource_id | 已提交结果引用，可空 |
| status | accepted / running / completed / failed / unknown |
| created_at / updated_at / expires_at | 生命周期 |
| response_snapshot_ref | 必要时引用可重放响应，不保存不必要敏感内容 |

建议唯一范围为 owner + principal + operation_scope + idempotency_key_hash。具体是否纳入 character_id，由操作跨角色语义决定；不能简单把同一 Key 在不同角色间共享。

## 2. 请求处理事务

1. 认证并从服务端上下文解析 owner/principal/device；忽略客户端伪造的 owner_id。
2. 规范化请求并计算 payload hash。
3. 在事务中查找幂等记录。
4. 不存在：创建记录并受理操作；业务变更与 Outbox 在同一事务提交。
5. 已存在且 hash 相同：返回原 operation/turn 状态或结果，不重复执行。
6. 已存在但 hash 不同：返回 409 idempotency_conflict，并记录安全诊断。
7. 对外部副作用先创建稳定 operation ID；执行后记录回执。Unknown 状态只允许查询和人工/规则对账，不自动重做副作用。

响应快照必须避免保存凭据、原始屏幕内容或不必要的私密正文。账本保留期限、压缩和清理周期需在保留策略评审后确定。

## 3. 事件幂等与冲突

Event Inbox 以 source_instance_id + event_id 唯一。保存 canonical payload hash。重复 ID、相同 hash 是重放；重复 ID、不同 hash 是冲突，保留首条有效事件并将冲突隔离。事件消费标记与领域状态更新必须在同一事务提交。

## 4. Owner/Character/Actor 完整性

现有 `relational-constraints-draft.sql` 已提出 characters/actors 复合唯一键、memory_items/relationships 复合外键和 event_inbox_v2 示例，并新增了幂等/operation 草案表，但尚未覆盖全部核心表，也不是生产 migration。

生产迁移应至少保证：
- 每个角色私有实体的 owner_id 与 character_id 指向同一 Owner。
- 每个 subject_actor_id 属于同一 Owner。
- Conversation、Turn、Message 的角色和 Owner 归属可由复合键或等价强约束验证。
- Character Actor 与 Character 一对一关联规则明确。
- Pairing、Host Installation、Client Installation 属于同一 Owner。
- 关系唯一键包含 owner_id、character_id、subject_actor_id、scope_id。
- 删除/遗忘水位不能被旧缓存或备份覆盖。

仅靠 Repository 代码校验不足以替代数据库约束；若 SQLite 外键结构限制，需要在事务边界和负向集成测试中补足。

## 5. 迁移要求

SQLite table rebuild 前创建一致性备份；复制数据时对跨 Owner/Character/Actor 记录进行 quarantine，不自动修正归属。迁移后执行 PRAGMA foreign_key_check、唯一约束检查、跨角色/跨 Owner 负向测试、幂等重放测试和备份恢复演练。失败时保留旧库，不在原库上继续尝试。

## 6. 必须验证的边界

- 同 Key 同 payload 并发提交。
- 同 Key 不同 payload 并发提交。
- Core 在写入后、响应前崩溃。
- Outbox 发布前崩溃。
- 外部工具执行后回执丢失。
- Idempotency 记录过期后迟到重试。
- 角色删除与异步操作并发。
- Pairing 撤销与请求并发。

## 7. 退出条件

API、数据库和测试 fixtures 对幂等范围、payload hash、Unknown 语义和账本保留期达成一致；迁移后所有跨 Owner/Character/Actor 负向测试通过。最终字段以实际 SQLite migration 和 OpenAPI/Schema 为准。
