# 数据库完整性与多设备扩展

当前 schema-draft.sql 是逻辑草案；device-sync-schema-draft.sql 是设备配对扩展草案。两者尚未合并成可直接发布的迁移。

## 必须修复的完整性问题

1. characters 应提供 UNIQUE(owner_id, character_id)，子表使用复合外键，防止 owner_id 与 character_id 分别有效但归属不一致。
2. actors 应提供 UNIQUE(owner_id, actor_id)，引用 Actor 的表必须约束同一 Owner。
3. conversations、turns、messages 的 owner/character 归属应通过复合键或 Repository 事务校验，避免跨角色串线。
4. relationships 应将 owner_id 纳入唯一约束，并验证 subject_actor 属于同一 Owner。
5. 所有版本化实体应定义单调版本、expected_version 和更新事务。
6. event_inbox 的 event_id 相同但 payload_hash 不同必须登记冲突，不能覆盖首条事实。
7. pairing 只能关联同一 Owner 下的 host/client installation；当前草案需要增加 owner 复合约束。
8. device cursor 不能代替 event_id；游标重置必须可检测并触发全量快照/重同步。
9. 删除 tombstone 的作用域和保留期限需要与 ADR-0011 的遗忘、删除语义一致。

## 迁移策略

在编号迁移中通过 SQLite table rebuild 添加复合外键。每次迁移前备份；迁移后运行 PRAGMA foreign_key_check、完整性检查、跨 Owner/Character 负向测试和恢复测试。不得直接将本草案复制为生产 migration。

## 索引

根据真实查询计划添加索引。首轮候选包括 owner_id + character_id + status 的记忆索引、pairing 状态/过期时间、待处理 inbound request、未确认 cursor 及 outbox 时间。不要仅凭字段数量创建大量索引。
