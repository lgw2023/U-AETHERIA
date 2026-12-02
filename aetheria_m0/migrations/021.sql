CREATE TABLE cognition_scopes (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, character_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
 permission_version INTEGER NOT NULL, conversation_version INTEGER NOT NULL, context_generation INTEGER NOT NULL,
 mode TEXT NOT NULL CHECK(mode IN ('local','paused','closed')), after_seq INTEGER NOT NULL,
 opened_at INTEGER NOT NULL, actor_id TEXT NOT NULL REFERENCES actors(id),
 FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id)
);
CREATE UNIQUE INDEX cognition_current ON cognition_scopes(owner_id) WHERE mode!='closed';
CREATE INDEX cognition_scoped ON cognition_scopes(conversation_id,mode);
CREATE TABLE continuous_grants (
 id TEXT PRIMARY KEY, scope_id TEXT NOT NULL REFERENCES cognition_scopes(id), binding_hash TEXT NOT NULL,
 binding TEXT NOT NULL, max_calls INTEGER NOT NULL CHECK(max_calls BETWEEN 1 AND 8),
 starts_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, after_seq INTEGER NOT NULL,
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
);
CREATE UNIQUE INDEX continuous_enabled ON continuous_grants(scope_id) WHERE enabled=1;
CREATE TABLE cognition_opportunities (
 source_event_id TEXT PRIMARY KEY REFERENCES experience_sources(source_event_id),
 scope_id TEXT NOT NULL REFERENCES cognition_scopes(id), character_id TEXT NOT NULL REFERENCES characters(id),
 kind TEXT NOT NULL, topic TEXT NOT NULL, rules TEXT NOT NULL, source_hash TEXT NOT NULL,
 created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, status TEXT NOT NULL,
 grant_id TEXT REFERENCES continuous_grants(id)
);
CREATE INDEX cognition_queue ON cognition_opportunities(character_id,created_at) WHERE status='pending';
CREATE INDEX cognition_scope_queue ON cognition_opportunities(scope_id,created_at) WHERE status='pending';
CREATE INDEX cognition_history ON cognition_opportunities(scope_id,created_at DESC);
CREATE TABLE continuous_attempts (
 request_key TEXT PRIMARY KEY, attempt_id TEXT NOT NULL UNIQUE, grant_id TEXT NOT NULL REFERENCES continuous_grants(id),
 source_event_id TEXT NOT NULL UNIQUE REFERENCES cognition_opportunities(source_event_id), input_hash TEXT NOT NULL,
 host_epoch TEXT NOT NULL, status TEXT NOT NULL, admitted_at INTEGER NOT NULL, sent_at INTEGER
);
CREATE INDEX continuous_spend ON continuous_attempts(grant_id);
CREATE INDEX continuous_interval ON continuous_attempts(admitted_at DESC);
CREATE INDEX continuous_sent_interval ON continuous_attempts(sent_at DESC) WHERE sent_at IS NOT NULL;
CREATE INDEX continuous_running ON continuous_attempts(status) WHERE status='admitted';
CREATE TABLE continuous_results (
 evidence_id TEXT PRIMARY KEY REFERENCES memory_evidence(id), attempt_id TEXT UNIQUE NOT NULL REFERENCES continuous_attempts(attempt_id),
 candidate_id TEXT REFERENCES memory_candidates(id), model TEXT NOT NULL, rules_version TEXT NOT NULL,
 quote TEXT, proposed_value TEXT, qualifiers TEXT
);
CREATE INDEX continuous_candidates ON continuous_results(candidate_id);
CREATE VIEW model_memory_results AS SELECT * FROM assisted_results UNION ALL SELECT * FROM continuous_results;
DROP VIEW candidate_sources;
CREATE VIEW candidate_sources AS
 SELECT owner_id,character_id,evidence_id,candidate_id,extractor,model,rules_version,explicit_request FROM memory_extractions WHERE candidate_id IS NOT NULL
 UNION ALL SELECT e.owner_id,e.character_id,r.evidence_id,r.candidate_id,'memory_extraction',r.model,r.rules_version,0
 FROM model_memory_results r JOIN memory_evidence e ON e.id=r.evidence_id WHERE r.candidate_id IS NOT NULL
 UNION ALL SELECT owner_id,character_id,evidence_id,candidate_id,'role_observation','none',rules_version,1 FROM role_observations;
