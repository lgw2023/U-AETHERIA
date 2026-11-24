# WP-12 Security, Privacy & Operations Design Audit

**历史阶段记录：** 本文保留该工作包的审查基线；当前跨文档修正与未决状态见[概念一致性复核](documentation-consistency-review.md)及[OD队列](../implementation/open-decisions.md)。
**审计日期：** 2026-11-20  
**基线：** WP-11 merged main; static review of ADR-0011/0015/0024/0027, Threat Model, Pairing Threat Model, Data Inventory, iOS Privacy Checklist, Operations runbooks, CI/CD and release checklist.  
**状态：** Proposed design audit; not a penetration test, legal review or production release assessment.

## 1. Executive result

Existing repository documents already established the core direction: Mac-host local Core, paired iPhone, purpose-based permissions, OS credential stores, user-reviewed diagnostics, no default analytics upload, separate macOS/iOS release paths and channel-aware content restrictions. WP-12 connects those into explicit trust zones, DSH capability policy, provider processing register, encrypted backup requirements, release security gates and an incident runbook.

The main remaining gap is evidence and operational ownership, not merely missing prose: actual provider configuration, cryptographic design, iPhone cache encryption, release artifact inspection, recovery targets and security response ownership are not yet approved or validated.

## 2. Source-derived baseline

| Area | Existing repository baseline | WP-12 treatment |
|---|---|---|
| Data processing | Data Inventory lists categories and default transfer direction | Added recipient-specific Provider Processing Register; no provider facts invented |
| Permissions | ADR-0011 separates collection, storage, model processing, logs and delivery | Security trust-zone gates map to each data-flow stage |
| Local security | ADR-0015 proposes process authentication, narrow IPC, Keychain/credential store and DSH separation | Added trust zones and tool/plugin capability boundary |
| Device pairing | Pairing threat model lists code guessing, replay, LAN impersonation, stolen token and offline cache | Added incident response for lost device; no instant offline wipe claim |
| Backup/restore | Existing runbook excludes active credentials and requires tombstone reconciliation | Added backup classes, encryption requirements and quarantine restore |
| Diagnostics | Existing docs require preview/confirmation and default metadata-only logs | Release gates require actual artifact/export scanning |
| macOS/iOS release | Existing docs require signature/notarization and Apple privacy declarations | Added per-platform release evidence bundle and hard blockers |
| Content channels | ADR-0027 separates macOS and iOS content capability | Added release artifact eligibility checks; no hidden remote unlock |
| Incident response | Existing overview defines local controls and incident classes | Added severity, first-response checklist and scenario playbooks |

## 3. New WP-12 artifacts

- Security Architecture & Trust Boundaries.
- DSH Tool & Plugin Capability Policy.
- Provider Processing Register.
- Backup Encryption & Recovery Policy.
- Release Security & Privacy Gates.
- Security Incident Response Runbook.
- Security/Privacy/Operations Acceptance Matrix (30 planned scenarios).
- Security documentation index and cross-links to Privacy/Operations/ADR.

## 4. Critical open blockers

审计发现使用 SEC12-F01..F12（对应原审计 SEC12-01..12），以免与[验收矩阵](security-privacy-operations-acceptance.md)的 SEC12-01..20 测试ID混淆。审计问题和执行用例是不同对象。

| ID | Priority | Blocker | Required evidence/decision |
|---|---|---|---|
| SEC12-F01 | P0 | TLS host identity, key agreement, credential rotation and IPC sender identity not selected | Security ADR + pairing/IPC Spike and adversarial tests |
| SEC12-F02 | P0 | iPhone private cache encryption and lost-device key destruction unresolved | Threat review, key lifecycle design and device test |
| SEC12-F03 | P0 | Backup encryption format and portable recovery-key model unresolved | Approved crypto design and cross-device restore test |
| SEC12-F04 | P0 | Actual Provider endpoints, regions, retention/training terms and subprocessors not registered | Generate from real DSH/Core config and verify against agreements/network traffic |
| SEC12-F05 | P0 | Security contact, incident commander backup and coordinated disclosure responsibility not assigned | Founder-approved SECURITY.md and tested private reporting path |
| SEC12-F06 | P1 | DSH tool registry lacks final capability IDs/side-effect classes in the Companion contract | Map every registered tool and approval policy to Core capability |
| SEC12-F07 | P1 | macOS entitlements/TCC strings and Electron CSP/preload not verified against final stack | Final platform implementation review |
| SEC12-F08 | P1 | iOS Privacy Manifest/SDK manifests/required-reason APIs not checked against locked dependency set | Release-candidate artifact audit |
| SEC12-F09 | P1 | RPO/RTO, backup cadence and tombstone retention horizon not decided | Founder decision followed by measured recovery drill |
| SEC12-F10 | P1 | Crash reporting/telemetry policy and retention remain undecided | Default local-only decision or separate provider consent/ADR |
| SEC12-F11 | P1 | Security patch response windows and supported-version policy not approved | Maintenance policy and release branch support matrix |
| SEC12-F12 | P1 | Public UGC moderation/security reporting capacity not operationalized | Founder-led responsibility, escalation and staffing plan |

## 5. Release blockers

Do not ship a public build if:
- cross-owner/character disclosure or permission bypass is reproducible;
- a secret is present in source, logs, diagnostic bundles or artifacts;
- the actual provider/network behavior differs from user-facing disclosure;
- iPhone pairing/cache security is represented as stronger than tested;
- a backup can restore forgotten/deleted data without applying newer watermarks;
- a signed artifact fails verification or contains unauthorized assets;
- iOS declarations do not match the actual build/SDK behavior;
- a critical vulnerability has no accepted mitigation and response owner.

## 6. Governance and evidence

Every security/privacy decision requires an owner, canonical ADR/policy, affected data categories, threat, control, test, evidence location and review date. Security reports remain private until coordinated disclosure. Do not place exploit details, user payloads or secrets in public issues.

The current Founder-led model requires an explicit alternate contact/maintainer path for periods when the Founder is unavailable; this is an operational decision, not assumed coverage.

## 7. Scope and limitations

This is a static document review. No cryptographic implementation, penetration test, App Store review, legal opinion, real provider contract verification, backup encryption, restore drill or incident simulation is claimed. All new acceptance tests remain Planned until evidence is attached.

## 8. 2026-11-24 基线复核

M2.2 的本机授权、Helper、敏感应用过滤和撤权证据可用于平台权限评审。隔离合成端点只用于测试。正式 Provider 接收方、Endpoint、Region、保留和训练条款待 OD-031 核实，屏幕图像外发关闭。生产签名、公证、App Store 隐私清单、配对 TLS/密钥和离线缓存、备份加密恢复、RPO/RTO 及安全响应人选仍待相应证据或决定。资产公开发行白名单为空。[素材审计](avatar-workshop-asset-rights-audit-2026-11-24.md) · [执行顺序](documentation-consistency-review.md#7-2026-11-24-main-基线校准)
