# Security Incident Response Runbook

**状态：Proposed operational runbook。** 与 SECURITY.md、ADR-0011、ADR-0015、ADR-0024 对齐；正式发布前须指定安全联系人和响应值班责任。

## 1. Severity and activation

| Severity | Example | Initial action |
|---|---|---|
| SEV-1 Critical | Cross-owner data exposure, active credential compromise, unauthorized capture at scale, signed release compromise | Stop affected release/feature immediately; revoke credentials; preserve minimal evidence |
| SEV-2 High | Tool executed unauthorized external side effect, pairing bypass, exploitable asset parser | Disable affected tool/provider/package path; notify security owner |
| SEV-3 Medium | Sensitive data included in diagnostic bundle, isolated permission race with bounded exposure | Disable affected export/path; assess affected versions and users |
| SEV-4 Low | Non-sensitive crash, misconfiguration, non-exploitable dependency alert | Track fix in normal maintenance |

Severity is based on confidentiality, integrity, availability, affected users, exploitability and external side effects. Do not publish unverified impact claims.

## 2. Initial response checklist

These steps define the initial response order, not a committed response-time SLA. Contacts, coverage and timing targets are decided under [OD-035](../implementation/open-decisions.md#od-035).

1. Assign incident commander and private incident channel.
2. Record discovery time, affected build/commit, component and reporter.
3. Stop rollout/downloads for affected release if distribution risk exists.
4. Disable only the affected capability where possible: Perception, proactive delivery, tool, provider, asset import or pairing.
5. Revoke exposed Provider/Pairing/session credentials; preserve unrelated user data.
6. Capture minimal structured logs, IDs and hashes; do not copy message bodies, screenshots or secrets into the incident record.
7. Determine whether the incident is ongoing and whether external recipients received data.
8. Preserve a clean forensic copy only with explicit access control and retention plan.

## 3. Scenario playbooks

### Credential exposure
- Identify credential type, owner, provider and first/last known exposure.
- Revoke/rotate through the issuing provider or OS credential store.
- Invalidate local sessions and queued operations that depend on it.
- Scan source, artifacts, logs and diagnostics for copies.
- Verify the old credential is rejected; do not claim rotation until tested.

### Lost or stolen iPhone
- Revoke Pairing and all server-side sessions immediately.
- Mark installation/device revoked; reject every subsequent Host request.
- Record whether the device may have offline cached data.
- On next reachable connection, require revocation processing before cache access and destroy protected cache keys per approved mechanism.
- Do not claim instant remote wipe of an offline device.

### Cross-character or cross-owner disclosure
- Disable affected retrieval/export path.
- Preserve canary IDs and query traces, not the exposed content.
- Identify all affected owners, characters, endpoints, versions and recipients.
- Fix scope filters and database constraints; add regression fixtures.
- Notify affected users according to approved policy and applicable obligations.

### Unauthorized screen/audio capture
- Stop Provider and all capture queues.
- Increment permission version/revoke affected grants.
- Reject late observations and invalidate Context/Proactive candidates.
- Identify external recipients and request provider-side deletion only where supported.
- Report local cleanup and external provider status separately.

### DSH tool misuse / prompt injection
- Disable affected tool ID or destination.
- Reconcile original operation IDs and external side effects; do not blindly replay.
- Review prompt source, tool arguments, approval record and capability grant.
- Rotate exposed credentials and add adversarial regression fixtures.

### Malicious asset package
- Quarantine package hash and stop distribution.
- Preserve manifest/hash/provenance and parser logs.
- Verify no path traversal, script execution or overwrite of active resources occurred.
- Keep prior valid presentation binding; publish corrected package only after review.

### Data corruption / failed restore
- Stop writes or enter read-only recovery state.
- Preserve original database and WAL; work only on a copy.
- Compare schema, integrity, resource hashes and tombstone/permission watermarks.
- Keep affected characters quarantined if latest deletion watermarks cannot be established.

## 4. Impact assessment record

Record: incident_id, severity, timeline, affected versions, components, data categories, number of affected owners (if known), external recipients, credential classes, operations/trace IDs, containment actions, cleanup status, notification decision, legal review, fix commit, regression tests and closure approver.

Avoid copying sensitive payloads into tickets or public issues.

## 5. Communications

- Security reports are handled privately via the security contact in SECURITY.md.
- Public issue trackers receive only sanitized, non-exploitable summaries after coordinated disclosure.
- User notice states what happened, data categories, time range, affected versions, actual containment, user actions and what remains unknown.
- Do not promise external deletion or complete cache wipe without verifiable evidence.

## 6. Closure criteria

Incident is closed only when containment is verified, credentials/permissions are rotated or revoked, affected operations are reconciled, user impact is assessed, regression tests exist, release fix is verified and required notifications are completed. Follow-up actions have owners and due dates.
