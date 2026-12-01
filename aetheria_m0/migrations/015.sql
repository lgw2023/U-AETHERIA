CREATE TABLE proactive_settings (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    enabled INTEGER NOT NULL,
    frequency TEXT NOT NULL,
    quiet_start INTEGER,
    quiet_end INTEGER,
    paused_until INTEGER,
    next_due INTEGER,
    PRIMARY KEY(owner_id, character_id),
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, id)
);
CREATE TABLE proactive_receipts (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    digest TEXT NOT NULL,
    result TEXT NOT NULL,
    PRIMARY KEY(owner_id, request_key),
    FOREIGN KEY(owner_id, character_id, conversation_id) REFERENCES conversations(owner_id, character_id, id)
);
CREATE TABLE proactive_events (
    event_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    permission_version INTEGER NOT NULL,
    conversation_version INTEGER NOT NULL,
    context_generation INTEGER NOT NULL,
    settings_version INTEGER NOT NULL,
    surface_id TEXT NOT NULL,
    policy_version INTEGER NOT NULL,
    reason TEXT NOT NULL,
    message TEXT,
    due_at INTEGER NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','claimed','displayed','closed','continued','expired','suppressed')),
    outcome TEXT,
    displayed_at INTEGER,
    settled_at INTEGER,
    stages TEXT,
    FOREIGN KEY(owner_id, character_id, conversation_id) REFERENCES conversations(owner_id, character_id, id)
);
CREATE INDEX proactive_events_character ON proactive_events(owner_id, character_id);
CREATE UNIQUE INDEX proactive_single_delivery ON proactive_events((1))
WHERE status IN ('pending','claimed','displayed');

CREATE TRIGGER proactive_character_fence AFTER UPDATE OF state,permission_version ON characters
WHEN NEW.state<>OLD.state OR NEW.permission_version<>OLD.permission_version
BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='character_changed',
      settled_at=CAST(strftime('%s','now') AS INTEGER)*1000
      WHERE owner_id=NEW.owner_id AND character_id=NEW.id AND status IN ('pending','claimed','displayed');
    UPDATE proactive_settings SET enabled=0, version=version+1, paused_until=NULL, next_due=NULL
      WHERE owner_id=NEW.owner_id AND character_id=NEW.id AND enabled=1;
END;

CREATE TRIGGER proactive_conversation_fence AFTER UPDATE OF state,version,context_generation ON conversations
WHEN NEW.state<>OLD.state OR NEW.version<>OLD.version OR NEW.context_generation<>OLD.context_generation
BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='conversation_changed',
      settled_at=CAST(strftime('%s','now') AS INTEGER)*1000
      WHERE (owner_id,character_id,conversation_id)=(NEW.owner_id,NEW.character_id,NEW.id)
      AND status IN ('pending','claimed','displayed');
END;
