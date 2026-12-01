ALTER TABLE proactive_settings ADD COLUMN content_mode TEXT NOT NULL DEFAULT 'local'
    CHECK(content_mode IN ('local','model'));
ALTER TABLE proactive_events ADD COLUMN content_mode TEXT NOT NULL DEFAULT 'local'
    CHECK(content_mode IN ('local','model'));

CREATE TABLE proactive_domain (salt BLOB NOT NULL);
INSERT INTO proactive_domain VALUES(randomblob(32));

-- The allowance follows the reviewed recipient even after switching content mode.
CREATE TABLE proactive_grants (
    grant_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    binding TEXT NOT NULL,
    fields TEXT NOT NULL,
    max_calls INTEGER NOT NULL CHECK(max_calls BETWEEN 1 AND 8),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
ALTER TABLE proactive_settings ADD COLUMN grant_id TEXT REFERENCES proactive_grants(grant_id);

-- Keep admission identity and settlement independently of the 256 delivery rows.
CREATE TABLE proactive_attempts (
    event_id TEXT PRIMARY KEY,
    attempt_id TEXT UNIQUE NOT NULL,
    grant_id TEXT NOT NULL REFERENCES proactive_grants(grant_id),
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    permission_version INTEGER NOT NULL,
    conversation_version INTEGER NOT NULL,
    context_generation INTEGER NOT NULL,
    settings_version INTEGER NOT NULL,
    surface_id TEXT NOT NULL,
    lease_since INTEGER NOT NULL,
    lease_until INTEGER NOT NULL,
    input_hash TEXT NOT NULL,
    evidence_hash TEXT NOT NULL,
    categories TEXT NOT NULL,
    admitted_at INTEGER NOT NULL,
    sent_at INTEGER,
    generation TEXT NOT NULL DEFAULT 'admitted',
    delivery TEXT NOT NULL DEFAULT 'pending',
    outcome TEXT,
    displayed_at INTEGER,
    settled_at INTEGER
);
CREATE INDEX proactive_attempt_usage ON proactive_attempts(grant_id);
CREATE TRIGGER proactive_attempt_delivery AFTER UPDATE OF status ON proactive_events
WHEN NEW.content_mode='model'
BEGIN
    UPDATE proactive_attempts SET delivery=NEW.status, outcome=NEW.outcome,
        displayed_at=NEW.displayed_at,settled_at=NEW.settled_at WHERE event_id=NEW.event_id;
END;
