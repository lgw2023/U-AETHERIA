ALTER TABLE identity_receipts RENAME TO identity_receipts_v9;
CREATE TABLE identity_receipts (
    owner_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('character_create','character_edit','character_copy','character_archive','character_restore')),
    digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    result TEXT NOT NULL,
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    PRIMARY KEY (owner_id, request_key)
);
INSERT INTO identity_receipts SELECT * FROM identity_receipts_v9;
DROP TABLE identity_receipts_v9;
