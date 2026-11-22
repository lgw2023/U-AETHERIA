# Security Architecture & Trust Boundaries

**状态：Proposed security architecture baseline。** 依赖 ADR-0015、ADR-0011、ADR-0023、ADR-0027。本文细化信任边界，不选择尚未验证的加密协议或 IPC transport。

## 1. Security objectives

保护 Owner/Character 数据隔离、角色身份与长期记忆完整性、授权目的限制、设备配对和撤销、外部工具副作用、资源包供应链、备份恢复和发行完整性。安全控制必须与用户可理解的权限状态和恢复路径对应。

## 2. Trust zones

| Zone | Components | Trust level | Allowed access |
|---|---|---|---|
| Z0 OS / Hardware | macOS TCC, Keychain, iOS Keychain, filesystem ACL | Platform root of trust | OS-granted capability and credential protection |
| Z1 UI Presentation | macOS UI（Electron Renderer 为候选）/ iOS UI | Untrusted input surface | Narrow typed IPC/API only |
| Z2 Host Control | Host supervisor（Electron 候选中为 Main）| Privileged broker | Start/stop services, authenticate local caller, no direct domain bypass |
| Z3 Companion Core | API, Domain Services, Policy, SQLite | Product data authority | Authoritative domain operations under principal/scope |
| Z4 Isolated Runtime | DSH process, plugins, tool workers | Restricted execution | Explicit tool capabilities and scoped context |
| Z5 Perception | App/window/screen providers | Sensitive source | Minimum permitted observation and short-lived references |
| Z6 Presentation | Avatar Renderer, Asset loader | Untrusted media parser | Validated manifests and semantic presentation commands |
| Z7 External Services | LLM/Vision/ASR/TTS/notification endpoints | Third-party processor | Purpose-limited payload only |
| Z8 Device Client | Paired iPhone app/cache | Authenticated but non-authoritative | Approved projections, drafts and cache |
| Z9 Supply Chain | Dependencies, SDKs, assets, CI, signing | External provenance | Pinned, scanned, signed and reviewed artifacts |

A process being local, bundled, or first-party does not automatically make every input trusted.

## 3. Mandatory boundary rules

- Renderer cannot access Node APIs, arbitrary filesystem, Keychain, SQLite or raw Core secrets.
- Host supervisor exposes narrow typed IPC and validates caller identity, schema, size and lifecycle. In the Electron candidate, Main additionally validates sender frame/window identity; these controls do not freeze the shell choice.
- Core authenticates every local API request; loopback binding is not authentication.
- DSH receives only the current authorized context and an explicit tool allowlist. It does not directly write Core domain tables.
- Plugins and tools receive capability-scoped data, not unrestricted database/filesystem access.
- Perception Provider cannot send arbitrary observations directly to DSH or Proactive Delivery.
- Asset parsing/extraction runs in a constrained staging area; package paths are normalized and hash-verified before activation.
- Renderer consumes semantic intent and validated capability manifests, not arbitrary file paths or model-authored code.
- iPhone is never a second authoritative Core; pairing capability is checked on every request.
- External providers are distinct recipients; consent to one provider/purpose does not imply consent to another.

## 4. Data-flow security gates

For every sensitive flow, record: principal, owner/character/actor scope, purpose, recipient, data category, permission_version, policy_version, expiry, request/correlation ID and audit outcome.

Required gates:
1. Collection gate before screen/audio capture.
2. Read gate before Memory/Conversation retrieval.
3. Context gate before model request construction.
4. Tool gate before external side effect.
5. Write gate before committing Memory/Persona/Relationship/Goal candidates.
6. Delivery gate before notification/voice/avatar output.
7. Export gate before backup/diagnostic/share.
8. Restore gate before recovered data becomes visible.

## 5. Threat scenarios and mitigations

| Scenario | Preventive control | Detection/recovery |
|---|---|---|
| Renderer XSS attempts secret access | sandbox, context isolation, strict CSP, narrow preload | security regression and renderer restart |
| Local port hijack | authenticated session, nonce, process/installation identity | reject unknown caller, rotate session |
| Prompt injection requests file/tool | DSH tool allowlist, parameter validation, explicit approval | tool audit and operation reconciliation |
| Cross-character retrieval | scope filtering before ranking + composite DB constraints | canary-marker tests |
| Stale observation after revoke | permission version check at each side-effect boundary | reject late result and cleanup operation |
| Malicious asset archive | path normalization, size limits, no scripts, isolated extraction | quarantine package and preserve prior binding |
| Supply-chain compromise | lockfiles, SBOM, provenance, signed release | revoke/rebuild affected artifacts |
| Backup rollback resurrects data | tombstone/permission watermarks | restore quarantine until reconciled |
| Paired iPhone stolen | server-side revoke, short-lived session, cache key destruction policy | revoke and next-connect cleanup |
| Provider receives excess data | context minimization and recipient-specific policy | provider request audit without storing content |

## 6. Security invariants

- Deny by default for unknown principal, scope, policy version, permission or channel eligibility.
- Permission/consent revocation invalidates queued and late-arriving work that depends on the revoked purpose/scope; it does not delete unrelated history or revoke independent grants. Retained data still needs current authorization before reuse.
- A user-visible action is not authorized merely because a model proposed it.
- Secrets never enter normal logs, exports, prompts or asset manifests.
- No hidden remote switch may enable a capability excluded by a distribution channel.
- Security degradation is visible; the system never fabricates success.

## 7. Validation requirements

Before release: threat-model review, adversarial IPC/API tests, cross-owner/character fixtures, prompt-injection/tool tests, permission-revocation race tests, package fuzzing, secret scanning, SBOM/license review, signed artifact verification and backup restore drill.

Cryptographic choices, certificate pinning, key agreement, cache encryption and process identity implementation remain ADR/Spike decisions.
