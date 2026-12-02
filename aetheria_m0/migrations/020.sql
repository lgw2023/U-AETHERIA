CREATE TABLE role_observations (
 evidence_id TEXT PRIMARY KEY, candidate_id TEXT NOT NULL,
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL, confirmed_by TEXT NOT NULL,
 start INTEGER NOT NULL CHECK(start>=0), end INTEGER NOT NULL CHECK(end>start AND end-start<=180),
 quote TEXT NOT NULL CHECK(length(quote)=end-start), rules_version TEXT NOT NULL,
 FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES memory_candidates(owner_id,character_id,id),
 FOREIGN KEY(owner_id,character_id,evidence_id) REFERENCES memory_evidence(owner_id,character_id,id),
 FOREIGN KEY(owner_id,confirmed_by) REFERENCES actors(owner_id,id)
);
CREATE INDEX role_observations_candidate ON role_observations(candidate_id);
DROP VIEW candidate_sources;
CREATE VIEW candidate_sources AS
 SELECT owner_id,character_id,evidence_id,candidate_id,extractor,model,rules_version,explicit_request
 FROM memory_extractions WHERE candidate_id IS NOT NULL
 UNION ALL SELECT e.owner_id,e.character_id,r.evidence_id,r.candidate_id,'memory_extraction',r.model,r.rules_version,0
 FROM assisted_results r JOIN memory_evidence e ON e.id=r.evidence_id WHERE r.candidate_id IS NOT NULL
 UNION ALL SELECT owner_id,character_id,evidence_id,candidate_id,'role_observation','none',rules_version,1
 FROM role_observations;

CREATE TABLE reflection_grants (
 id TEXT PRIMARY KEY, owner_id TEXT NOT NULL, character_id TEXT NOT NULL,
 binding_hash TEXT NOT NULL, binding TEXT NOT NULL, budget_id TEXT NOT NULL,
 max_calls INTEGER NOT NULL CHECK(max_calls BETWEEN 1 AND 8), enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
 FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE UNIQUE INDEX reflection_enabled ON reflection_grants(owner_id,character_id) WHERE enabled=1;
CREATE INDEX reflection_budget ON reflection_grants(budget_id);
CREATE TABLE reflection_attempts (
 request_key TEXT PRIMARY KEY, attempt_id TEXT NOT NULL UNIQUE, grant_id TEXT NOT NULL REFERENCES reflection_grants(id),
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL, conversation_id TEXT NOT NULL, field_id TEXT NOT NULL REFERENCES persona_fields(id),
 persona_version INTEGER NOT NULL, renderer_pid INTEGER NOT NULL, selection TEXT NOT NULL, preview TEXT NOT NULL,
 input_hash TEXT NOT NULL, expires_at INTEGER, status TEXT NOT NULL, admitted_at INTEGER NOT NULL, sent_at INTEGER,
 candidate_id TEXT REFERENCES evolution_candidates(id),
 FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id),
 FOREIGN KEY(owner_id,character_id,persona_version) REFERENCES persona_versions(owner_id,character_id,version)
);
CREATE INDEX reflection_spend ON reflection_attempts(grant_id);
CREATE INDEX reflection_pending ON reflection_attempts(status) WHERE status='admitted';
CREATE TRIGGER reflection_chat_priority AFTER INSERT ON queue
 BEGIN UPDATE reflection_attempts SET status='cancelled' WHERE status='admitted'; END;
-- Every selected observation is a dependency. The model may cite a proper subset.
CREATE TABLE reflection_evidence_review (
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL, candidate_id TEXT NOT NULL, evidence_id TEXT NOT NULL,
 preview_number INTEGER NOT NULL CHECK(preview_number BETWEEN 1 AND 4),
 model_cited INTEGER NOT NULL CHECK(model_cited IN (0,1)),
 PRIMARY KEY(owner_id,character_id,candidate_id,evidence_id), UNIQUE(candidate_id,preview_number),
 FOREIGN KEY(owner_id,character_id,candidate_id,evidence_id)
   REFERENCES evolution_evidence(owner_id,character_id,candidate_id,evidence_id)
);
CREATE TABLE reflection_text_grants (
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL, field_id TEXT NOT NULL,
 origin_version INTEGER NOT NULL, receipt TEXT NOT NULL UNIQUE, binding_hash TEXT NOT NULL, content_hash TEXT NOT NULL,
 enabled INTEGER NOT NULL CHECK(enabled IN (0,1)), PRIMARY KEY(owner_id,character_id,field_id,origin_version),
 FOREIGN KEY(owner_id,character_id,origin_version,field_id) REFERENCES persona_field_values(owner_id,character_id,version,field_id)
);
CREATE INDEX reflection_text_enabled ON reflection_text_grants(enabled) WHERE enabled=1;

CREATE VIEW eligible_reflection_text AS
 SELECT g.* FROM reflection_text_grants g
 JOIN characters ch ON ch.id=g.character_id AND ch.state='active'
 JOIN persona_versions p ON (p.owner_id,p.character_id,p.version)=(g.owner_id,g.character_id,g.origin_version)
 JOIN evolution_candidates c ON c.id=p.candidate_id AND c.permission_version=ch.permission_version
 JOIN persona_field_values f ON (f.owner_id,f.character_id,f.field_id,f.origin_version)=
     (g.owner_id,g.character_id,g.field_id,g.origin_version)
 WHERE g.enabled=1 AND c.extractor='persona_reflection' AND c.status='accepted'
 AND f.version=(SELECT max(version) FROM persona_versions WHERE owner_id=g.owner_id AND character_id=g.character_id)
 AND NOT EXISTS(SELECT 1 FROM evolution_evidence r JOIN memory_versions v
     ON (v.memory_id,v.version)=(r.memory_id,r.memory_version)
     JOIN memory_evidence e ON e.id=r.evidence_id JOIN experience_sources x USING(source_event_id)
     JOIN conversations cv ON cv.id=x.conversation_id JOIN conversation_turns q ON q.operation=x.operation
     WHERE r.candidate_id=c.id AND (v.status<>'active' OR cv.state<>'active' OR q.withdrawn_at IS NOT NULL
       OR v.permission_version<>ch.permission_version OR e.permission_version<>ch.permission_version
       OR EXISTS(SELECT 1 FROM memory_tombstones t WHERE t.memory_id=v.memory_id)
       OR EXISTS(SELECT 1 FROM memory_suppressed_turns s WHERE s.operation=x.operation)));
-- A later rollback requires a fresh receipt even if it restores the same origin.
CREATE TRIGGER retire_reflection_text AFTER INSERT ON persona_change_history
 BEGIN UPDATE reflection_text_grants SET enabled=0 WHERE owner_id=NEW.owner_id AND character_id=NEW.character_id
       AND field_id=NEW.field_id AND enabled=1; END;
