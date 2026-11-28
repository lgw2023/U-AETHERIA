-- Preserve rowid, which is the displayed number and a provenance reference.
ALTER TABLE conversations ADD COLUMN title TEXT;
ALTER TABLE conversations ADD COLUMN metadata_revision INTEGER NOT NULL DEFAULT 1 CHECK (metadata_revision > 0);
CREATE INDEX conversations_by_state ON conversations(owner_id,character_id,state,id);

CREATE TABLE conversation_receipts (
    owner_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN (
        'conversation_create_receipted', 'conversation_rename_receipted',
        'conversation_archive_receipted', 'conversation_restore_receipted'
    )),
    digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    result TEXT NOT NULL,
    FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id),
    PRIMARY KEY(owner_id,request_key)
);
