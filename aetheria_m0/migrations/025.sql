CREATE TABLE local_auto_followup_plans (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    plan_key TEXT NOT NULL,
    permission_version INTEGER NOT NULL,
    conversation_version INTEGER NOT NULL,
    context_generation INTEGER NOT NULL,
    authorized_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK(expires_at=authorized_at+604800000),
    state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','revoked','replaced','invalid','expired')),
    PRIMARY KEY(owner_id, character_id, plan_key),
    FOREIGN KEY(owner_id, character_id, conversation_id) REFERENCES conversations(owner_id, character_id, id)
);
CREATE UNIQUE INDEX local_auto_followup_active
    ON local_auto_followup_plans(owner_id,character_id) WHERE state='active';
CREATE INDEX local_auto_followup_plan_expiry
    ON local_auto_followup_plans(expires_at) WHERE state='active';
CREATE INDEX local_auto_followup_by_conversation
    ON local_auto_followup_plans(owner_id,character_id,conversation_id);

-- Admission and its terminal receipt survive pruning the delivery ledger.
CREATE TABLE local_auto_followup_items (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    plan_key TEXT NOT NULL,
    position INTEGER NOT NULL CHECK(position BETWEEN 1 AND 3),
    memory_id TEXT NOT NULL,
    memory_version INTEGER NOT NULL,
    topic TEXT NOT NULL CHECK(topic IN ('preference.drink','preference.food','interest.reading')),
    expires_at INTEGER NOT NULL,
    retired TEXT CHECK(retired IN ('revoked','invalid','expired')),
    event_id TEXT UNIQUE,
    admitted_at INTEGER,
    delivery TEXT CHECK(delivery IN ('pending','claimed','displayed','closed','continued','expired','suppressed')),
    outcome TEXT,
    displayed_at INTEGER,
    settled_at INTEGER,
    CHECK((event_id IS NULL)=(admitted_at IS NULL) AND (event_id IS NULL)=(delivery IS NULL)),
    PRIMARY KEY(owner_id,character_id,plan_key,position),
    UNIQUE(owner_id,character_id,plan_key,topic),
    UNIQUE(owner_id,character_id,plan_key,memory_id,memory_version),
    FOREIGN KEY(owner_id,character_id,plan_key) REFERENCES local_auto_followup_plans(owner_id,character_id,plan_key),
    FOREIGN KEY(owner_id,character_id,memory_id,memory_version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version)
);
CREATE UNIQUE INDEX local_auto_followup_consumed_version
    ON local_auto_followup_items(owner_id,character_id,memory_id,memory_version) WHERE event_id IS NOT NULL;
CREATE INDEX local_auto_followup_cooldown
    ON local_auto_followup_items(owner_id,character_id,admitted_at) WHERE event_id IS NOT NULL;
CREATE INDEX local_auto_followup_item_expiry
    ON local_auto_followup_items(expires_at) WHERE retired IS NULL;

CREATE TRIGGER local_auto_followup_delivery AFTER UPDATE OF status ON proactive_events
WHEN NEW.reason='memory_auto_followup'
BEGIN
    UPDATE local_auto_followup_items SET delivery=NEW.status, outcome=NEW.outcome,
        displayed_at=NEW.displayed_at, settled_at=NEW.settled_at WHERE event_id=NEW.event_id;
END;

CREATE TRIGGER local_auto_followup_settings_fence AFTER UPDATE OF enabled,content_mode ON proactive_settings
WHEN NEW.enabled=0 OR NEW.content_mode<>'local'
BEGIN
    UPDATE local_auto_followup_plans SET state='invalid'
    WHERE (owner_id,character_id)=(NEW.owner_id,NEW.character_id) AND state='active';
END;
CREATE TRIGGER local_auto_followup_conversation_fence AFTER UPDATE OF state,version,context_generation ON conversations
WHEN NEW.state<>OLD.state OR NEW.version<>OLD.version OR NEW.context_generation<>OLD.context_generation
BEGIN
    UPDATE local_auto_followup_plans SET state='invalid'
    WHERE (owner_id,character_id,conversation_id)=(NEW.owner_id,NEW.character_id,NEW.id) AND state='active';
END;
CREATE INDEX local_auto_followup_live_memory
    ON local_auto_followup_items(owner_id,character_id,memory_id,memory_version) WHERE retired IS NULL;
CREATE TRIGGER local_auto_followup_source_fence AFTER INSERT ON memory_invalidations
BEGIN
    UPDATE local_auto_followup_items SET retired='invalid'
    WHERE (owner_id,character_id,memory_id,memory_version)=(NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version)
      AND retired IS NULL;
END;
