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
| forgetCharacterMemory | POST /characters/{character_id}/memories/{memory_id}/forget | Required | Memory version / operation state | Owner + character_id + memory_id + forget |
| updateCharacterPersona | PATCH /characters/{character_id}/persona | Required | If-Match | Owner + character_id + persona update |
| rollbackCharacterPersona | POST /characters/{character_id}/persona/rollback | Required | Target/current persona version | Owner + character_id + rollback |
| correctCharacterMemory | PATCH /characters/{character_id}/memories/{memory_id} | Required | If-Match | Owner + character_id + memory_id + correction |
| updateAvatarPresentation | PUT /characters/{character_id}/avatar/presentation | Required | Binding generation / expected version to be specified | Owner + character_id + presentation selection |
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
| listCharacters | GET /characters | Cursor pagination required; page size TBD |
| getCharacter | GET /characters/{character_id} | Single resource |
| getDialogueTurn | GET /characters/{character_id}/turns/{turn_id} | Messages may require sequence cursor |
| searchCharacterMemories | GET /characters/{character_id}/memories | Cursor pagination; stable ranking tie-breaker TBD |
| getCharacterRelationship | GET /characters/{character_id}/relationship | Single projection |
| listEventsAfterCursor | GET /events | Opaque per-pairing/server-instance cursor |
| getCharacterPersona | GET /characters/{character_id}/persona | Single projection |
| listPersonaVersions | GET /characters/{character_id}/persona/versions | Cursor pagination TBD |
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
- Add If-Match/expected_version to avatar binding if concurrency review confirms it is needed.
- Define exact expected version semantics for pairing revoke/redeem and one-time challenge creation.
- Define idempotency record TTL, response snapshot strategy and cleanup policy in database migration design.
- Generate Swift/TypeScript clients and shared positive/negative fixtures from OpenAPI only after API approval.
