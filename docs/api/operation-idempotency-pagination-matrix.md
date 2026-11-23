# API Operation ID, Idempotency & Pagination Matrix

**状态：Proposed API contract completion record.** Operation IDs and Idempotency-Key headers are added to the current OpenAPI draft in this work package. Semantic scope and retention remain Proposed until API/DB review.

## 1. Write operations

| Operation ID | Method / Path | Idempotency-Key | Concurrency | Proposed idempotency scope |
|---|---|---|---|---|
| createPairingChallenge | POST /devices/pairing-challenges | Required | Challenge expiry/single use | Host installation + create-challenge operation |
| revokeDevicePairing | POST /devices/pairings/{pairing_id}/revoke | Required | Pairing state transition | Owner + pairing_id + revoke operation |
| createCharacter | POST /characters | Required | N/A | Owner + create-character operation |
| updateCharacterProfile | PATCH /characters/{character_id} | Required | If-Match | Owner + character_id + profile update |
| submitDialogueTurn | POST /characters/{character_id}/turns | Required | Turn generation | Owner + character_id + conversation/turn submit |
| cancelDialogueTurn | POST /characters/{character_id}/turns/{turn_id}/cancel | Required | Turn state | Owner + turn_id + cancel |
| forgetCharacterMemory | POST /characters/{character_id}/memories/{memory_id}/forget | Required | Domain requires version policy; current request has no If-Match/expected_version | Owner + character_id + memory_id + forget |
| updateCharacterPersona | PATCH /characters/{character_id}/persona | Required | If-Match | Owner + character_id + persona update |
| rollbackCharacterPersona | POST /characters/{character_id}/persona/rollback | Required | Target/current persona version | Owner + character_id + rollback |
| correctCharacterMemory | PATCH /characters/{character_id}/memories/{memory_id} | Required | If-Match | Owner + character_id + memory_id + correction |
| updateAvatarPresentation | PUT /characters/{character_id}/avatar/presentation | Required | Current expected_version is optional; binding/generation policy still to align | Owner + character_id + presentation selection |
| redeemPairingChallenge | POST /devices/pairing-challenges/{challenge_id}/redeem | Required | One-time challenge | Host challenge_id + redeem |
| updateProactiveSettings | PUT /characters/{character_id}/proactive-settings | Required | If-Match | Owner + character_id + settings update |

All mutating operations in the current OpenAPI draft now declare Idempotency-Key. A retry with the same principal/scope/key and canonical payload returns the original operation/resource result; a different payload returns 409 idempotency_conflict.

### Replay ordering

1. Authenticate current principal and verify it still has access to the target scope.
2. Resolve operation scope and digest Idempotency-Key.
3. If a matching completed/accepted record exists with the same payload hash, return its original result without repeating side effects.
4. If the payload hash differs, return conflict.
5. For a new key, validate If-Match/expected_version, policy and permission; then atomically create the idempotency record, operation/business state and outbox.
6. Never return a stored private result to a principal whose pairing/access has since been revoked.

For If-Match operations, replay of the same key and same payload must return the original outcome even though the first execution has advanced the resource version. A new key with a stale If-Match returns 409 version_conflict.

## 2. Read operations and pagination

| Operation ID | Method / Path | Pagination status |
|---|---|---|
| readApiMetadata | GET /meta | Single resource |
| listDevices | GET /devices | Pagination contract TBD |
| listCharacters | GET /characters | Current draft returns items without cursor parameters; pagination target TBD |
| getCharacter | GET /characters/{character_id} | Single resource |
| getDialogueTurn | GET /characters/{character_id}/turns/{turn_id} | Messages may require sequence cursor |
| searchCharacterMemories | GET /characters/{character_id}/memories | Cursor pagination; stable ranking tie-breaker TBD |
| getCharacterRelationship | GET /characters/{character_id}/relationship | Single projection |
| listEventsAfterCursor | GET /events | Opaque per-pairing/server-instance cursor |
| getCharacterPersona | GET /characters/{character_id}/persona | Single projection |
| listPersonaVersions | GET /characters/{character_id}/persona/versions | Current draft has no cursor parameters; pagination TBD |
| listCharacterExperiences | GET /characters/{character_id}/experiences | Cursor pagination TBD |
| getCharacterEmotionProjection | GET /characters/{character_id}/emotion | Single current projection |
| getCharacterMemory | GET /characters/{character_id}/memories/{memory_id} | Single resource |
| listRelationshipEvents | GET /characters/{character_id}/relationship/events | Cursor pagination TBD |
| getDevicePairing | GET /devices/pairings/{pairing_id} | Single resource |
| getOperation | GET /operations/{operation_id} | Single resource |
| getSystemHealth | GET /system/health | Single projection |
| getSystemCapabilities | GET /system/capabilities | Single projection |
| getProactiveSettings | GET /characters/{character_id}/proactive-settings | Single resource |
| getCharacterPermissions | GET /characters/{character_id}/permissions | Single projection |
| listAssets | GET /assets | Cursor pagination TBD |
| getEffectiveConfiguration | GET /system/config | Single projection |

