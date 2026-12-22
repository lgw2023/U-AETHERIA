-- Offline downgrade only if all sealed items fit v30. Never discard overflow.
BEGIN IMMEDIATE;
CREATE TEMP TABLE supported (v INTEGER CHECK(v=31), high INTEGER CHECK(high<=6));
INSERT INTO supported SELECT user_version,(SELECT max(item_no) FROM memory_batch_items) FROM pragma_user_version;
DROP TABLE supported;
-- Rebuild under the original name inside the caller's transaction.
-- Preserve rowids and dependent views. Install admission guards after copying sealed rows.
CREATE TEMP TABLE sealed_items AS SELECT rowid AS original_rowid,* FROM memory_batch_items;
DROP TABLE memory_batch_items;
CREATE TABLE memory_batch_items (
    batch_id TEXT NOT NULL, item_no INTEGER NOT NULL CHECK(item_no BETWEEN 1 AND 6),
    source_no INTEGER NOT NULL, evidence_id TEXT NOT NULL REFERENCES memory_evidence(id),
    stance TEXT NOT NULL, decision TEXT NOT NULL CHECK(decision IN ('candidate','conflict','duplicate','ambiguous')),
    candidate_id TEXT REFERENCES memory_candidates(id),
    memory_id TEXT, version INTEGER,
    PRIMARY KEY(batch_id,item_no),
    FOREIGN KEY(batch_id,source_no) REFERENCES memory_inbox(batch_id,source_no),
    FOREIGN KEY(memory_id,version) REFERENCES memory_versions(memory_id,version),
    CHECK((memory_id IS NULL)=(version IS NULL)),
    CHECK(candidate_id IS NOT NULL OR (decision='duplicate' AND memory_id IS NOT NULL))
) STRICT;
INSERT INTO memory_batch_items(rowid,batch_id,item_no,source_no,evidence_id,stance,decision,candidate_id,memory_id,version)
 SELECT * FROM sealed_items;
DROP TABLE sealed_items;
CREATE INDEX batch_evidence ON memory_batch_items(evidence_id);
CREATE INDEX batch_candidate ON memory_batch_items(candidate_id);
CREATE INDEX batch_match ON memory_batch_items(memory_id,version);
CREATE TRIGGER batch_item_scope BEFORE INSERT ON memory_batch_items
WHEN NOT EXISTS (
    SELECT 1 FROM memory_inbox n JOIN memory_evidence e USING(source_event_id)
    JOIN memory_batches b ON b.attempt_id=n.batch_id
    WHERE (n.batch_id,n.source_no,e.id)=(NEW.batch_id,NEW.source_no,NEW.evidence_id)
      AND b.sent_at IS NOT NULL AND b.state='running' AND n.state='running'
      AND (NEW.candidate_id IS NULL OR EXISTS (SELECT 1 FROM memory_candidates c WHERE
           (c.owner_id,c.character_id,c.id)=(e.owner_id,e.character_id,NEW.candidate_id)))
      AND (NEW.memory_id IS NULL OR EXISTS (SELECT 1 FROM memory_items i WHERE
           (i.owner_id,i.character_id,i.id)=(e.owner_id,e.character_id,NEW.memory_id))))
BEGIN SELECT RAISE(ABORT,'batch evidence'); END;

CREATE TRIGGER batch_item_sealed BEFORE UPDATE ON memory_batch_items
BEGIN SELECT RAISE(ABORT,'sealed batch item'); END;
CREATE TRIGGER batch_item_retained BEFORE DELETE ON memory_batch_items
BEGIN SELECT RAISE(ABORT,'sealed batch item'); END;
PRAGMA user_version=30;
COMMIT;
