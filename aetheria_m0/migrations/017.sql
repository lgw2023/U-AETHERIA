-- No row means the existing schedule runs without contextual sensing.
CREATE TABLE proactive_idle_use (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    installation_id TEXT NOT NULL,
    permission_version INTEGER NOT NULL,
    conversation_version INTEGER NOT NULL,
    context_generation INTEGER NOT NULL,
    capture_version INTEGER NOT NULL,
    use_version INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('granted','paused','revoked','off')),
    expires_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id, character_id),
    FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id)
);
