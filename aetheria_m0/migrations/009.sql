CREATE TABLE identity_receipts (
    owner_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('character_create','character_edit')),
    digest TEXT NOT NULL,
    character_id TEXT NOT NULL,
    result TEXT NOT NULL,
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    PRIMARY KEY (owner_id, request_key)
);
