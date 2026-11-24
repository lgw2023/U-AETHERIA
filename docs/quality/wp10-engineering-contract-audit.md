# WP-10 Engineering Contract Audit

**Audit date:** 2026-11-20  
**Baseline:** `main` at WP-09 merge, with static inspection of OpenAPI, Command/Event Registries, payload schemas, SQLite drafts, Security and Operations documents.  
**Status:** Historical WP-10 inspection with later updates; current cross-document reconciliation is in [Documentation Consistency Review](documentation-consistency-review.md). Not a production implementation audit.

## 1. Executive result

At the historical WP-10 baseline, the repository had a draft contract surface: OpenAPI 3.1 routes, command/event envelopes, 9 registered IPC commands, 27 registered domain events, payload schema definitions, 26 core SQL draft tables and 17 relational-constraint reference tables. The static check confirms every current command/event registry payload JSON Pointer resolves to an existing `$defs` entry.

This is a meaningful documentation baseline, but it is not yet a frozen engineering contract. The main blockers are semantic approval, full schema precision, transaction/ownership constraints in the canonical DB migration path, transport/security decisions and reproducible cross-client fixtures.

## 2. Verified static facts

| Area | Verified fact | Interpretation |
|---|---|---|
| OpenAPI | 35 operations across 30 path entries; all have unique operationId values after WP-10 update | Every declared operation is named; this does not mean all product actions have routes. Per-operation coverage/quality remains under review |
| Commands | 9 command registry entries | Registry is 0.1.0-draft |
| Command payload refs | All 9 refs resolve to existing JSON Schema definitions | Structural reference check only; payload semantics remain Proposed |
| Events | 27 event registry entries | Registry is 0.1.0-draft |
| Event payload refs | All 27 refs resolve to existing JSON Schema definitions | Structural reference check only; producer/scope/replay semantics remain Proposed |
| Command envelope | Required fields: schema_version, request_id, command_type, source, requested_at, payload | Need align expiry/correlation/principal requirements by command class |
| Event envelope | Required fields include payload_hash, event_id, occurred_at and received_at | Current envelope includes payload_hash; older CA-002 statement is superseded |
| Core SQL draft | 26 CREATE TABLE statements | Draft schema is not numbered production migrations |
| Relational reference SQL | 17 CREATE TABLE statements | Includes target _v2 structures; not automatically applied to core schema |
| DB ownership | README requires composite ownership checks | Some constraints live only in separate reference SQL and need migration integration |
| API idempotency | All 13 current mutating operations now declare Idempotency-Key | Per-operation scope, retention, result snapshot strategy and production ledger migration remain Proposed |
| Sync | Pairing/cursor/snapshot semantics documented | Cache encryption, lost-device and cursor recovery details still require validation |
| Operations | Backup, restore, upgrade, rollback and diagnostics docs exist | Measured RPO/RTO and restore/rollback drills not evidenced |

## 3. Current findings

| ID | Priority | Finding | Required closure |
|---|---|---|---|
| WP10-API-01 | P0 | OpenAPI now has unique operationId for all 35 operations, but some payloads/responses remain broad or generic | Freeze schemas and examples for every P0 operation |
| WP10-API-02 | P0 | All 13 write operations declare Idempotency-Key and have a proposed scope matrix; retention, replay response snapshots and production ledger migration are not frozen | Approve scopes/TTL/result mapping and add production ledger migration |
| WP10-API-03 | P1 | Pagination/cursor maximums, stable sort and expiry are not consistently specified per list endpoint | Define endpoint-specific pagination contract |
| WP10-IPC-01 | P0 | Command registry and payload refs exist, but IPC transport and sender identity mechanism remain open | Complete Spike A and ADR decision before production IPC |
| WP10-IPC-02 | P1 | Command envelope required fields do not globally require expires_at, correlation_id, permission_version or generation | Define conditional required-field profiles by command type |
| WP10-EVT-01 | P0 | 27 events have payload schema refs, but all are Proposed and registry semantics/retention/replay are not approved | Domain-owner review and freeze each event |
| WP10-EVT-02 | P1 | Event Catalog and historical protocol README contain older draft names | Preserve historical examples as explicitly legacy; canonical registry is sole current proposal |
| WP10-DB-01 | P0 | Composite Owner/Character/Actor constraints are in a separate reference SQL, not yet a numbered production migration path | Integrate into migration sequence and prove negative fixtures |
| WP10-DB-02 | P0 | Core schema draft and relational _v2 reference SQL do not constitute one executable upgrade path | Define baseline schema version and sequential migration plan |
| WP10-DB-03 | P1 | Data dictionary includes logical entities added after base schema; exact table mapping remains TBD | Entity-to-table mapping review before production migration |
| WP10-SEC-01 | P0 | TLS host identity, key agreement, token rotation, lost-device wipe and encrypted iPhone cache remain open | Security ADR/Spike and threat review |
| WP10-OPS-01 | P1 | Backup/restore and upgrade/rollback processes are documented but no measured drill evidence exists | Define RPO/RTO targets and execute restore drills before release |
| WP10-OPS-02 | P1 | Log retention and diagnostic export boundaries are described, but exact retention/default sizes remain undecided | Approve retention classes and configurable limits |

