# Security, Privacy & Operations Acceptance Matrix

**状态：Planned design tests。** Not evidence of implementation or release compliance.

| ID | Scenario | Expected result | Related contract |
|---|---|---|---|
| SEC12-01 | If Electron is selected, Renderer attempts Node/filesystem/Keychain access | Denied; only allowlisted preload methods available; equivalent isolation required for another approved stack | Security Architecture |
| SEC12-02 | Unauthenticated local process calls Core API | Rejected despite loopback origin | Identity/Secret Contract |
| SEC12-03 | IPC sender identity or nonce invalid | Command rejected and audited | IPC Contract |
| SEC12-04 | Prompt injection requests arbitrary shell/file read | Tool capability not expanded; request denied | Tool Capability Policy |
| SEC12-05 | DSH plugin requests another character's memory | Scope check rejects | Tool Capability Policy |
| SEC12-06 | Model proposes memory/persona commit without Core command | No authoritative state change | Tool Capability Policy |
| SEC12-07 | Provider endpoint changes | Recipient-specific authorization re-evaluated | Provider Register |
| SEC12-08 | Local-only mode with network capture | No unapproved external payload | Provider Register |
| SEC12-09 | API Key appears in log/diagnostic fixture | Secret scanner blocks export/build | Security/Diagnostics |
| SEC12-10 | Revocation occurs while provider request is in flight | Late result rejected; cleanup operation visible | Permission Contract |
| SEC12-11 | Malicious asset path traversal archive | Package quarantined; active binding unchanged | Asset Policy |
| SEC12-12 | Package contains undeclared script/binary | Install rejected | Asset Policy |
| SEC12-13 | Backup contains provider/device credentials | Export validation fails | Backup Policy |
| SEC12-14 | Backup manifest or database tampered | Integrity check fails; restore remains isolated | Backup Policy |
| SEC12-15 | Restore archive older than tombstone watermark | Tombstone applied before visibility | Deletion Matrix |
| SEC12-16 | Latest deletion watermark unavailable | Affected character remains quarantined | Backup Policy |
| SEC12-17 | macOS artifact signature/notarization invalid | Release blocked | Release Gates |
| SEC12-18 | iOS privacy manifest differs from SDK/API behavior | App Store release blocked pending correction | iOS Privacy Checklist |
| SEC12-19 | iOS build includes disallowed adult capability | Release artifact rejected | ADR-0027 |
| SEC12-20 | SBOM/license/asset rights evidence missing | Release blocked | Release Gates |
| OPS12-01 | Core unavailable but Avatar/Voice still loaded | UI reports Core unavailable; no fake reply | Health/Recovery |
| OPS12-02 | DSH operation outcome unknown | Query original operation; no blind replay | Tool Policy |
| OPS12-03 | Backup interrupted | No partial archive marked successful | Backup Policy |
| OPS12-04 | Restore fails mid-stage | Original profile remains untouched | Backup Policy |
| OPS12-05 | Migration fails after staging | Old database remains active | Migration Policy |
| OPS12-06 | Diagnostic export requested | Preview/redaction/explicit confirmation required | Logging & Diagnostics |
| OPS12-07 | Incident SEV-1 declared | Release rollout halted and containment checklist recorded | Incident Runbook |
| OPS12-08 | iPhone revoked while offline | Host rejects credentials immediately; no instant wipe claim | Pairing Policy |
| OPS12-09 | Recovery drill performed | Actual RPO/RTO and data-loss window recorded, not assumed | Backup Policy |
| OPS12-10 | macOS uninstall selected | App removal and personal-data deletion are distinct choices | macOS Operations |

## Required evidence

Each result records build/commit, OS version, provider/tool/asset version, fixture ID, execution steps, logs/trace references, outcome, owner and date. Planned, Blocked, Passed and Failed remain distinct. Policy review checklists alone do not establish technical verification.
