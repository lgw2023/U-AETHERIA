# Engineering Contract Freeze & Readiness Matrix

**状态：Proposed governance gate。** 用于区分文档覆盖、契约批准、技术验证和真实实现。

## 1. Readiness states

| State | Meaning | Evidence |
|---|---|---|
| Draft | 有初稿，尚未完成交叉审查 | Document exists |
| In Review | Domain/architecture/security review underway | Review comments and open issues |
| Approved | Founder/authorized owner approves semantics | ADR/spec approval record |
| Validated | Required technical assumptions have reproducible evidence | Spike report/test evidence |
| Frozen | Canonical machine-readable contract is versioned and compatibility policy set | OpenAPI/Schema/SQL contract version |
| Implemented | Production code exists | Commit/build artifact |
| Verified | Required automated/manual tests passed on stated versions | Test report and evidence |
| Released | Included in a published build | Release record |

PR merge or CI green does not imply Approved, Validated, Frozen, Implemented, Verified or Released.

## 2. Contract ownership

| Contract | Canonical source | Owner | Required review |
|---|---|---|---|
| Product feature scope | Feature Catalog + Feature Spec | Product/Founder | Product and UX |
| Architecture decision | ADR | Founder/Architecture | Impact and alternatives |
| HTTP API | OpenAPI | API/Core | Auth, errors, compatibility, fixtures |
| IPC command | command-registry + payload Schema | Module Owner | Transport security, replay, side effects |
| Domain event | event-registry + payload Schema | Producer Domain Owner | Scope, sensitivity, replay, retention |
| Database schema | Numbered SQL migrations | Data/Core | Ownership, migration, recovery, integrity |
| Client state | UI state contracts + API models | Client Owner | Offline, unknown, conflict, accessibility |
| Security/permission | ADR + Permission/Threat Model | Security/Founder | Threat review, negative tests |
| Operations | Runbooks + Release/Backup policy | Operations Owner | Restore/rollback drill |

## 3. Freeze gates by contract type

### API
- exact method/path/operationId and Feature ID;
- request/response/error schemas with examples;
- auth principal, owner/character scope and capabilities;
- idempotency scope and retention;
- expected_version/If-Match semantics;
- pagination/cursor and stable ordering;
- async operation and Unknown handling;
- rate/size limits and compatibility fixtures.

### IPC
- producer/receiver and process trust boundary;
- command envelope and payload schema;
- capability/permission, expiry, generation;
- replay/idempotency and side-effect class;
- receipt and operation query semantics;
- transport-specific authentication decision;
- negative fixtures and crash/reconnect behavior.

### Event
- canonical name, producer, consumer and authoritative writer;
- payload schema, scope and sensitivity;
- event time/received time and source;
- idempotency, ordering, replay and retention;
- schema compatibility and unknown-version behavior;
- outbox/inbox transaction and dead-letter policy.

### Database
- owner/writer/readers and primary/composite keys;
- FK/unique/check/index/trigger;
- transaction and outbox/inbox boundary;
- source/evidence/version/tombstone;
- retention, deletion, backup and restore;
- migration from supported versions and quarantine strategy;
- foreign_key_check, integrity_check and domain negative tests.

## 4. Current readiness assessment

| Area | Current baseline | Main gap before freeze |
|---|---|---|
| Product/E2E | Catalog has 10 Committed/Committed-direction P0 features; E2E-01..09 are proposed cross-module scenarios, including optional capabilities | Resolve remaining defaults and GROW priority; review scenario scope without reopening confirmed directions |
| OpenAPI | OpenAPI 3.1 draft; 35 operations, 30 paths and 13 write operations with Idempotency-Key | Exact schemas, auth, pagination, idempotency mapping |
| IPC Commands | Registry 0.1.0-draft; 10 command refs validated, including `permission.local_capture.change` | Transport Spike, sender/receiver identity, expiry, permission version, generation and payload approval |
| Events | Registry 0.1.0-draft; 27 Proposed event payloads | Canonical names, payload schema approval, replay/retention |
| Database | 26-table Core SQL draft, 17-table relational reference and distinct local v1–v7 runtime migrations | Production baseline, composite constraints, backfill and rollback |
| Sync | Pairing/cursor model documented | Cursor snapshot protocol, offline cache encryption and lost-device recovery |
| Security | Threat model and controls drafted | Credential lifecycle, TLS identity, device key rotation validation |
| Operations | Backup/restore/upgrade docs exist | Measured restore objectives, real restore/rollback drill |
| UI/UX | Markdown screen/flow specs | Figma components, responsive prototypes and accessibility review |
| Technical evidence | [Narrow M0](m0-runtime.md) verifies recovery on macOS. [M0.2](m02-context-reconciliation.md) verifies batched read-only reconciliation and measures history projection on pinned DSH. | Confirm the supported upstream extension, production process identity, load limits and tool-specific receipt criteria before freezing IPC. Review the production budget under OD-006. |
| Identity and Conversation | [M1.0](m10-identity-conversation.md) implements the local scoped lifecycle, dialogue, provenance and v3 migration. | Review public lifecycle operations, history pagination, cancellation receipts and authorization under OD-021. Approve the wider migration and retention rules under OD-025 and OD-027. |
| Memory Pipeline | [M1.1](m11-memory-pipeline.md) verifies reviewed candidates, scoped retrieval, v4 migration and local suppression. | Decide promotion rules, Context injection, retention and cleanup under OD-002, OD-006 and OD-027. Review public evidence and candidate operations under OD-021. |
| Personality & Growth | [M1.2](m12-personality-growth.md) verifies local evidence-backed suggestions, versioning, review, rollback and opt-in projection on real DSH. | Resolve field defaults and GROW-001 scope under OD-001. Review public commands, events and control semantics under OD-021, production injection under OD-006 and cleanup under OD-027. |
| Relationship & Emotion | [M1.3](m13-relationship-emotion.md) verifies private scoped relations, reviewed evidence, v6 migration, timed emotion and opt-in DSH projection. | Resolve OD-003 dimensions and display, OD-004 decay and baseline, OD-006 Context policy, OD-027 data lifecycle and OD-021 public contracts. |
| Cognitive Context | [M1.4](m14-cognitive-integration.md) verifies local composition, explicit recipient binding, stable provenance and budget profiles, and live/cold invalidation. | Review production priority and recipients under OD-006, public diagnostic visibility under OD-021, retention and cleanup under OD-027. |

