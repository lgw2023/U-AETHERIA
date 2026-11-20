-- iPhone local cache schema draft. Not a production migration.
PRAGMA foreign_keys = ON;

CREATE TABLE cached_hosts (
  host_instance_id TEXT PRIMARY KEY,
  display_name TEXT NOT NULL,
  api_version TEXT NOT NULL,
  last_seen_at TEXT,
  last_synced_at TEXT
);

CREATE TABLE cached_characters (
  character_id TEXT PRIMARY KEY,
  host_instance_id TEXT NOT NULL REFERENCES cached_hosts(host_instance_id),
  display_name TEXT NOT NULL,
  persona_version INTEGER NOT NULL,
  avatar_package_id TEXT,
  updated_at TEXT NOT NULL,
  cache_policy TEXT NOT NULL DEFAULT 'standard'
);

CREATE TABLE cached_messages (
  message_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES cached_characters(character_id),
  conversation_id TEXT NOT NULL,
  turn_id TEXT NOT NULL,
  sequence INTEGER NOT NULL,
  role TEXT NOT NULL,
  content_preview TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(conversation_id, turn_id, sequence)
);

CREATE TABLE cached_assets (
  asset_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES cached_characters(character_id),
  asset_version TEXT NOT NULL,
  local_relative_path TEXT,
  sha256 TEXT NOT NULL,
  cache_state TEXT NOT NULL
);

CREATE TABLE sync_cursors (
  pairing_id TEXT PRIMARY KEY,
  host_instance_id TEXT NOT NULL REFERENCES cached_hosts(host_instance_id),
  cursor TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE pending_drafts (
  draft_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES cached_characters(character_id),
  client_request_id TEXT NOT NULL UNIQUE,
  content TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expected_generation INTEGER,
  status TEXT NOT NULL CHECK (status IN ('pending_local','submitting','conflict','submitted','discarded'))
);

CREATE TABLE pending_commands (
  command_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES cached_characters(character_id),
  request_id TEXT NOT NULL UNIQUE,
  idempotency_key TEXT NOT NULL UNIQUE,
  command_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  expected_version INTEGER,
  permission_version INTEGER,
  created_at TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('pending_local','submitting','accepted','conflict','rejected','completed'))
);

CREATE TABLE local_preferences (
  preference_key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE cache_invalidations (
  invalidation_id TEXT PRIMARY KEY,
  character_id TEXT,
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  reason TEXT NOT NULL,
  created_at TEXT NOT NULL,
  applied_at TEXT
);

CREATE TABLE revocation_watermarks (
  pairing_id TEXT PRIMARY KEY,
  revoked_at TEXT NOT NULL,
  permission_version INTEGER NOT NULL,
  cache_wipe_required INTEGER NOT NULL DEFAULT 1 CHECK (cache_wipe_required IN (0,1))
);

-- Cache content scope and encryption-at-rest policy remain subject to security review.
