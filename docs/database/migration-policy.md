# Database Migration Policy

## Versioning
Schema version is monotonic. Each migration has ID, from_version, to_version, checksum, author, created_at, compatibility notes and rollback/forward-repair plan.

## Process
1. Create a consistent backup.
2. Verify disk space and current schema.
3. Run migration against a copy.
4. Validate row counts, foreign_key_check, integrity_check and application invariants.
5. Compare tombstone and permission-revocation watermarks.
6. Atomically activate migrated DB.
7. Keep prior snapshot until restore test passes.

## SQLite constraints
Enable foreign_keys on every connection. WAL checkpoint and backup API behavior must be tested. Table rebuild migrations preserve indexes, triggers and constraints. Never use destructive migration that silently drops unknown columns or rows.

## Failure
On failure retain old DB, enter read-only recovery state and provide diagnostic export. Do not initialize an empty DB over the original.

## Test
Each migration needs upgrade-from-supported-version, duplicate-run, interrupted-run, rollback/forward-repair, corrupted-copy and deletion-watermark tests.
