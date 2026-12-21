-- Sparse revisions. Never update the v5 snapshots or duplicate source text.
CREATE TABLE persona_entries (
 owner_id TEXT NOT NULL, character_id TEXT NOT NULL,
 entry_id TEXT NOT NULL, version INTEGER NOT NULL,
 candidate_id TEXT NOT NULL, field_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('active','withdrawn')),
 locked INTEGER NOT NULL CHECK(locked IN (0,1)),
 manual INTEGER NOT NULL CHECK(manual IN (0,1)),
 value TEXT NOT NULL CHECK(json_valid(value)),
 PRIMARY KEY(owner_id,character_id,entry_id,version),
 FOREIGN KEY(owner_id,character_id,version) REFERENCES persona_versions(owner_id,character_id,version),
 FOREIGN KEY(owner_id,character_id,candidate_id,field_id)
 REFERENCES evolution_candidate_changes(owner_id,character_id,candidate_id,field_id)
) STRICT;
CREATE INDEX entry_evidence ON persona_entries(candidate_id);
INSERT INTO persona_entries
SELECT f.owner_id,f.character_id,c.id,f.version,c.id,f.field_id,
 CASE WHEN json_extract(c.reason,'$.suspended') THEN 'withdrawn' ELSE 'active' END,
 0,v.action='accept',f.value
FROM persona_field_values f JOIN persona_versions v
 ON (v.owner_id,v.character_id,v.version)=(f.owner_id,f.character_id,f.origin_version)
JOIN evolution_candidates c ON c.id=v.candidate_id
WHERE c.extractor='companionship_v1' AND c.status='accepted'
 AND f.version=(SELECT max(version) FROM persona_versions WHERE character_id=f.character_id);

-- A missing newest revision must never reveal an older one.
CREATE TRIGGER entry_forget AFTER UPDATE OF status ON evolution_candidates
WHEN NEW.extractor='companionship_v1' AND NEW.status='invalid'
BEGIN
 UPDATE persona_entries SET value='{}',state='withdrawn' WHERE candidate_id=NEW.id;
 UPDATE evolution_candidate_changes SET suggested_value='{}',edited_value=NULL WHERE candidate_id=NEW.id;
END;
