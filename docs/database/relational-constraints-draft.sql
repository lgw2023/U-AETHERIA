-- Relational integrity additions for the SQLite schema draft.
-- This file is a design/migration reference, not a standalone production migration.
-- Existing tables may require SQLite table-rebuild migrations to add composite keys.

-- Parent keys: these unique indexes make owner-scoped composite references possible.
CREATE UNIQUE INDEX IF NOT EXISTS uq_characters_owner_character
  ON characters(owner_id, character_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_actors_owner_actor
  ON actors(owner_id, actor_id);

-- Example target definition for a memory table after table rebuild.
-- The existing memory_items table should be copied into a replacement table,
-- validated, then swapped inside a controlled migration transaction.
CREATE TABLE memory_items_v2 (
  memory_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  memory_type TEXT NOT NULL,
  subject_actor_id TEXT,
  content TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0.5 CHECK (confidence BETWEEN 0 AND 1),
  importance REAL NOT NULL DEFAULT 0.5 CHECK (importance BETWEEN 0 AND 1),
  status TEXT NOT NULL DEFAULT 'pending',
  visibility_scope TEXT NOT NULL,
  valid_from TEXT,
  valid_until TEXT,
  source_event_id TEXT,
  version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id),
  FOREIGN KEY(owner_id, subject_actor_id)
    REFERENCES actors(owner_id, actor_id)
);

CREATE TABLE relationships_v2 (
  relationship_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  subject_actor_id TEXT NOT NULL,
  scope_id TEXT NOT NULL DEFAULT 'default',
  created_at TEXT NOT NULL,
  UNIQUE(owner_id, character_id, subject_actor_id, scope_id),
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id),
  FOREIGN KEY(owner_id, subject_actor_id)
    REFERENCES actors(owner_id, actor_id)
);

-- A character Actor should be linked to its Character identity; this relation
-- can be represented explicitly in the final actors table or a subtype table.
CREATE TABLE character_actors (
  owner_id TEXT NOT NULL,
  actor_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  PRIMARY KEY(owner_id, actor_id),
  UNIQUE(owner_id, character_id),
  FOREIGN KEY(owner_id, actor_id)
    REFERENCES actors(owner_id, actor_id),
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id)
);

-- Event inbox rejects a duplicate identity with a different payload hash.
CREATE TABLE event_inbox_v2 (
  source_instance_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  received_at TEXT NOT NULL,
  processing_status TEXT NOT NULL,
  conflict_detected INTEGER NOT NULL DEFAULT 0 CHECK (conflict_detected IN (0,1)),
  PRIMARY KEY(source_instance_id, event_id)
);

-- Migration implementation must:
-- 1. Create replacement tables and copy only rows whose ownership checks pass.
-- 2. Quarantine mismatched rows; never silently reassign owner_id.
-- 3. Run PRAGMA foreign_key_check and application-level cross-owner tests.
-- 4. Swap tables only after backup and validation.
-- 5. Preserve tombstones and permission-revocation watermarks.

-- General idempotency ledger proposed for REST commands and asynchronous operations.
-- The key is stored as a digest; raw Idempotency-Key values must not be logged.
CREATE TABLE idempotency_records_v2 (
  idempotency_record_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  principal_id TEXT NOT NULL,
  operation_scope TEXT NOT NULL,
  idempotency_key_hash TEXT NOT NULL,
  request_payload_hash TEXT NOT NULL,
  character_id TEXT,
  operation_id TEXT,
  result_resource_type TEXT,
  result_resource_id TEXT,
  status TEXT NOT NULL CHECK (
    status IN ('accepted','running','completed','failed','unknown')
  ),
  response_snapshot_ref TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  UNIQUE(owner_id, principal_id, operation_scope, idempotency_key_hash),
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id)
);

CREATE INDEX idx_idempotency_expiry
  ON idempotency_records_v2(status, expires_at);

-- Operation status is separately queryable for long-running commands.
CREATE TABLE operations_v2 (
  operation_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  character_id TEXT,
  operation_type TEXT NOT NULL,
  status TEXT NOT NULL CHECK (
    status IN ('accepted','running','completed','failed','unknown','cancelled')
  ),
  request_id TEXT NOT NULL,
  result_resource_type TEXT,
  result_resource_id TEXT,
  error_code TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  completed_at TEXT,
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id),
  UNIQUE(owner_id, request_id)
);

CREATE INDEX idx_operations_owner_status
  ON operations_v2(owner_id, status, updated_at);
