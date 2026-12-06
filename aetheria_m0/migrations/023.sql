-- One explicitly approved use per conversation. The offered ID survives ledger pruning.
CREATE TABLE proactive_followups (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    permission_version INTEGER NOT NULL,
    conversation_version INTEGER NOT NULL,
    context_generation INTEGER NOT NULL,
    memory_id TEXT NOT NULL,
    memory_version INTEGER NOT NULL,
    authorized_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    offered_event_id TEXT,
    PRIMARY KEY(owner_id, character_id, conversation_id),
    FOREIGN KEY(owner_id, character_id, conversation_id) REFERENCES conversations(owner_id, character_id, id),
    FOREIGN KEY(owner_id, character_id, memory_id, memory_version)
        REFERENCES memory_versions(owner_id, character_id, memory_id, version)
);
