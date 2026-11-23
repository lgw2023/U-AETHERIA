# Production SQLite Migration Sequence Plan

**状态：Proposed migration roadmap；不包含可直接执行的生产 migration。**  
**依据：** ADR-0008、ADR-0011、ADR-0014、ADR-0023；Migration Policy、Schema Draft、Relational Integrity Draft。

## 1. 基线与约束

当前 schema-draft.sql、device-sync-schema-draft.sql 和 relational-constraints-draft.sql 是多个设计草案，不能简单按文件顺序执行成生产库。必须先确定唯一 baseline schema version、SQLite 最低版本、FTS5 能力、WAL/backup API 行为和支持的升级来源。

本计划只定义迁移顺序与门槛。具体编号、SQL、checksum 和 supported_from_version 在每份 migration 独立评审后创建。

## 2. 建议迁移阶段

| Stage | Migration scope | Main changes | Required validation |
|---|---|---|---|
| M0001 | Core baseline | owners, characters, actors, conversations, turns, messages | 基本 FK、唯一键、角色隔离 |
| M0002 | Cognition | persona_versions, experiences/participants, memory/evidence, relationships/events, emotion, goals, commitments | Owner/Character/Actor 复合关系、来源幂等 |
| M0003 | Policy & perception | permissions, perception_observations, tombstones | scope/version/expiry、撤权迟到写入 |
| M0004 | Operations | scheduled_tasks, deliveries, operations, idempotency_records | claim/lease、幂等并发、Unknown |
| M0005 | Event reliability | event_outbox, event_inbox, consumer cursors | 同事务 Outbox、Inbox 去重、hash 冲突 |
| M0006 | Assets & presentation | asset_packages, asset_files metadata, character_presentations, dependencies | package immutability、hash、binding generation |
| M0007 | Pairing & sync | devices, installations, pairings, sessions, sync cursors, conflicts | 同 Owner、平台角色、撤销、Host instance |
| M0008 | Derived indexes | FTS/Embedding metadata and rebuild state | tombstone watermark、重建/回滚 |
| M0009 | Retention & audit | audit records, retention metadata, cleanup jobs | 最小审计、保留/删除策略、清理 receipts |

M0001-M0009 是建议阶段，不是已分配的正式 migration 编号。可按领域拆分或合并，但不能改变依赖顺序而缺少审查。

## 3. Table rebuild and data backfill

SQLite 需要通过 replacement table 重建添加复合外键时：
1. 检查 SQLite 版本、foreign_keys 和现有 schema。
2. 创建一致性备份，记录 checksum 和 tombstone/permission watermark。
3. 在副本中建立 replacement tables，明确列映射，不使用 SELECT *。
4. 逐行验证 Owner/Character/Actor 归属；不匹配行写 quarantine report，不自动修正 owner_id。
5. 转换数据并保留 source IDs、version、valid time、created/updated 时间和 evidence refs。
6. 重建索引、触发器、FTS/派生结构。
7. 执行 foreign_key_check、integrity_check、row count、关键聚合 checksum 和业务负向测试。
8. 验证 Outbox/Inbox、Idempotency、Operation、tombstone 和 permission watermark。
9. 仅在全部验证通过后原子切换；保留旧快照直到恢复演练完成。

## 4. Migration transaction policy

- 单个本地 schema migration 尽量使用 SQLite transaction；需明确 PRAGMA/DDL 的事务行为。
- 不把文件系统大资源搬迁、Provider 调用、DSH 操作或 iPhone 网络同步包在 SQLite 事务内。
- DB schema 和资源文件采用 staged migration：先复制/校验文件，再提交引用切换；失败清理 staged 文件，不删除旧引用。
- 需要长时间回填时使用可恢复 checkpoint/operation，记录已处理范围和 checksum。
- 每次迁移必须可安全重复检查；不得假设所有 DDL 都能简单重跑。

## 5. Compatibility and rollback

应用版本与 DB schema version 独立。升级前检查最低可支持 schema；旧 App 不能连接不兼容的新 Schema。若新版本已写入旧版本不理解的数据，禁止简单降级二进制并继续写入。优先 forward repair；只有经过兼容性验证的快照才可用于回滚。

恢复快照时，先合并当前可获得的 deletion tombstone 和 permission revocation watermark，再开放角色/检索/主动行为。不能保证水位时进入隔离恢复状态。

## 6. Migration test matrix

每个 migration 必须覆盖：
- 空库安装；
- 每个声明支持来源版本升级；
- 重复执行/重复启动；
- 写入中断、磁盘满、进程崩溃；
- 外键/唯一约束负向测试；
- 孤儿/跨 Owner 数据 quarantine；
- FTS/向量索引重建；
- tombstone/撤权水位保留；
- 资源文件缺失/哈希不符；
- 备份恢复与前向修复；
- 老客户端兼容窗口；
- 迁移耗时和临时磁盘空间。

## 7. Production migration artifact template

每份 migration 至少提交：编号、from/to schema、checksum、关联 ADR、SQL、backfill script、quarantine report schema、index/trigger plan、backup/restore instructions、compatibility window、automated fixtures、failure injection result 和 restore evidence。

## 本机 D7 运行库证据

M1.2 的 `005.sql` 延续本机 001–004 运行库迁移链，用一个原地事务从 v4 升到 v5，回填现有角色空白人格 v1。检查覆盖同文件、旧行逐表相等、跨角色外键、故障事务回滚和重启。生产迁移的发布兼容、备份水位合并以及前向修复验证沿用本计划。[v5 实测](../implementation/m12-personality-growth.md#迁移与回滚)

M1.3 的 `006.sql` 在单个事务内原地升到 v6。原有权威表保留行和 ID；新增关系、情绪及精确证据引用。注入失败后逐表比较 v5 原行，并检查数据库文件和版本号。[迁移证据](../implementation/m13-relationship-emotion.md#sqlite-与平台验证)
