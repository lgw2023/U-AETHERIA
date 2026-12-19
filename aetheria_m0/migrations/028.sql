-- Scope ids retain the original conversation and permission stamps even after a switch.
CREATE TABLE memory_batches (
    attempt_id TEXT PRIMARY KEY, grant_id TEXT NOT NULL REFERENCES continuous_grants(id),
    binding_hash TEXT NOT NULL, model TEXT NOT NULL, budget_day TEXT NOT NULL,
    admitted_at INTEGER NOT NULL, sent_at INTEGER, state TEXT NOT NULL,
    CHECK(state<>'done' OR sent_at IS NOT NULL)
) STRICT;
CREATE INDEX batch_usage ON memory_batches(budget_day);
CREATE UNIQUE INDEX batch_single ON memory_batches(state) WHERE state='running';

CREATE TABLE memory_inbox (
    source_event_id TEXT PRIMARY KEY REFERENCES experience_sources(source_event_id),
    scope_id TEXT NOT NULL REFERENCES cognition_scopes(id),
    grant_id TEXT NOT NULL REFERENCES continuous_grants(id),
    source_hash TEXT NOT NULL, finished_at INTEGER NOT NULL, quiet_since INTEGER NOT NULL, expires_at INTEGER NOT NULL,
    state TEXT NOT NULL, batch_id TEXT REFERENCES memory_batches(attempt_id), source_no INTEGER,
    UNIQUE(batch_id,source_no),
    CHECK((batch_id IS NULL)=(source_no IS NULL) AND source_no BETWEEN 1 AND 4)
) STRICT;
CREATE INDEX batch_due ON memory_inbox(grant_id,scope_id,finished_at) WHERE state='pending';
CREATE TRIGGER batch_scope BEFORE INSERT ON memory_inbox
WHEN NOT EXISTS (
    SELECT 1 FROM cognition_scopes s JOIN continuous_grants g ON g.scope_id=s.id
    JOIN experience_sources x USING(owner_id,character_id,conversation_id)
    WHERE s.id=NEW.scope_id AND g.id=NEW.grant_id AND g.enabled=1 AND s.mode='local'
      AND x.source_event_id=NEW.source_event_id AND x.history_seq>max(s.after_seq,g.after_seq)
      AND json_extract(g.binding,'$.discovery_rules')='memory_batch_v1')
BEGIN SELECT RAISE(ABORT,'batch authority'); END;
CREATE TRIGGER batch_revoke AFTER UPDATE OF enabled ON continuous_grants WHEN NEW.enabled=0
BEGIN
    UPDATE memory_inbox SET state='revoked' WHERE grant_id=NEW.id AND state='pending';
END;

CREATE UNIQUE INDEX batch_version ON memory_versions(memory_id,version);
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

DROP VIEW candidate_sources;
CREATE VIEW candidate_sources AS
 SELECT owner_id,character_id,evidence_id,candidate_id,extractor,model,rules_version,explicit_request FROM memory_extractions WHERE candidate_id IS NOT NULL
 UNION ALL SELECT e.owner_id,e.character_id,r.evidence_id,r.candidate_id,'memory_extraction',r.model,r.rules_version,0
 FROM model_memory_results r JOIN memory_evidence e ON e.id=r.evidence_id WHERE r.candidate_id IS NOT NULL
 UNION ALL SELECT owner_id,character_id,evidence_id,candidate_id,'role_observation','none',rules_version,1 FROM role_observations
 UNION ALL SELECT e.owner_id,e.character_id,r.evidence_id,r.candidate_id,'memory_extraction',b.model,'memory_batch_v1',0
 FROM memory_batch_items r JOIN memory_evidence e ON e.id=r.evidence_id JOIN memory_batches b ON b.attempt_id=r.batch_id
 WHERE r.candidate_id IS NOT NULL AND r.decision<>'duplicate';

-- Spent sources and results are immutable. A pending row can only be
-- released before transport admission. Shared evidence is never a block key.
CREATE TRIGGER batch_sealed BEFORE UPDATE ON memory_inbox WHEN OLD.state='done'
BEGIN SELECT RAISE(ABORT,'consumed batch source'); END;
CREATE TRIGGER batch_no_requeue BEFORE UPDATE OF batch_id,source_no ON memory_inbox
WHEN EXISTS (SELECT 1 FROM memory_batches WHERE attempt_id=OLD.batch_id AND sent_at IS NOT NULL)
BEGIN SELECT RAISE(ABORT,'spent batch source'); END;
CREATE TRIGGER batch_no_replay BEFORE DELETE ON memory_inbox WHEN OLD.batch_id IS NOT NULL
BEGIN SELECT RAISE(ABORT,'spent batch source'); END;
CREATE TRIGGER batch_no_replace BEFORE INSERT ON memory_inbox
WHEN EXISTS (SELECT 1 FROM memory_inbox WHERE source_event_id=NEW.source_event_id AND batch_id IS NOT NULL)
BEGIN SELECT RAISE(ABORT,'spent batch source'); END;
CREATE TRIGGER batch_committed BEFORE UPDATE ON memory_batches WHEN OLD.state<>'running'
BEGIN SELECT RAISE(ABORT,'sealed batch'); END;
CREATE TRIGGER batch_item_sealed BEFORE UPDATE ON memory_batch_items
BEGIN SELECT RAISE(ABORT,'sealed batch item'); END;
CREATE TRIGGER batch_item_retained BEFORE DELETE ON memory_batch_items
BEGIN SELECT RAISE(ABORT,'sealed batch item'); END;
