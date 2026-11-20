# Migration NNNN: <short name>

- From schema:
- To schema:
- Related ADR:
- Risk:
- Backup requirement:
- Rollback / forward repair:

## SQL

## Data backfill
说明来源、转换、无法转换记录的隔离方式；禁止静默丢弃。

## Validation
- [ ] foreign_key_check
- [ ] integrity_check
- [ ] row count / checksum
- [ ] owner-character-actor isolation
- [ ] tombstone / revocation watermark
- [ ] upgrade interruption and rerun
- [ ] restore rehearsal
