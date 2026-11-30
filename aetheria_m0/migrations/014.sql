ALTER TABLE conversations ADD COLUMN context_generation INTEGER NOT NULL DEFAULT 1 CHECK(context_generation > 0);
ALTER TABLE conversations ADD COLUMN context_boundary INTEGER NOT NULL DEFAULT 0 CHECK(context_boundary >= 0);
ALTER TABLE conversation_turns ADD COLUMN context_generation INTEGER NOT NULL DEFAULT 1 CHECK(context_generation > 0);

-- Assign the generation at acceptance under the same SQLite write lock as the user entry.
CREATE TRIGGER conversation_turn_admitted AFTER INSERT ON conversation_turns
BEGIN
    UPDATE conversation_turns SET context_generation=(
        SELECT context_generation FROM conversations WHERE id=NEW.conversation_id
    ) WHERE rowid=NEW.rowid;
END;

ALTER TABLE conversation_receipts RENAME TO conversation_receipts_v12;
CREATE TABLE conversation_receipts (
    owner_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN (
        'conversation_create_receipted', 'conversation_rename_receipted',
        'conversation_archive_receipted', 'conversation_restore_receipted', 'conversation_reset_context'
    )),
    digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    result TEXT NOT NULL,
    FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id),
    PRIMARY KEY(owner_id,request_key)
);
INSERT INTO conversation_receipts(rowid,owner_id,request_key,method,digest,character_id,conversation_id,result)
SELECT rowid,owner_id,request_key,method,digest,character_id,conversation_id,result FROM conversation_receipts_v12;
DROP TABLE conversation_receipts_v12;