## 3. Pagination invariants

- Cursor is opaque and bound to principal, owner, pairing, server_instance_id, filter and sort.
- Stable ordering requires a deterministic tie-breaker; memory relevance sorting must include a stable ID after score/time.
- Cursor does not grant access; authorization and scope filtering run on every page.
- server_instance_id change, cursor expiry or tombstone watermark discontinuity returns resync_required.
- Page size default/max, cursor TTL and ordering must be explicitly specified per list operation before API freeze.
- Event sync cursor advances only after the client commits all page effects and cursor in one local transaction.

## 4. Current OpenAPI coverage check

The OpenAPI draft currently contains 35 operations and all 35 now have unique operationId values. The 13 mutating operations above declare Idempotency-Key. This is a structural completion step, not approval of retention periods, exact operation scope or production behavior.

## 5. Remaining gaps

- Add endpoint-specific page_size/cursor/filter/sort parameters where required.
- Resolve whether avatar binding requires its currently optional expected_version, and map it to binding/presentation generation.
- Add the agreed concurrency precondition for forget; prose requirements must not be treated as existing request fields.
- Define exact expected version semantics for pairing revoke/redeem and one-time challenge creation.
- Define idempotency record TTL, response snapshot strategy and cleanup policy in database migration design.
- Generate Swift/TypeScript clients and shared positive/negative fixtures from OpenAPI only after API approval.

## 6. Product-to-wire closure gaps

| Required behavior | Current machine contract | Closure required |
|---|---|---|
| Character copy/archive/restore | No operation | Define lifecycle commands, result states and concurrency; do not invent client routes |
| Conversation/history browsing | GET one turn only; no list conversations/turns operation | Define history paging, filters and ordering |
| Forget/delete propagation | Operation has overall status but no required-consumer/stage receipts | Map authority tombstone, pending device cleanup and final completion separately |
| Delete Source / Clear Context | No public operation | Map distinct domain actions; do not substitute Forget |
| Pairing bootstrap | Challenge/redeem routes exist, with security: []; proof/Host approval/credential handoff are incomplete | Define Host-local authorization, one-time proof, pre-auth status query and approval protocol |
| Request/version metadata | X-Request-ID and If-Match are not uniformly declared; response version/ETag mapping is incomplete | Reconcile ADR/API target rules operation by operation |
| Snapshot and sync ACK | GET /events exists; snapshot/ACK surface absent | Define snapshot identity, watermarks and authenticated acknowledgements |
| Protocol examples | Current OpenAPI has no example/examples blocks | Add positive/error/conflict/Unknown fixtures before freeze |
| Reminder intent vs channel | allowed_channels currently includes reminder | Separate reminder purpose from actual Text/Notification/Voice delivery and define compatibility mapping |
| Pairing response/input validation | pairing_code is writeOnly in a response; PersonaPatch constraints differ from Persona | Resolve response direction and validate patches against resulting resource invariants |

