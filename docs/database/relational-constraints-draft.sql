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

-- ---------------------------------------------------------------------------
-- Extended target tables for owner/character/actor composite integrity.
-- These are migration design examples, not production migrations.
-- ---------------------------------------------------------------------------

CREATE TABLE conversations_v2 (
  conversation_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  session_generation INTEGER NOT NULL DEFAULT 0 CHECK (session_generation >= 0),
  status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  ended_at TEXT,
  UNIQUE(owner_id, character_id, conversation_id),
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id)
);

CREATE TABLE turns_v2 (
  turn_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  conversation_id TEXT NOT NULL,
  client_request_id TEXT NOT NULL,
  session_generation INTEGER NOT NULL CHECK (session_generation >= 0),
  status TEXT NOT NULL,
  dsh_session_id TEXT,
  dsh_request_id TEXT,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  UNIQUE(owner_id, character_id, turn_id),
  UNIQUE(owner_id, conversation_id, client_request_id),
  FOREIGN KEY(owner_id, character_id, conversation_id)
    REFERENCES conversations_v2(owner_id, character_id, conversation_id)
);

CREATE TABLE messages_v2 (
  message_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  turn_id TEXT NOT NULL,
  sequence_no INTEGER NOT NULL CHECK (sequence_no >= 0),
  actor_id TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('user','assistant','tool','system')),
  content TEXT NOT NULL,
  content_status TEXT NOT NULL,
  visibility_scope TEXT NOT NULL,
  created_at TEXT NOT NULL,
  metadata_json TEXT,
  UNIQUE(owner_id, turn_id, sequence_no),
  FOREIGN KEY(owner_id, character_id, turn_id)
    REFERENCES turns_v2(owner_id, character_id, turn_id),
  FOREIGN KEY(owner_id, actor_id)
    REFERENCES actors(owner_id, actor_id)
);

CREATE TABLE persona_versions_v2 (
  persona_version_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  version INTEGER NOT NULL CHECK (version > 0),
  parent_version_id TEXT,
  content_json TEXT NOT NULL,
  change_source TEXT NOT NULL,
  evidence_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  UNIQUE(owner_id, character_id, version),
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id)
);

CREATE TABLE experience_participants_v2 (
  experience_id TEXT NOT NULL,
  owner_id TEXT NOT NULL,
  actor_id TEXT NOT NULL,
  participation_role TEXT NOT NULL,
  visibility_scope TEXT NOT NULL,
  PRIMARY KEY(experience_id, actor_id),
  FOREIGN KEY(owner_id, experience_id)
    REFERENCES experiences(owner_id, experience_id),
  FOREIGN KEY(owner_id, actor_id)
    REFERENCES actors(owner_id, actor_id)
);

CREATE TABLE relationship_events_v2 (
  relationship_event_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  relationship_id TEXT NOT NULL,
  dimension TEXT NOT NULL,
  old_value REAL,
  new_value REAL,
  expected_version INTEGER NOT NULL,
  reason TEXT NOT NULL,
  source_event_id TEXT NOT NULL,
  idempotency_key TEXT NOT NULL,
  evidence_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(owner_id, relationship_id, idempotency_key),
  FOREIGN KEY(owner_id, relationship_id)
    REFERENCES relationships_v2(owner_id, relationship_id)
);

CREATE TABLE commitments_v2 (
  commitment_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  character_id TEXT NOT NULL,
  made_by_actor_id TEXT NOT NULL,
  content TEXT NOT NULL,
  due_at_utc TEXT,
  timezone_id TEXT,
  status TEXT NOT NULL,
  delivery_id TEXT,
  source_event_id TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(owner_id, character_id)
    REFERENCES characters(owner_id, character_id),
  FOREIGN KEY(owner_id, made_by_actor_id)
    REFERENCES actors(owner_id, actor_id)
);

-- Device/installations need owner-scoped compound references. The existing
-- device-sync draft uses installation_id alone; this target makes ownership explicit.
CREATE TABLE installations_v2 (
  installation_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  device_id TEXT NOT NULL,
  app_id TEXT NOT NULL,
  app_version TEXT NOT NULL,
  platform_version TEXT,
  created_at TEXT NOT NULL,
  last_seen_at TEXT,
  revoked_at TEXT,
  UNIQUE(owner_id, installation_id),
  FOREIGN KEY(owner_id, device_id)
    REFERENCES devices(owner_id, device_id)
);

CREATE TABLE pairings_v2 (
  pairing_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  host_installation_id TEXT NOT NULL,
  client_installation_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending','active','revoked','expired')),
  granted_capabilities_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT,
  revoked_at TEXT,
  UNIQUE(owner_id, pairing_id),
  UNIQUE(owner_id, host_installation_id, client_installation_id),
  CHECK(host_installation_id <> client_installation_id),
  FOREIGN KEY(owner_id, host_installation_id)
    REFERENCES installations_v2(owner_id, installation_id),
  FOREIGN KEY(owner_id, client_installation_id)
    REFERENCES installations_v2(owner_id, installation_id)
);

CREATE TABLE device_sessions_v2 (
  session_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  pairing_id TEXT NOT NULL,
  credential_id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  last_used_at TEXT,
  FOREIGN KEY(owner_id, pairing_id)
    REFERENCES pairings_v2(owner_id, pairing_id)
);

CREATE TABLE device_sync_cursors_v2 (
  owner_id TEXT NOT NULL,
  pairing_id TEXT NOT NULL,
  last_acked_cursor TEXT,
  last_issued_cursor TEXT,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(owner_id, pairing_id),
  FOREIGN KEY(owner_id, pairing_id)
    REFERENCES pairings_v2(owner_id, pairing_id)
);

-- Experience parent key required by experience_participants_v2.
CREATE UNIQUE INDEX IF NOT EXISTS uq_experiences_owner_experience
  ON experiences(owner_id, experience_id);

-- Character actor mapping must point to an actor whose type is character.
-- SQLite CHECK cannot query another table; enforce via migration trigger or
-- repository transaction and negative integration tests.

-- Parent key required for relationship_events_v2 owner-scoped references.
CREATE UNIQUE INDEX IF NOT EXISTS uq_relationships_owner_relationship
  ON relationships_v2(owner_id, relationship_id);
