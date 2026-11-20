-- Additive schema draft for ADR-0021/0023.
-- Review against schema-draft.sql before converting into numbered migrations.
PRAGMA foreign_keys = ON;

CREATE TABLE devices (
  device_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  device_type TEXT NOT NULL CHECK (device_type IN ('macos_host','ios_client')),
  display_name TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_seen_at TEXT,
  revoked_at TEXT,
  UNIQUE(owner_id, device_id)
);

CREATE TABLE installations (
  installation_id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL REFERENCES devices(device_id),
  app_id TEXT NOT NULL,
  app_version TEXT NOT NULL,
  platform_version TEXT,
  created_at TEXT NOT NULL,
  last_seen_at TEXT,
  revoked_at TEXT
);

CREATE TABLE pairings (
  pairing_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  host_installation_id TEXT NOT NULL REFERENCES installations(installation_id),
  client_installation_id TEXT NOT NULL REFERENCES installations(installation_id),
  status TEXT NOT NULL CHECK (status IN ('pending','active','revoked','expired')),
  granted_capabilities_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT,
  revoked_at TEXT,
  UNIQUE(host_installation_id, client_installation_id)
);

CREATE TABLE device_sessions (
  session_id TEXT PRIMARY KEY,
  pairing_id TEXT NOT NULL REFERENCES pairings(pairing_id),
  credential_id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT,
  last_used_at TEXT
);

CREATE TABLE device_sync_cursors (
  pairing_id TEXT PRIMARY KEY REFERENCES pairings(pairing_id),
  last_acked_cursor TEXT,
  last_issued_cursor TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE inbound_requests (
  request_id TEXT PRIMARY KEY,
  pairing_id TEXT NOT NULL REFERENCES pairings(pairing_id),
  idempotency_key TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  status TEXT NOT NULL,
  result_ref TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(pairing_id, idempotency_key)
);

CREATE TABLE sync_conflicts (
  conflict_id TEXT PRIMARY KEY,
  pairing_id TEXT NOT NULL REFERENCES pairings(pairing_id),
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  base_version INTEGER,
  host_version INTEGER,
  client_version INTEGER,
  conflict_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  created_at TEXT NOT NULL,
  resolved_at TEXT,
  resolution_json TEXT
);

CREATE TABLE event_inbox (
  source_instance_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  payload_hash TEXT NOT NULL,
  received_at TEXT NOT NULL,
  processing_status TEXT NOT NULL,
  conflict_ref TEXT,
  PRIMARY KEY(source_instance_id, event_id)
);

-- Required follow-up in production schema:
-- Add UNIQUE(owner_id, character_id) to characters and composite FKs
-- from owner-scoped child tables. SQLite table rebuild migrations may be required.