Coverage and lifecycle closure are tracked by [OD-021](../implementation/open-decisions.md#od-021), concurrency/idempotency/pagination by [OD-022](../implementation/open-decisions.md#od-022), and snapshot/offline behavior by [OD-026](../implementation/open-decisions.md#od-026). A product requirement remains valid when its wire contract is missing; the missing mapping is not proof of implementation.

## 7. M1.0 本机操作证据

下表命令通过开发版 Host 私有 socket 使用本机 Owner。公开 REST、Command Registry、设备授权和客户端回执仍按上表评审。

| 操作 | 本机方法 | 已验证语义 | 公开接口状态 |
|---|---|---|---|
| 角色创建、读取、编辑 | `character_create`、`character_get`、`character_list`、`character_edit` | 稳定 ID，同名独立，编辑校验 `expected_version` | OpenAPI 草案有 POST/GET/PATCH，版本和回执待冻结 |
| 角色复制、归档、恢复 | `character_copy`、`character_archive`、`character_restore` | 新复制 ID、开启/关闭派发、原 ID 恢复。归档和恢复校验 `expected_version` | OD-021 待定义端点、Command ID、并发与回执 |
| 对话创建、继续及归档 | `conversation_create`、`conversation_resume`、`conversation_archive` | 作用域按角色与对话验证，恢复沿用原 ID | OD-021 待定义列表、生命周期操作和结果 |
| 正式历史分页 | `conversation_history` | 本机游标绑定对话与上界，按提交序号分页 | 公开历史端点、设备游标与有效期按 OD-021/022/026 评审 |
| 回合提交、插话、定向取消 | `submit`、`get`、`cancel`、`events` | `character_id` 和 `conversation_id` 成对出现，提交的 operation 去重。取消返回受理状态，独立查询终态。增量只在内存里保留 | Turn 草案存在，取消 Operation、WS 映射和权限仍待冻结 |

[本机请求字段和进程边界](../specifications/process-ipc.md#m10-本机角色与对话命令) · [运行证据](../implementation/m10-identity-conversation.md)

## 8. M1.1 本机记忆操作

| 操作 | 已验证本机 IPC | 公开契约状态 |
|---|---|---|
| 建立来源授权与候选 | `memory_extract` | 待评审候选入口、单次授权与拒绝原因 |
| 审核、证据、历史 | `memory_candidates`、`memory_inspect`、`memory_evidence`、`memory_review`、`memory_audit` | 公开候选审核和证据分页待定义 |
| 检索与独立投影 | `memory_search`、`memory_project` | 现有 REST 检索草案待对齐主体/作用域/生命周期及分页 |
| 纠正与逻辑遗忘 | `memory_review` 的 `correct` / `forget` | 现有 REST 草案待评审版本、异步回执及 OD-027 清理阶段 |

[本机 IPC 字段](../specifications/process-ipc.md#m11-本机记忆命令)

## 9. M1.2 本机人格操作

| 意图 | 已验证私有入口 | 公开设计缺口 |
| --- | --- | --- |
| 当前版本、历史详情和版本列表 | `persona_get` / `persona_versions` | 本机字段 Schema、证据屏蔽、版本 keyset 分页尚待映射到公开 GET |
| 编辑与回滚 | `persona_control` 的 `edit` / `rollback` | 预期版本与公开 If-Match、回滚目标、幂等窗口仍待评审 |
| 授权一次评估、查看证据和待审候选 | `persona_evaluate` / `persona_inspect` / `persona_candidates` | 公开动作的认证主体、用途授权、分页和错误映射尚待设计 |
| 候选编辑、接受、拒绝、锁定、暂停、审核历史 | `persona_control` / `persona_audit` | 审核命令、字段级策略与公开错误登记待 OD-001、OD-021 |

人格版本与候选版本分别参与并发检查。私有审核按 Owner/Character/请求键与 payload hash 幂等。当前公开 OpenAPI 和协议注册表继续使用各自草案版本。[私有请求字段](../specifications/process-ipc.md#m12-本机人格命令)

## 10. M1.3 本机关系与情绪操作

| 意图 | 已验证本机入口 | 公开设计缺口 |
| --- | --- | --- |
| 按对象和范围读取关系或历史 | `relationship_get` / `relationship_events` | OD-003 的维度、有效范围与展示，公开游标和错误回执 |
| 为关系或情绪提议显式选取证据 | `relationship_evaluate` / `emotion_evaluate` | 认证主体、用途授权、调度和产品默认 |
| 候选详情、分页与人工审核 | 两域的 `*_inspect`、`*_candidates`、`*_review` 和 `*_audit` | 审核契约、Expected Version 和跨端幂等窗口 |
| 读取角色短期情绪 | `emotion_get` | OD-004 的状态值、有效期和公开投影 |

私有关系/情绪接口使用作用域版本和本机审核幂等键。OpenAPI 的现有草案与新命令的公共映射继续按 OD-021 评审。[私有操作字段](../specifications/process-ipc.md#m13-本机关系与情绪命令)

## M1.4 私有诊断

认知预览使用既有私有 `submit`、`status`、`events` 与会话历史查询。Manifest 是本机诊断字段，迟到结果沿既有回合失败语义。公开可见字段和来源脱敏范围随 OD-021 评审。[进程接口](../specifications/process-ipc.md#m14-私有认知预览)

### M2.0 本机表现读取

私有 IPC 方法 `presentation_intent` 接受 `character_id`、`conversation_id`、`operation`、`generation` 与 `outfit_id`。Core 复核作用域、归档状态、已提交来源与 M1.4 快照有效性。同一回合、来源、语义状态和绑定代次返回同一 command_id，期限为本次查询后两秒。接收方按 generation 和 command_id 去重。错误包括 `not_found`、`scope_inactive`、`no_committed_source`、`context_invalidated`。该读取由本机 Host 转发。[M2.0 双端实测](../implementation/m20-live2d-renderer.md)

### M2.1 本机表现回执

`presentation_intent` 的命令身份包含 Core epoch。私有 `presentation_receipt` 携带相同作用域、operation、衣装、generation、command_id 与 core_epoch。Core 复核当前投影、已签发命令和首次接收期限，返回 `acknowledged` 与 `received_at_ms`。Core 在本次进程内缓存最近 128 个签发项，同一有效命令重试返回第一次接收时间。旧 epoch、未签发、被淘汰或错代的命令返回 `stale_presentation`。这是语义表现的本机交付确认，业务库的回合、工具回执和认知来源仍沿用原契约。[窗口生命周期](../implementation/m21-macos-pet-window.md)

## M2.2 本机 L1 预览

本机 Settings 的 permission.local_capture.change 经 Host 专用管道提交，Core 检查 request_id 和 expected_version。暂停保留有效期，撤权清理在途租约。公开 Host socket 只提供状态、打开设置及暂停。 [M2.2 工程记录](../implementation/m22-macos-perception.md)
