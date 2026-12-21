-- Offline only, on the current database with its original .forget marker.
-- Keep immutable version history. Never expose an entry to a single-slot reader.
BEGIN IMMEDIATE;
CREATE TEMP TABLE expected_schema (v INTEGER CHECK(v=30));
INSERT INTO expected_schema SELECT user_version FROM pragma_user_version;
DROP TABLE expected_schema;
UPDATE evolution_candidates SET status='invalid',reason='{}',version=version+1
 WHERE extractor='companionship_v1' AND (json_extract(reason,'$.entry') IS NOT NULL
 OR id IN (SELECT candidate_id FROM persona_entries WHERE state='withdrawn' OR manual=1 AND version>
 (SELECT min(p.version) FROM persona_entries p WHERE p.candidate_id=persona_entries.candidate_id)));
DROP TRIGGER entry_forget;
DROP TABLE persona_entries;
PRAGMA user_version=29;
COMMIT;
