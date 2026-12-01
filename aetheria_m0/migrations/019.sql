-- Explicit assisted extraction, independent of local no-signal decisions.
CREATE TABLE extraction_grants (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, character_id TEXT NOT NULL,
 binding_hash TEXT NOT NULL, binding TEXT NOT NULL, budget_id TEXT NOT NULL,
 max_calls INTEGER NOT NULL CHECK(max_calls BETWEEN 1 AND 8), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE UNIQUE INDEX extraction_enabled ON extraction_grants(owner_id,character_id) WHERE enabled=1;
CREATE INDEX extraction_budget ON extraction_grants(budget_id);
CREATE TABLE extraction_attempts (
 request_key TEXT PRIMARY KEY, attempt_id TEXT NOT NULL UNIQUE, grant_id TEXT NOT NULL REFERENCES extraction_grants(id),
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL, conversation_id TEXT NOT NULL, source_event_id TEXT NOT NULL,
 start INTEGER NOT NULL, end INTEGER NOT NULL, source_hash TEXT NOT NULL, input_hash TEXT NOT NULL, renderer_pid INTEGER NOT NULL,
 permission_version INTEGER NOT NULL, conversation_version INTEGER NOT NULL, context_generation INTEGER NOT NULL,
 preview TEXT NOT NULL, status TEXT NOT NULL, admitted_at INTEGER NOT NULL, sent_at INTEGER,
 FOREIGN KEY(owner_id,character_id,source_event_id) REFERENCES experience_sources(owner_id,character_id,source_event_id),
 FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id)
);
CREATE INDEX extraction_spend ON extraction_attempts(grant_id);
CREATE INDEX extraction_source ON extraction_attempts(source_event_id);
CREATE TABLE assisted_results (
 evidence_id TEXT PRIMARY KEY REFERENCES memory_evidence(id), attempt_id TEXT UNIQUE NOT NULL REFERENCES extraction_attempts(attempt_id),
 candidate_id TEXT REFERENCES memory_candidates(id), model TEXT NOT NULL, rules_version TEXT NOT NULL,
 quote TEXT, proposed_value TEXT, qualifiers TEXT
);
CREATE INDEX assisted_candidates ON assisted_results(candidate_id);
CREATE VIEW candidate_sources AS
 SELECT owner_id,character_id,evidence_id,candidate_id,extractor,model,rules_version,explicit_request FROM memory_extractions WHERE candidate_id IS NOT NULL
 UNION ALL SELECT e.owner_id,e.character_id,r.evidence_id,r.candidate_id,'memory_extraction',r.model,r.rules_version,0
 FROM assisted_results r JOIN memory_evidence e ON e.id=r.evidence_id WHERE r.candidate_id IS NOT NULL;
CREATE TABLE assisted_versions (
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
 PRIMARY KEY(memory_id,version),
 FOREIGN KEY(owner_id,character_id,memory_id,version) REFERENCES memory_versions(owner_id,character_id,memory_id,version)
);
CREATE TABLE assisted_recall (
 memory_id TEXT NOT NULL, version INTEGER NOT NULL, receipt TEXT NOT NULL UNIQUE, recipient TEXT NOT NULL,
 binding_hash TEXT NOT NULL, permission_version INTEGER NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 PRIMARY KEY(memory_id,version), FOREIGN KEY(memory_id,version) REFERENCES assisted_versions(memory_id,version)
);

CREATE VIEW eligible_assisted_recall AS
 SELECT ar.* FROM assisted_recall ar JOIN assisted_versions av USING(memory_id,version)
 JOIN memory_versions v USING(owner_id,character_id,memory_id,version)
 JOIN characters c ON c.id=v.character_id
 WHERE ar.enabled=1 AND c.state='active' AND c.permission_version=ar.permission_version
 AND v.permission_version=ar.permission_version AND v.status='active'
 AND NOT EXISTS(SELECT 1 FROM memory_tombstones t WHERE t.memory_id=v.memory_id)
 AND NOT EXISTS(SELECT 1 FROM memory_source_links l JOIN memory_evidence e ON e.id=l.evidence_id
   JOIN experience_sources x USING(source_event_id) JOIN conversations cv ON cv.id=x.conversation_id
   WHERE (l.memory_id,l.version)=(v.memory_id,v.version) AND (e.permission_version<>ar.permission_version
     OR cv.state<>'active' OR EXISTS(SELECT 1 FROM memory_suppressed_turns s WHERE s.operation=x.operation)));
CREATE INDEX assisted_recall_enabled ON assisted_recall(enabled) WHERE enabled=1;
CREATE TRIGGER extraction_chat_priority AFTER INSERT ON queue
 BEGIN UPDATE extraction_attempts SET status='cancelled' WHERE status='admitted'; END;
CREATE INDEX extraction_pending ON extraction_attempts(status) WHERE status='admitted';
