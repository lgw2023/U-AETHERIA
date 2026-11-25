# 核心实体关系完整性矩阵

**状态：Proposed target model。** 本文件描述应由数据库强制成立的关系，不声称现有 draft schema 已全部实现。参考：ADR-0003、ADR-0014、ADR-0023。

## 1. 关系约束矩阵

| 子实体 | 必须约束的父实体 | 目标唯一键/外键 | 当前覆盖状态 |
|---|---|---|---|
| Characters | Owners | characters(owner_id) → owners | 基础 Schema 已有 |
| Actors | Owners | actors(owner_id) → owners | 基础 Schema 已有 |
| Character Actor | Actors + Characters | character_actors(owner_id, actor_id/character_id) | 草案表已提出；actor_type 需事务/触发器验证 |
| Persona Versions | Characters | (owner_id, character_id) → Characters | v2 目标表已提出 |
| Conversations | Characters | (owner_id, character_id) → Characters | v2 目标表已提出 |
| Turns | Conversations | (owner_id, character_id, conversation_id) → Conversations | v2 目标表已提出 |
| Messages | Turns + Actors | (owner_id, character_id, turn_id) 与 (owner_id, actor_id) | v2 目标表已提出 |
| Memories | Characters + optional Subject Actor | (owner_id, character_id), (owner_id, subject_actor_id) | v2 目标表已提出 |
| Experiences | Characters/Owner | Owner-scoped experience key | 基础表需补齐复合引用 |
| Experience Participants | Experiences + Actors | (owner_id, experience_id), (owner_id, actor_id) | v2 目标表已提出 |
| Relationships | Characters + Subject Actors | (owner_id, character_id), (owner_id, subject_actor_id) | v2 目标表已提出 |
| Relationship Events | Relationships | (owner_id, relationship_id) | v2 目标表已提出 |
| Commitments | Characters + Made-by Actor | (owner_id, character_id), (owner_id, made_by_actor_id) | v2 目标表已提出 |
| Idempotency Records | Owners + optional Character | owner_id, (owner_id, character_id) | v2 目标表已提出 |
| Operations | Owners + optional Character | owner_id, (owner_id, character_id) | v2 目标表已提出 |
| Devices | Owners | (owner_id, device_id) | Device sync draft 已有 |
| Installations | Devices | (owner_id, device_id) | installations_v2 已提出 |
| Pairings | Host + Client Installations | (owner_id, installation_id) 两端均匹配 | pairings_v2 已提出 |
| Device Sessions | Pairings | (owner_id, pairing_id) | v2 目标表已提出 |
| Sync Cursors | Pairings | (owner_id, pairing_id) | v2 目标表已提出 |

## 2. 不能仅靠普通外键表达的约束

- Character Actor 必须引用 actor_type='character' 的 Actor；SQLite CHECK 不可跨表查询。可用受控触发器或事务服务实现，并配负向测试。
- Message.role 与 Actor.actor_type 的语义映射需要领域层验证；不能仅凭外键保证 user/assistant/tool 对应主体正确。
- Pairing 的 host installation 必须属于 macOS，client installation 必须属于 iOS；需要触发器或事务层校验。
- Pairing 两端不能是同一 installation；增加 CHECK(host_installation_id <> client_installation_id)。
- 一个 Pairing 不能在撤销后复活；状态机和审计记录必须约束。
- relationship subject 必须是允许建立关系的 Actor 类型；范围由 ADR-0014 定义。
- visibility_scope 和 permission_version 必须由授权服务校验，不可由外键替代。

## 3. SQL Migration 实施顺序

1. 预检重复数据、跨 Owner 引用和孤儿记录；输出只读审计报告。
2. 创建一致性备份，确认可恢复。
3. 创建 Parent composite unique indexes。
4. 建立 replacement tables（_v2），并显式列出所有列，不使用 SELECT *。
5. 仅复制归属验证通过的数据；不自动改写 owner_id。异常行写入 quarantine report。
6. 在同一迁移窗口内重建索引、触发器和 FTS/派生索引。
7. 执行 PRAGMA foreign_key_check、PRAGMA integrity_check 和业务负向测试。
8. 验证 tombstone、permission watermark、Outbox 和 idempotency 记录。
9. 通过后原子切换表名；失败则恢复备份，不在原库上尝试修补。
10. 记录 migration checksum、耗时、行数、隔离数和恢复结果。

## 4. 必须存在的负向测试

- Owner A 的 character_id 与 Owner B 的 owner_id 组合插入失败。
- Owner A 的 Actor 被 Owner B 的 Memory/Message/Relationship 引用失败。
- Conversation A 的 Turn 被 Character B 引用失败。
- Turn A 的 Message 指向其他 Character 的 Actor 失败。
- Host/Client installation 属于不同 Owner 的 Pairing 失败。
- iOS installation 作为 Host 或 macOS installation 作为 Client 失败。
- 同一 Pairing 绑定相同 installation 失败。
- 重复 relationship event idempotency key 失败或作为重放返回原结果。
- tombstone 之后导入旧备份不能恢复实体。
- permission_version 过期的感知结果不能提交。

## 5. 当前实现状态

`relational-constraints-draft.sql` 中的 _v2 表仅为目标结构样例；尚未形成编号 migration，也未证明历史数据可迁移。本地契约检查 除草案 SQL/foreign_key_check 外，还调用 `scripts/validate_sqlite_contracts.py` 检查选定的跨 Owner 引用和配对负向样例；它未覆盖本矩阵全部约束、历史升级和恢复场景。测试脚本存在或本轮文档修改不代表这些目标已经取得完整执行证据。


## 物理表映射与迁移阶段

逻辑实体到现有草案表/目标表的映射见 [Production Entity-to-Table Mapping Plan](production-entity-table-map.md)。建议迁移依赖顺序见 [Production SQLite Migration Sequence Plan](migration-sequence-plan.md)。这些文档仍是 Proposed，不代表编号 migration 已生成。
