-- Add a scoped product model alongside the native execution ledger. A missing
-- conversation_turns row intentionally leaves a v2 operation legacy/unassigned.
CREATE TABLE owners (
    id TEXT PRIMARY KEY,
    local_slot INTEGER NOT NULL UNIQUE CHECK (local_slot=1),
    created_at INTEGER NOT NULL
);
CREATE TABLE characters (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    state TEXT NOT NULL CHECK (state IN ('active','archived')),
    permission_version INTEGER NOT NULL DEFAULT 1 CHECK (permission_version>0),
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,id)
);
CREATE TABLE character_profiles (
    character_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version>0),
    display_name TEXT NOT NULL,
    description TEXT NOT NULL,
    language TEXT NOT NULL,
    model_ref TEXT,
    outfit_ref TEXT,
    updated_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE TABLE actors (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    character_id TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('owner','character','agent')),
    CHECK ((kind='owner')=(character_id IS NULL)),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    UNIQUE(owner_id,id),
    UNIQUE(owner_id,character_id,kind)
);
CREATE UNIQUE INDEX actors_one_owner ON actors(owner_id) WHERE kind='owner';
CREATE TABLE conversations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('active','archived')),
    version INTEGER NOT NULL DEFAULT 1 CHECK (version>0),
    created_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    UNIQUE(owner_id,character_id,id)
);
CREATE TABLE conversation_contexts (
    session TEXT PRIMARY KEY REFERENCES context_builds(session),
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id),
    UNIQUE(session,owner_id,character_id,conversation_id)
);
CREATE TABLE conversation_turns (
    id TEXT PRIMARY KEY,
    operation TEXT NOT NULL UNIQUE REFERENCES operations(id),
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    interrupt INTEGER NOT NULL CHECK (interrupt IN (0,1)),
    context_session TEXT UNIQUE,
    withdrawn_at INTEGER,
    FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id),
    FOREIGN KEY(context_session,owner_id,character_id,conversation_id)
        REFERENCES conversation_contexts(session,owner_id,character_id,conversation_id),
    UNIQUE(owner_id,character_id,conversation_id,id,operation)
);
CREATE INDEX conversation_turns_scope ON conversation_turns(owner_id,character_id,conversation_id,operation);
CREATE INDEX conversation_history_operation_seq ON conversation_history(operation,seq);
CREATE UNIQUE INDEX conversation_history_source ON conversation_history(seq,operation);
CREATE TABLE experience_sources (
    source_event_id TEXT PRIMARY KEY,
    message_id TEXT UNIQUE,
    history_seq INTEGER NOT NULL UNIQUE,
    operation TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    subject_actor_id TEXT,
    conversation_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    occurred_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    timestamp_source TEXT NOT NULL CHECK (timestamp_source IN ('core_received','dsh_event')),
    FOREIGN KEY(history_seq,operation) REFERENCES conversation_history(seq,operation),
    FOREIGN KEY(owner_id,character_id,conversation_id,turn_id,operation)
        REFERENCES conversation_turns(owner_id,character_id,conversation_id,id,operation),
    FOREIGN KEY(owner_id,actor_id) REFERENCES actors(owner_id,id),
    FOREIGN KEY(owner_id,subject_actor_id) REFERENCES actors(owner_id,id)
);
CREATE INDEX experience_sources_operation ON experience_sources(operation,history_seq);
CREATE TRIGGER experience_sources_scope BEFORE INSERT ON experience_sources
WHEN EXISTS (SELECT 1 FROM actors WHERE id IN (NEW.actor_id,NEW.subject_actor_id)
      AND character_id IS NOT NULL AND character_id<>NEW.character_id)
    OR NOT EXISTS (SELECT 1 FROM conversation_history WHERE seq=NEW.history_seq
        AND ((kind IN ('user','assistant') AND NEW.message_id IS NOT NULL)
          OR (kind='tool_result' AND NEW.message_id IS NULL)))
BEGIN
    SELECT RAISE(ABORT,'experience actor out of scope');
END;
CREATE TRIGGER experience_sources_immutable BEFORE UPDATE ON experience_sources
BEGIN
    SELECT RAISE(ABORT,'experience source is immutable');
END;
CREATE TRIGGER actors_identity_immutable BEFORE UPDATE ON actors
BEGIN
    SELECT RAISE(ABORT,'actor identity is immutable');
END;

INSERT INTO owners VALUES (lower(hex(randomblob(16))),1,CAST(strftime('%s','now') AS INTEGER)*1000);
INSERT INTO actors SELECT lower(hex(randomblob(16))),id,NULL,'owner' FROM owners;
