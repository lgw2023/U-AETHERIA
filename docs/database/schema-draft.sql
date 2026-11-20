-- U-AETHERIA SQLite schema draft
-- NOT a production migration. Validate SQLite version, FTS5 and migration strategy first.
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE owners (
  owner_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  display_label TEXT
);
CREATE TABLE characters (
  character_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  display_name TEXT NOT NULL,
  lifecycle_state TEXT NOT NULL DEFAULT 'active'
    CHECK (lifecycle_state IN ('active','archived','deletion_pending','deleted')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_characters_owner ON characters(owner_id, lifecycle_state);
CREATE TABLE actors (
  actor_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  actor_type TEXT NOT NULL CHECK (actor_type IN ('owner','character','agent','system','external')),
  display_label TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE persona_versions (
  persona_version_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  version INTEGER NOT NULL,
  parent_version_id TEXT REFERENCES persona_versions(persona_version_id),
  content_json TEXT NOT NULL,
  change_source TEXT NOT NULL CHECK (change_source IN ('initial','user_edit','reflection','rollback','import')),
  evidence_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  UNIQUE(character_id, version)
);
CREATE TABLE conversations (
  conversation_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  session_generation INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'open',
  started_at TEXT NOT NULL,
  ended_at TEXT
);
CREATE TABLE turns (
  turn_id TEXT PRIMARY KEY,
  conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
  client_request_id TEXT NOT NULL,
  session_generation INTEGER NOT NULL,
  status TEXT NOT NULL,
  dsh_session_id TEXT,
  dsh_request_id TEXT,
  started_at TEXT NOT NULL,
  completed_at TEXT,
  UNIQUE(conversation_id, client_request_id)
);
CREATE TABLE messages (
  message_id TEXT PRIMARY KEY,
  turn_id TEXT NOT NULL REFERENCES turns(turn_id),
  sequence_no INTEGER NOT NULL,
  actor_id TEXT NOT NULL REFERENCES actors(actor_id),
  role TEXT NOT NULL CHECK (role IN ('user','assistant','tool','system')),
  content TEXT NOT NULL,
  content_status TEXT NOT NULL DEFAULT 'committed',
  visibility_scope TEXT NOT NULL DEFAULT 'owner_private',
  created_at TEXT NOT NULL,
  metadata_json TEXT,
  UNIQUE(turn_id, sequence_no)
);
CREATE TABLE experiences (
  experience_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  source_event_id TEXT,
  summary TEXT NOT NULL,
  occurred_at TEXT,
  created_at TEXT NOT NULL,
  visibility_scope TEXT NOT NULL,
  UNIQUE(owner_id, source_event_id)
);
CREATE TABLE experience_participants (
  experience_id TEXT NOT NULL REFERENCES experiences(experience_id),
  actor_id TEXT NOT NULL REFERENCES actors(actor_id),
  participation_role TEXT NOT NULL,
  visibility_scope TEXT NOT NULL,
  PRIMARY KEY(experience_id, actor_id)
);
CREATE TABLE memory_items (
  memory_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  memory_type TEXT NOT NULL CHECK (memory_type IN ('recent','summary','fact','reflection','model')),
  subject_actor_id TEXT REFERENCES actors(actor_id),
  content TEXT NOT NULL,
  confidence REAL NOT NULL DEFAULT 0.5 CHECK (confidence BETWEEN 0 AND 1),
  importance REAL NOT NULL DEFAULT 0.5 CHECK (importance BETWEEN 0 AND 1),
  status TEXT NOT NULL DEFAULT 'pending',
  visibility_scope TEXT NOT NULL,
  valid_from TEXT,
  valid_until TEXT,
  source_event_id TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_memory_scope ON memory_items(owner_id, character_id, subject_actor_id, status, memory_type);
CREATE TABLE memory_evidence (
  evidence_id TEXT PRIMARY KEY,
  memory_id TEXT NOT NULL REFERENCES memory_items(memory_id),
  source_type TEXT NOT NULL,
  source_id TEXT NOT NULL,
  evidence_role TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(memory_id, source_type, source_id, evidence_role)
);
CREATE TABLE relationships (
  relationship_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  subject_actor_id TEXT NOT NULL REFERENCES actors(actor_id),
  scope_id TEXT NOT NULL DEFAULT 'default',
  created_at TEXT NOT NULL,
  UNIQUE(character_id, subject_actor_id, scope_id)
);
CREATE TABLE relationship_state (
  relationship_id TEXT NOT NULL REFERENCES relationships(relationship_id),
  dimension TEXT NOT NULL,
  value REAL NOT NULL CHECK (value BETWEEN 0 AND 100),
  state_version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(relationship_id, dimension)
);
CREATE TABLE relationship_events (
  relationship_event_id TEXT PRIMARY KEY,
  relationship_id TEXT NOT NULL REFERENCES relationships(relationship_id),
  dimension TEXT NOT NULL,
  old_value REAL,
  new_value REAL,
  expected_version INTEGER NOT NULL,
  reason TEXT NOT NULL,
  source_event_id TEXT NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE,
  evidence_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE emotion_events (
  emotion_event_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  state_json TEXT NOT NULL,
  trigger_event_id TEXT,
  observed_at TEXT NOT NULL
);
CREATE TABLE goals (
  goal_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  description TEXT NOT NULL,
  motivation TEXT,
  status TEXT NOT NULL,
  progress_json TEXT NOT NULL DEFAULT '{}',
  source_event_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE commitments (
  commitment_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  made_by_actor_id TEXT NOT NULL REFERENCES actors(actor_id),
  content TEXT NOT NULL,
  due_at_utc TEXT,
  timezone_id TEXT,
  status TEXT NOT NULL,
  delivery_id TEXT,
  source_event_id TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE permissions (
  permission_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  principal_id TEXT NOT NULL,
  purpose TEXT NOT NULL,
  scope_json TEXT NOT NULL,
  recipient TEXT,
  status TEXT NOT NULL,
  version INTEGER NOT NULL,
  expires_at TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE perception_observations (
  observation_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  character_id TEXT REFERENCES characters(character_id),
  source_instance_id TEXT NOT NULL,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  permission_version INTEGER NOT NULL,
  observed_at TEXT NOT NULL,
  expires_at TEXT,
  retention_class TEXT NOT NULL
);
CREATE TABLE scheduled_tasks (
  task_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  character_id TEXT REFERENCES characters(character_id),
  task_type TEXT NOT NULL,
  due_at_utc TEXT NOT NULL,
  timezone_id TEXT,
  status TEXT NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE,
  expires_at TEXT,
  payload_ref TEXT,
  permission_version INTEGER,
  attempt_count INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX idx_scheduled_due ON scheduled_tasks(status, due_at_utc);
CREATE TABLE deliveries (
  delivery_id TEXT PRIMARY KEY,
  turn_id TEXT REFERENCES turns(turn_id),
  character_id TEXT REFERENCES characters(character_id),
  channel TEXT NOT NULL CHECK (channel IN ('text','audio','avatar','notification','tool')),
  target_id TEXT,
  status TEXT NOT NULL,
  request_id TEXT NOT NULL UNIQUE,
  receipt_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE asset_packages (
  package_id TEXT NOT NULL,
  package_version TEXT NOT NULL,
  manifest_json TEXT NOT NULL,
  install_state TEXT NOT NULL,
  installed_at TEXT,
  PRIMARY KEY(package_id, package_version)
);
CREATE TABLE character_presentations (
  presentation_id TEXT PRIMARY KEY,
  character_id TEXT NOT NULL REFERENCES characters(character_id),
  package_id TEXT NOT NULL,
  package_version TEXT NOT NULL,
  outfit_id TEXT,
  confirmed_at TEXT,
  FOREIGN KEY(package_id, package_version)
    REFERENCES asset_packages(package_id, package_version)
);
CREATE TABLE event_outbox (
  event_id TEXT PRIMARY KEY,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  created_at TEXT NOT NULL,
  published_at TEXT,
  retry_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX idx_outbox_unpublished ON event_outbox(published_at, created_at);
CREATE TABLE event_consumers (
  consumer_id TEXT NOT NULL,
  event_id TEXT NOT NULL,
  consumed_at TEXT NOT NULL,
  PRIMARY KEY(consumer_id, event_id)
);
CREATE TABLE deletion_tombstones (
  tombstone_id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES owners(owner_id),
  target_type TEXT NOT NULL,
  target_id TEXT NOT NULL,
  deletion_scope TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(owner_id, target_type, target_id, deletion_scope)
);

-- FTS5 is optional at runtime; create only after confirming the SQLite build includes it.
-- CREATE VIRTUAL TABLE memory_fts USING fts5(memory_id UNINDEXED, content, tokenize='unicode61');