CREATE TABLE growth_dismissals (
 scope_id TEXT NOT NULL REFERENCES cognition_scopes(id), signature TEXT NOT NULL, dismissed_at INTEGER NOT NULL,
 PRIMARY KEY(scope_id,signature)
);
CREATE INDEX growth_dismissed ON growth_dismissals(signature);
CREATE TABLE growth_reviews (
 signature TEXT PRIMARY KEY, attempt_id TEXT NOT NULL UNIQUE REFERENCES reflection_attempts(attempt_id)
);
CREATE TRIGGER cognition_retire AFTER UPDATE OF mode ON cognition_scopes WHEN NEW.mode IN ('closed','paused')
BEGIN
 UPDATE cognition_opportunities SET status=NEW.mode WHERE scope_id=NEW.id AND status='pending';
 UPDATE continuous_attempts SET status=NEW.mode WHERE status='admitted' AND grant_id IN (SELECT id FROM continuous_grants WHERE scope_id=NEW.id);
 UPDATE continuous_grants SET enabled=0 WHERE scope_id=NEW.id AND NEW.mode='closed';
END;
CREATE TRIGGER cognition_retire_character AFTER UPDATE OF state,permission_version ON characters
 WHEN OLD.state<>NEW.state OR OLD.permission_version<>NEW.permission_version
 BEGIN UPDATE cognition_scopes SET mode='closed' WHERE character_id=NEW.id AND mode!='closed'; END;
CREATE TRIGGER cognition_retire_conversation AFTER UPDATE OF state,version,context_generation ON conversations
 WHEN OLD.state<>NEW.state OR OLD.version<>NEW.version OR OLD.context_generation<>NEW.context_generation
 BEGIN UPDATE cognition_scopes SET mode='closed' WHERE conversation_id=NEW.id AND mode!='closed'; END;
CREATE TRIGGER continuous_chat_priority AFTER INSERT ON queue
 BEGIN UPDATE continuous_attempts SET status='chat_priority' WHERE status='admitted'; END;
CREATE TRIGGER continuous_end AFTER UPDATE OF status ON continuous_attempts WHEN OLD.status='admitted'
 BEGIN UPDATE cognition_opportunities SET status=NEW.status WHERE source_event_id=NEW.source_event_id; END;
CREATE TRIGGER cognition_manual_observation AFTER INSERT ON role_observations
 BEGIN UPDATE cognition_opportunities SET status='owner_review' WHERE status='pending' AND source_event_id=(
   SELECT source_event_id FROM memory_evidence WHERE id=NEW.evidence_id); END;
CREATE TRIGGER cognition_manual_extraction AFTER INSERT ON memory_extractions WHEN NEW.candidate_id IS NOT NULL
 BEGIN UPDATE cognition_opportunities SET status='owner_review' WHERE status='pending' AND source_event_id=(
   SELECT source_event_id FROM memory_evidence WHERE id=NEW.evidence_id); END;
CREATE TRIGGER cognition_assisted_result AFTER INSERT ON assisted_results
 BEGIN UPDATE cognition_opportunities SET status='owner_extraction' WHERE status='pending' AND source_event_id=(
   SELECT source_event_id FROM memory_evidence WHERE id=NEW.evidence_id); END;
CREATE TRIGGER continuous_revoke AFTER UPDATE OF enabled ON continuous_grants WHEN NEW.enabled=0
 BEGIN
 UPDATE continuous_attempts SET status='revoked' WHERE grant_id=NEW.id AND status='admitted';
 UPDATE cognition_opportunities SET status='revoked' WHERE grant_id=NEW.id AND status='pending';
 END;
