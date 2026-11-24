# E2E API / IPC / Event Mapping

**状态：Proposed contract map。** HTTP paths below are read directly from the current `docs/api/openapi.yaml`. Event names are from the current proposed Event Registry. Internal IPC names and payloads remain subject to their own schema approval.

## 1. Current OpenAPI surface

| Capability | Existing operation(s) | Notes / gap |
|---|---|---|
| Host metadata/capabilities | GET /meta, /system/health, /system/capabilities | Health and capability availability must be separated |
| Device discovery/list | GET /devices | Does not itself grant access |
| Pairing challenge | POST /devices/pairing-challenges | Intended Host-local action; current security: [] still needs bootstrap authorization mapping |
| Pairing redemption | POST /devices/pairing-challenges/{challenge_id}/redeem | Current body has device name, installation ID and public key; proof/Host approval/credential exchange are not fully modeled |
| Pairing status/revoke | GET /devices/pairings/{pairing_id}; POST /devices/pairings/{pairing_id}/revoke | Revocation invalidates server-side access immediately |
| Character create/list | POST/GET /characters | Creation has idempotency key |
| Character read/update | GET/PATCH /characters/{character_id} | PATCH uses If-Match |
| Dialogue submit | POST /characters/{character_id}/turns | Idempotency key |
| Dialogue read/cancel | GET /characters/{character_id}/turns/{turn_id}; POST .../{turn_id}/cancel | Tool side-effect state remains separate |
| Memory list/read/update | GET /characters/{character_id}/memories; GET/PATCH .../{memory_id} | Forget is separate operation |
| Memory forget | POST /characters/{character_id}/memories/{memory_id}/forget | Operation receipt/status needed |
| Relationship projection/history | GET /characters/{character_id}/relationship; GET .../relationship/events | Read-only surface |
| Persona read/update | GET/PATCH /characters/{character_id}/persona | User edit concurrency policy |
| Persona versions/rollback | GET .../persona/versions; POST .../persona/rollback | Rollback creates new version |
| Experience / Emotion | GET .../experiences; GET .../emotion | Read projections; not raw internal writes |
| Avatar presentation binding | PUT /characters/{character_id}/avatar/presentation | Renderer receipt and generation still required |
| Proactive preferences | GET/PUT .../proactive-settings | Decision/delivery remain internal Core workflows |
| Permissions | GET .../permissions | Grant/revoke mutation flow is not exposed here |
| Event sync | GET /events | Cursor applies only after local transaction |
| Operation status | GET /operations/{operation_id} | Used for Unknown/async recovery |
| Asset listing | GET /assets | Asset install/update lifecycle is not fully exposed |
| System config | GET /system/config | Read-only configuration projection |

## 2. Explicit API gaps (do not invent endpoints)

- Character archive/restore/copy: not present in current OpenAPI.
- Conversation/history listing and Clear Context/Delete Source: not present; GET one turn is not paginated history browsing.
- Permission grant/revoke mutation: current public surface only lists GET permissions; mutation remains internal/OS flow or TBD.
- Public asset upload/install/disable/uninstall: not present. Internal asset.package.install/disable/uninstall already exist in the proposed Command Registry; their full receipts and lifecycle mapping still need approval.
- Public proactive delivery trigger/force-send: not present and should not be exposed as an unrestricted client command.
- Voice capture/ASR/TTS endpoints: not present; VOI-001 remains P1 Proposed.
- Goal/Commitment public CRUD: not present; GOAL-001 remains Proposed.
- Consent/Eligibility public endpoints: not present; use Core policy commands until separately approved.
- iPhone cache purge receipts: part of Sync/Pairing contract; not an independent public endpoint in current OpenAPI.
- Snapshot/sync ACK, pre-approval pairing status authorization and per-consumer cleanup progress remain incomplete; see [Operation closure gaps](../api/operation-idempotency-pagination-matrix.md#6-product-to-wire-closure-gaps).

## 3. E2E scenario to contract map

| E2E | HTTP/API surface | Internal event/IPC | Completion evidence |
|---|---|---|---|
| E2E-01 Create character | POST /characters; GET /characters/{character_id}; GET /system/capabilities | identity.character.created; Asset/Renderer IPC | Character receipt + active/fallback presentation state |
| E2E-02 Daily dialogue | POST turns; GET turn; POST cancel; GET operation | dialogue.turn.accepted, dialogue.message.committed, agent.tool.status_changed; DSH Adapter | committed message + turn status + separate presentation receipts |
| E2E-03 Growth | GET memories/persona/relationship/experiences/emotion | memory.item.committed, personality.evolution.proposed, personality.version.committed, relationship.state.changed, goal.state.changed | independent domain versions/decisions |
| E2E-04 Proactive | GET/PUT proactive-settings; GET permissions | perception.observation.created, proactive.decision.created, proactive.delivery.completed | Decision reason + actual delivery receipt |
| E2E-05 Forget cross-device | PATCH memory; POST forget; GET operation; GET events | memory.item.corrected / memory.item.forgotten; sync.cursor.advanced | correction version or forget tombstone + required cleanup receipts; progress fields incomplete |
| E2E-06 Avatar | PUT avatar/presentation; GET assets; GET capabilities | avatar.presentation.requested/receipt; asset.package.installed | current generation first-frame receipt |
| E2E-07 Pair/offline | POST challenge; POST redeem; GET single pairing; revoke; GET events | device.pairing.activated / device.pairing.revoked; sync.cursor.advanced | Pairing state + atomic client cursor; snapshot/ACK not yet mapped |
| E2E-08 Revoke permission | GET permissions; other APIs reject stale requests | permission.grant_changed + internal stop/cleanup IPC | permission version + cleanup operation receipts |
| E2E-09 Partial failure | GET health/capabilities/operation | module health and operation events | degraded capability projection; no false success |

## 4. Protocol maturity

The current Event Registry is `0.1.0-draft`; all registered event payload schemas are Proposed. The HTTP surface is a machine-readable API draft, not a released service. Internal IPC/Command Registry also remains Proposed. Do not describe any row as implemented until code and execution evidence exist.

## M2.3 单次屏幕理解（设计候选，非公共 API）

| E2E | HTTP/API surface | Internal IPC / Event candidate | Completion evidence |
|---|---|---|---|
| E2E-10 User-initiated screen understanding | 不新增公共截图上传或任意文件路径端点；从当前 Chat turn 发起 | perception.capture.request/cancel；perception.vision.process/cancel；只传状态和 opaque artifact reference | 单次 capture receipt、目标/权限版本、recipient-specific provider receipt、清理回执；原图字节不进 Event Bus/DB/日志 |

命令名称、payload、幂等、provider unknown 和 artifact transport 均为 Proposed，待 M2.3 评审及 Spike 后再登记 Canonical Registry。