## 5. Freeze blockers and order

1. Resolve domain semantics that affect schemas: Core Persona auto-evolution default, memory retention/deletion scope, consent and permission taxonomy and GROW-001 priority. Voice is already P1 Proposed and Relationship is P1 Committed direction; decide their detailed delivery scope without treating existing priorities as unresolved.
2. Choose IPC transport and process identity mechanism after Spike A.
3. Approve canonical Event names and envelope fields; define event payloads and replay policies.
4. Freeze API schemas, error codes, pagination, idempotency and operation semantics.
5. Approve DB entity relationships and production migration sequence.
6. Complete pairing key lifecycle and encrypted cache design.
7. Run backup/restore and upgrade/rollback drills; record measured evidence.
8. Generate Swift/TypeScript clients and shared fixtures from canonical schemas.
9. Only then mark contracts Frozen and start implementation planning for affected modules.

## 6. Founder decision register references

Use [Open Decisions](open-decisions.md) as the sole decision backlog, with stable OD IDs, coordinating domains and trigger/checkpoint conditions. Authority and update dependencies are defined in [Documentation Coordination](documentation-coordination.md). Every blocker needs a decision owner, due/trigger condition, affected Feature IDs, affected contracts and accepted alternatives. No unresolved semantic conflict should be hidden in implementation defaults.

### M2.0 工程验证

表现意图、显示回执、包激活和资源释放在指定 Mac 与 iPhone 模拟器上有运行证据。M2.1 可依这些试验接口开展窗口验证。正式 SDK、壳、支持机型、渲染预算、资源发布和元数据权威保留在 OD-010～015。[工程报告](m20-live2d-renderer.md)

### M2.1 工程验证

MOD-13、MOD-16、MOD-18 的本机窗口、独立表现进程和 Core 回执已有可复现入口。窗口阈值、首帧期限、恢复按键与后端属于工程候选，正式契约及发行仍待 OD-010、011、012、014、027。[窗口验收与证据](m21-macos-pet-window.md)

## M2.2 本机 L1 预览

本机采集、暂停、撤权和拒绝迟到样本进入 D7 工程验证。本轮的原生接口、采样值和授权呈现属于 Proposed。 [M2.2 工程记录](m22-macos-perception.md)

## Avatar Workshop

本机形象、动作和表情已在 macOS AppKit 回归。公开资产发行门禁以逐件权利和 OD-012 为准。 [实机回归](../quality/avatar-workshop-macos-regression-2026-11-24.md) · [逐件权利](../quality/avatar-workshop-asset-rights-audit-2026-11-24.md)

## M2.3 Screen Understanding readiness

| Contract | Current state | Freeze blocker |
|---|---|---|
| PER-002 product scope | Design baseline merged / In Review | Founder 批准目标模式、单帧范围、外发/保存用途 |
| ScreenCaptureKit | Proposed / Inconclusive；本机验证自有合成窗单帧 | 已取得真实取消/选择回调。本机签名 TCC 授予、撤权和重启验证归属 Host。纯内存 RGBA 与 hold 门槛回归通过。首次跨应用单帧和获准的 Helper 单帧复测均未通过严格像素校验。复测尺寸一致，64,000 个位置全部偏差至少 17，来源未明。显示器模式关闭 |
| Permission taxonomy | Proposed | OD-007 / OD-027 的用途、recipient、TTL 与撤权语义 |
| Vision Provider | Unconfigured；纯本机合成 PNG mock 已有清理回执。DSH 图像路径产生持久附件 | OD-031：独立易失路由和真实 endpoint、model、region、terms |
| Capture IPC / Event | Candidate only；签名 XPC 双向要求和合成短期句柄已实测 | OD-023 / OD-024：schema、身份、payload transport、幂等和取消 |
| Capture lifecycle | Inconclusive。真实睡眠、切换及签名 Host/Helper 强杀已有内置 PNG 缓冲证据 | 实际截帧在采集中、已验证并持有时、回写前的跨事件清理与迟到回调 |
| Production Core cleanup | Inconclusive，待集成 | 实际 Core 强杀、重启后验证旧 generation、句柄与 FD 的失效 |
| Screen capture DB | Draft SQL only | v7→v8 迁移、backfill、rollback、artifact cleanup 与备份验证 |
| Implementation | Not started | 上述 Approved / Validated / Frozen 门禁完成前不得宣称实现 |

PR merge 或 CI 通过不代表 M2.3 已批准、验证、冻结或实现。

[Spike A–D 分项证据](m23-screen-understanding-spike-2026-11-24.md) 与 [Issue #40 第二轮](m23-screen-understanding-spike-2-2026-11-24.md)。