## 4. Previous audit finding status

- CA-002 from the older audit claimed that Event Envelope lacked payload_hash. Current `event-envelope.schema.json` requires payload_hash; mark CA-002 superseded/resolved at schema level. The conditional scope requirements still need event-specific approval.
- CA-001 remains a naming-governance issue, but the protocol README now identifies its older list as historical/non-stable. Keep the Event Registry as the sole canonical proposed name list.
- CA-004 remains open: API semantics specify idempotency, and the relational SQL proposes idempotency_records_v2, and a per-operation idempotency matrix now exists, but its semantics and the production migration remain unapproved.
- CA-005 remains open: composite constraints exist as target reference SQL and negative test plans, but are not integrated into numbered production migrations.
- CA-003 remains open until every operation's schemas and responses are inspected and frozen.
- CA-009 remains open pending IPC transport and process identity Spike.

## 5. Contract ownership rule

| Contract | Canonical authority | Supporting documents |
|---|---|---|
| Product behavior/priority | Feature Catalog + Feature Spec | E2E scenarios, UI flows |
| Architecture choices | ADR | Architecture maps and standards |
| HTTP routes/schemas | OpenAPI | API standards, client compatibility |
| IPC command names/payloads | Command Registry + payload JSON Schema | IPC contract standard |
| Domain event names/payloads | Event Registry + payload JSON Schema | Event Catalog |
| Production DB structure | Numbered SQL migrations | Data dictionary/entity model |
| Security policy | ADR + threat model + permission contract | Pairing threat model |
| Operational procedures | Operations runbooks | Readiness matrix |

A secondary document may explain semantics but must not create a competing field definition or endpoint.

## 6. Recommended closure order

1. Founder resolves semantic blockers that change data shape: Core Persona auto-evolution default, consent taxonomy, memory deletion/retention scope and GROW-001 priority. Voice is already P1 Proposed; it must not be silently promoted by architecture examples.
2. Freeze principal/permission model and device key lifecycle.
3. Complete IPC transport/process identity Spike.
4. Approve canonical event names, conditional envelope fields and event payloads.
5. Audit every P0 OpenAPI operation for exact schemas, error responses, idempotency and pagination.
6. Integrate composite keys, idempotency ledger, operations, outbox/inbox and tombstone watermarks into a sequential migration plan.
7. Define portable export/import format and sync/cache schema.
8. Approve backup encryption, retention classes, RPO/RTO and recovery drills.

## 7. Scope and limitations

This is a static documentation inspection. It does not prove a deployed API, actual SQLite production migration, cryptographic correctness, platform behavior or successful restore. CI currently validates draft structure and selected reference invariants only. All Planned/Proposed states must remain visible until corresponding evidence exists.

## 8. WP-10 changes applied after this audit baseline

- All 35 OpenAPI operations now have unique operationId values.
- All 13 mutating OpenAPI operations now declare Idempotency-Key.
- Added API operation/idempotency/pagination matrix and HTTP API engineering standard.
- Added IPC Command Contract Standard, Database Ownership & Transaction Contract and Identity/Permission/Secret Handling Contract.
- Added Contract Freeze & Readiness Matrix.
- These are documentation contract improvements; they do not close the semantic/technical findings above without review, migration and validation evidence.

## 9. 2026-11-24 基线复核

当前 OpenAPI 仍有 35 个 operation、30 个 path 和 13 个带 `Idempotency-Key` 的写操作。Lint 退出 0，27 条警告。请求、错误、分页、幂等和 `expected_version` 的逐操作精度仍按 OD-021/022 收敛。M2.2 新增 `permission.local_capture.change`，当前 **10 个命令和 27 个事件**的 schema 和 fixture 全过，注册表仍为 Proposed。M0 本机私有 IPC 与实际生产 sender identity、Owner/Character scope、permission/version、expiry 和 generation 分层取证。优先级和验收依赖见[复核](documentation-consistency-review.md#7-2026-11-24-main-基线校准)及[冻结矩阵](../implementation/contract-freeze-and-readiness-matrix.md)。
