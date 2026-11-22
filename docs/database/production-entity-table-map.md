# Production Entity-to-Table Mapping Plan

**状态：Proposed logical mapping；不是已批准生产 Schema。**  
**依据：** schema-draft.sql、relational-constraints-draft.sql、device-sync-schema-draft.sql、ios-cache-schema.sql、Data Dictionary、ADR-0003/0008/0011/0014/0020/0023。

## 1. 目的

把领域实体映射到候选物理表，识别核心表、派生表、同步表和文件资源的边界。实际表名和列名只有进入编号 migration 并经审查后才成为权威结构。

## 2. 分类规则

- **Authoritative Core**：Mac SQLite 中唯一权威业务记录。
- **Operational Core**：幂等、Operation、Outbox/Inbox、审计等可靠执行基础设施。
- **Derived**：可重建的 FTS、Embedding、摘要缓存、索引和上下文投影；不包括已提交的 Summary MemoryItem 版本。
- **Device Cache**：iPhone 的最小缓存和待提交草稿，不是第二权威。
- **File Resource**：数据库只存 asset ID、相对路径、hash、许可和 scope；大文件独立存储。
- **External Runtime**：由 DSH/OS/Provider 管理，Core 只保存关联 ID、回执或最小必要产品记录。

## 3. Core domain mapping

| Domain | Logical entity | Existing draft table | Class | Mapping notes / gaps |
|---|---|---|---|---|
| Identity | Owner | owners | Authoritative Core | 根数据域 |
| Identity | Character | characters | Authoritative Core | 需 UNIQUE(owner_id, character_id) |
| Identity | Actor | actors | Authoritative Core | 需 UNIQUE(owner_id, actor_id)；Character Actor subtype mapping |
| Identity | CharacterActor | character_actors | Target v2 | 证明 actor_type=character 的关系 |
| Persona | PersonaVersion | persona_versions / persona_versions_v2 | Authoritative Core | v2 复合 FK；回滚创建新版本 |
| Conversation | Conversation | conversations / conversations_v2 | Authoritative Core | owner+character 复合 FK |
| Conversation | Turn | turns / turns_v2 | Authoritative Core | owner+character+conversation 复合 FK |
| Conversation | Message | messages / messages_v2 | Authoritative Core | actor 同 Owner；role/actor_type 领域校验 |
| Experience | Experience | experiences | Authoritative Core | 当前表 owner-scoped；需复合 parent key |
| Experience | Participant | experience_participants / _v2 | Authoritative Core | 需 owner+experience、owner+actor 复合 FK |
| Memory | MemoryItem | memory_items / memory_items_v2 | Authoritative Core | 当前表需 owner/character/subject 复合约束 |
| Memory | Evidence | memory_evidence | Authoritative Core metadata | Evidence 内容本体可在源记录/资源；最小引用 |
| Relationship | Relationship | relationships / relationships_v2 | Authoritative Core | 唯一键必须包含 owner/character/subject/scope |
| Relationship | RelationshipState | relationship_state | Authoritative Core | 维度唯一；版本化更新 |
| Relationship | RelationshipEvent | relationship_events / _v2 | Authoritative Core | 需 owner+relationship 复合 FK |
| Emotion | EmotionEvent/Projection | emotion_events | Authoritative Core event/history | 当前投影可派生；短期状态不得并入 Persona |
| Goal | Goal | goals | Authoritative Core | 与现实 Task/Operation 分离 |
| Commitment | Commitment | commitments / commitments_v2 | Authoritative Core | 双方接受/回执字段待核对 |
| Permission | Permission Grant | permissions | Authoritative Core | purpose/scope/version/recipient/expiry |
| Perception | Observation | perception_observations | Authoritative Core minimal metadata | 原始截图不默认落库；resource ref/expiry |
| Scheduler | ScheduledTask | scheduled_tasks | Operational Core | claim/lease/idempotency/expiry 字段需补齐 |
| Delivery | Delivery | deliveries | Operational Core | accepted/displayed/played/unknown 状态不可混淆 |
| Assets | AssetPackage | asset_packages | Authoritative metadata | package version 不可变；manifest/hash |
| Presentation | CharacterPresentation | character_presentations | Authoritative Core | generation/首帧 receipt/active flag 需完善 |
| Eventing | Outbox | event_outbox | Operational Core | 与领域写入同事务 |
| Eventing | Consumer Cursor | event_consumers | Operational Core | consumer + event 幂等；与 Sync cursor 区分 |
| Deletion | Tombstone | deletion_tombstones | Operational Core | scope、watermark、target version/retention 需完善 |

## 4. Infrastructure mapping gaps

| Logical entity | Candidate physical table | Current status | Required fields/constraints |
|---|---|---|---|
| IdempotencyRecord | idempotency_records_v2 | only relational draft | owner/principal/scope/key hash/payload hash/operation/result/status/expiry; unique scope |
| Operation | operations_v2 | only relational draft | operation state, request, result, error, expiry, progress |
| EventInbox | event_inbox / event_inbox_v2 | duplicated draft definitions | choose one canonical table; source instance + event ID + payload hash + processing lease |
| EventConsumerCursor | event_consumers | core draft | clarify consumer cursor vs per-pairing sync cursor |
| AuditRecord | TBD | no canonical table mapped | security-relevant decisions without private content |
| SyncConflict | sync_conflicts | device-sync draft | owner-scoped composite FKs and resolution history |
| Device / Installation / Pairing / Session | devices, installations, pairings, device_sessions; v2 variants | two generations of draft | select one versioned target; owner-scoped constraints |
| DeviceSyncCursor | device_sync_cursors / _v2 | device draft | per Pairing + server_instance_id + snapshot epoch |
| OfflineDraft / PendingCommand | iOS pending_drafts / pending_commands | client cache only | encrypted local storage, request identity, expected version |
| Derived Memory Index | FTS/Vector tables | optional | source version + tombstone watermark; rebuildable |
| MediaArtifact | file resource + metadata table TBD | partial | owner/character/scope/permission/retention/hash |
| AssetFile / Dependency / Outfit | TBD | logical dictionary only | package version, path, hash, dependency pin, license |

## 5. Explicit non-table storage

- DSH Agent Session / tool runtime state: DSH owns; Core stores references and product-visible receipts only.
- API Keys / refresh tokens / private keys: OS credential store/Keychain, not SQLite.
- Raw screenshot/audio: temporary scoped resource storage only when specifically authorized; no default persistent table.
- Live2D textures/models/audio/fonts: asset directory with immutable package version; DB stores metadata and references.
- iPhone pending drafts/cache: device-local encrypted store design remains a security decision; never treated as Mac-authoritative state.

## 6. Canonicalization rules

1. _v2 suffix is migration staging, not a permanent domain naming convention.
2. Do not keep both event_inbox and event_inbox_v2 as independent authorities after migration.
3. event_consumers and device_sync_cursors serve different purposes; one tracks local consumer processing, the other client synchronization progress.
4. Candidate tables must not be confused with committed domain state.
5. Every owner-scoped child must prove same Owner as Character/Actor through composite FK or tested transaction invariant.
6. Logical data dictionary additions do not automatically imply a table must exist; some concepts are projections or resource references.

## 7. Review exit criteria

For every logical entity, approve: physical table or explicit non-table decision, writer, primary/composite keys, FK/unique/check/index, transaction, version, sensitivity, retention, deletion, sync visibility, migration and negative fixtures.
