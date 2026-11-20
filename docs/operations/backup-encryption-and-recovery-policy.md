# Backup Encryption & Recovery Policy

**状态：Proposed operational policy; encryption format and recovery-key mechanism await security ADR/Spike.**  
关联：ADR-0008、ADR-0015、ADR-0024；Migration and Deletion Propagation plans。

## 1. Backup classes

| Class | Contents | Intended use | Secret policy |
|---|---|---|---|
| Consistent local recovery snapshot | SQLite consistent snapshot, schema/app versions, resource manifest, watermarks | Local rollback/recovery | No active credentials or device private keys |
| User role export | User-selected character data and licensed resources | Portable migration/share | No OS permissions, provider keys or active sessions |
| Full personal archive | Explicitly selected history, memories, persona history, relationships, attachments | User-controlled migration | Credentials and running operations excluded |
| Diagnostic bundle | Redacted logs, versions, health, selected traces | Support/security incident | No message bodies, screenshots, audio or secrets by default |

These are distinct products. A role export is not a disaster-recovery backup; a diagnostic bundle is not a personal archive.

## 2. Encryption requirements

- Backups containing private conversation/memory data must be encrypted at rest before being written to portable or externally accessible storage.
- The encryption algorithm, KDF, key wrapping and recovery format must be selected through security review; this document intentionally does not invent a protocol.
- OS Keychain protects local credentials but must not be the sole recovery mechanism for a portable encrypted archive intended for another device.
- Recovery secret handling must explain loss consequences and provide user-verifiable recovery instructions.
- Do not store recovery secrets beside the encrypted archive.
- Never include provider API keys, refresh tokens, private device keys or DSH credentials in role archives.

## 3. Consistent snapshot

SQLite backup must include committed WAL content and be produced through a supported consistent backup mechanism. Resource files are staged and hashed separately. The manifest records:
- archive_format_version, schema_version, app/core versions;
- host_instance_id and export timestamp;
- selected owners/characters/data categories;
- database snapshot checksum;
- resource IDs, relative paths, hashes, sizes and licenses;
- tombstone and permission watermarks;
- migration compatibility range;
- excluded data categories and missing dependencies.

## 4. Restore procedure

1. Import into an isolated staging directory.
2. Verify archive authentication/integrity and decrypt only after user authorization.
3. Validate SQLite integrity, schema compatibility and resource hashes.
4. Obtain the newest available deletion/permission watermarks from the current authoritative source or trusted migration record.
5. Apply newer tombstones and revocation watermarks before rebuilding indexes or exposing data.
6. Rebuild derived indexes and Context snapshots.
7. Reauthorize OS permissions, providers and paired devices.
8. Show a preview of restored characters, missing resources and conflicts.
9. Activate only after all required checks pass.

If the latest deletion watermark cannot be established, keep affected data quarantined; do not assume the archive is current.

## 5. Recovery targets and drills

RPO/RTO values are not set in this document. Founder/product must decide acceptable data loss and recovery time for local personal software. Before release, run:
- clean restore to a new macOS user account;
- restore with missing resource files;
- restore from an older schema;
- interrupted backup/restore;
- wrong recovery secret;
- corrupted archive and tampered manifest;
- tombstone newer than backup;
- provider credential reauthorization;
- pairing re-establishment.

Record actual elapsed time, data loss window, disk requirements, failures and recovery evidence. Do not claim a recovery objective before measuring it.

## 6. Retention and cleanup

Backup retention and tombstone retention must be designed together. A tombstone may only be compacted after all supported backups/clients that could resurrect the target are beyond the defined recovery horizon or have been invalidated. Retention horizon remains a product/legal decision.
