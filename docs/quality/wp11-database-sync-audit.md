# WP-11 Database & Sync Design Audit

**历史阶段记录：** 本文保留该工作包的审查基线；当前跨文档修正与未决状态见[概念一致性复核](documentation-consistency-review.md)及[OD队列](../implementation/open-decisions.md)。
**审计基线：** main at WP-10 merge; static review of core schema, relational reference SQL, device-sync schema, iOS cache schema, entity model, migration/retention policy and ADR-0008/0020/0023.  
**状态：** Proposed design findings; not a production data audit or migration execution.

## 1. Executive result

The repository currently contains three overlapping Mac-side schema drafts (core, device sync, relational v2 reference) and one iOS cache draft. They describe useful domain structures but are not one ordered, versioned migration path. The core draft contains 26 tables, device sync draft 8, relational reference 17 target tables and iOS cache 10. Some structures overlap by generation/name and some required logical entities have no canonical table mapping.

WP-11 adds a logical entity/table crosswalk, migration sequence plan, deletion propagation matrix and Mac/iPhone local sync protocol. These documents expose gaps; they do not silently convert draft SQL into production schema.

## 2. Static findings

| ID | Priority | Finding | Required closure |
|---|---|---|---|
| DB11-01 | P0 | Core schema and relational v2 reference are separate; composite Owner/Character/Actor FKs are not integrated into one migration chain | Approve baseline and numbered migrations; prove negative fixtures |
| DB11-02 | P0 | Device sync draft and relational v2 draft define separate generations of devices/installations/pairings/sessions/cursors | Select one canonical target model and migrate once |
| DB11-03 | P0 | event_inbox and event_inbox_v2 both exist as draft definitions with different processing/conflict fields | Select one canonical Inbox schema; define lease/retry/dead-letter |
| DB11-04 | P0 | Core event_consumers and device_sync_cursors represent different cursors but names/semantics are easy to conflate | Define per-consumer processing cursor separately from per-pairing sync cursor |
| DB11-05 | P0 | idempotency_records_v2 and operations_v2 exist only in reference SQL; no numbered production migration or retention decision | Integrate into operational migration stage and approve TTL/result semantics |
| DB11-06 | P0 | Base outbox lacks explicit owner/scope, schema version, payload hash and operation/correlation metadata in its current draft shape | Review event envelope persistence and multi-owner isolation before freeze |
| DB11-07 | P0 | deletion_tombstones draft has target/scope but no explicit monotonic watermark/consumer acknowledgements | Define owner-scoped sequence/watermark, consumer receipt and backup merge |
| DB11-08 | P0 | Pairing/installation draft does not consistently enforce same-owner and host/client platform-role constraints at DB level | Add composite FKs and controlled trigger/transaction tests |
| DB11-09 | P1 | iOS cache stores pending command/idempotency values in draft fields without an approved at-rest encryption/key lifecycle | Decide cache encryption and key destruction before private cache release |
| DB11-10 | P1 | Snapshot manifest/atomic cache generation are described in ADR but not mapped to a full cache schema | Add snapshot staging, generation, partition checksum and applied watermark metadata |
| DB11-11 | P1 | Offline draft schema has expected_generation but not a complete base entity version/scope/expiry model for all command classes | Separate text drafts from replayable commands; per-command offline eligibility |
| DB11-12 | P1 | Asset/Media metadata and reference-count lifecycle are incomplete in the physical table map | Decide metadata table vs filesystem manifest; garbage-collection rules |
| DB11-13 | P1 | Retention policy has no approved duration/default; backup and tombstone horizon depend on that decision | Approve retention classes and backup horizon |
| DB11-14 | P1 | Migration plan lacks a confirmed supported source schema version and minimum SQLite runtime | Define version support and reproducible upgrade matrix |
| DB11-15 | P1 | Restore/rollback procedure does not yet specify how latest tombstone watermark is obtained when the source Mac is unavailable | Define safe restore authority/escrow policy; isolate when unknown |

## 3. Important distinctions

- event_id is event identity; consumer_id + event_id is local processing dedupe; cursor is a stream position; snapshot_watermark is a snapshot boundary. They are not interchangeable.
- event_consumers is not device_sync_cursors.
- Event Inbox is not Event Outbox.
- idempotency key is client command identity; operation_id is async execution identity.
- Pairing revoke is an access-control change; it is not a deletion of Owner/Character data.
- Forget is a cognitive-use invalidation; deleting the source is a distinct data operation.
- A tombstone blocks stale reads/re-import; it does not itself prove every physical copy has been purged.
- iPhone pending_local is a proposal/draft; only Mac Core commit changes authoritative state.

## 4. Migration risks requiring explicit proof

1. Table rebuild may alter FK behavior, indexes, triggers, FTS and row IDs.
2. Data with missing/mismatched owner_id must be quarantined, not silently reassigned.
3. Two draft schema generations cannot be applied in arbitrary order.
4. WAL snapshot must include committed content; backup API behavior needs runtime tests.
5. Resource files and SQLite rows need staged migration and integrity receipts.
6. Restored DB may be older than tombstone/permission watermarks; must not expose stale records before reconciliation.
7. Old clients may hold cursors from a previous host_instance_id; require snapshot resync.
8. Offline clients may retain private cache until next reachable; disclose and enforce server-side revocation immediately.

## 5. WP-11 changes

- Added Production Entity-to-Table Mapping Plan.
- Added Production SQLite Migration Sequence Plan (M0001-M0009 are stage labels only, not assigned migration IDs).
- Added Data Correction/Forgetting/Deletion/Propagation Matrix.
- Added Mac ↔ iPhone Local Sync Protocol.
- Added DB/Sync acceptance scenarios and linked DEV-001.
- Updated database indexes, roadmap and open decisions.

## 6. Exit conditions for database design

WP-11 is ready for design review when every logical entity has a physical table or explicit non-table decision, one authoritative writer, complete ownership keys, transaction boundaries, version/idempotency, retention/deletion, sync visibility and tests. It is not ready for production migration until a single baseline schema and numbered migration sequence have been approved and exercised against supported upgrade sources.

## 7. Scope

Static documentation inspection only. No production DB exists in this audit context; no user data was migrated, no migration was executed against a production database, and no restore drill or iPhone cache encryption test is claimed.

## 8. 2026-11-24 基线复核

现有本机 Core 可顺序执行 `001.sql` 至 `007.sql`。新库达到 `user_version=7`，含 57 张应用表、28 个 trigger，`foreign_key_check` 无违规。四份共存草案与关系负向夹具也通过。生产实体映射、单一升级 baseline、backfill/rollback、Outbox/Inbox、幂等账本、Operation、Tombstone、水位和 Sync Cursor 仍按 OD-025/026/027 及矩阵逐项验证。iPhone 加密缓存、配对/撤销、旧设备重连和备份恢复尚需实际演练。[现场验证和顺序](documentation-consistency-review.md#7-2026-11-24-main-基线校准)
