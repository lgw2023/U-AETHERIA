-- v27. All changes, including invalidation, commit or roll back with the writer.
CREATE TABLE memory_recall_epoch (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    epoch INTEGER NOT NULL CHECK(typeof(epoch)='integer' AND epoch>=0)
);
INSERT INTO memory_recall_epoch VALUES(1,0);

-- Keyset paging and exact lookups used by the existing final closure.
CREATE INDEX recall_page ON memory_items(owner_id,character_id,id,topic)
    WHERE topic GLOB 'm2.*';
CREATE INDEX recall_active ON memory_versions(memory_id,version,owner_id,character_id)
    WHERE status='active';
CREATE INDEX recall_links ON memory_source_links(memory_id,version,evidence_id);
CREATE INDEX recall_forgotten ON memory_tombstones(memory_id);
CREATE INDEX recall_invalid ON memory_invalidations(memory_id,version);
CREATE INDEX recall_operation ON experience_sources(owner_id,character_id,operation,source_event_id);

-- operation is unique on conversation_turns, and each source references
-- that exact scoped turn. EXISTS gives the old DISTINCT result even with
-- several suppressed messages. Consumers can now seek a single operation.
DROP VIEW memory_suppressed_turns;
CREATE VIEW memory_suppressed_turns AS
 SELECT q.owner_id,q.character_id,q.operation FROM conversation_turns q
 WHERE EXISTS (
    SELECT 1 FROM experience_sources x INDEXED BY recall_operation
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id)
    JOIN memory_suppressed_sources s ON (s.owner_id,s.character_id,s.evidence_id)=(e.owner_id,e.character_id,e.id)
    WHERE (x.owner_id,x.character_id,x.operation)=(q.owner_id,q.character_id,q.operation)
 );

-- Ordinary message creation and completion do not mutate the recall ledger.
-- Sealed v26 details and edges already reject UPDATE and DELETE.
CREATE TRIGGER recall_memory_items_insert AFTER INSERT ON memory_items
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_items_update AFTER UPDATE ON memory_items
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_items_delete AFTER DELETE ON memory_items
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_versions_insert AFTER INSERT ON memory_versions
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_versions_update AFTER UPDATE ON memory_versions
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_versions_delete AFTER DELETE ON memory_versions
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_subjects_insert AFTER INSERT ON memory_subjects
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_subjects_update AFTER UPDATE ON memory_subjects
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_subjects_delete AFTER DELETE ON memory_subjects
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_evidence_insert AFTER INSERT ON memory_evidence
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_evidence_update AFTER UPDATE ON memory_evidence
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_evidence_delete AFTER DELETE ON memory_evidence
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_source_links_insert AFTER INSERT ON memory_source_links
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_source_links_update AFTER UPDATE ON memory_source_links
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_source_links_delete AFTER DELETE ON memory_source_links
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_tombstones_insert AFTER INSERT ON memory_tombstones
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_tombstones_update AFTER UPDATE ON memory_tombstones
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_tombstones_delete AFTER DELETE ON memory_tombstones
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_invalidations_insert AFTER INSERT ON memory_invalidations
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_invalidations_update AFTER UPDATE ON memory_invalidations
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_invalidations_delete AFTER DELETE ON memory_invalidations
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_suppressed_sources_insert AFTER INSERT ON memory_suppressed_sources
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_suppressed_sources_update AFTER UPDATE ON memory_suppressed_sources
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_suppressed_sources_delete AFTER DELETE ON memory_suppressed_sources
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_versions_insert AFTER INSERT ON assisted_versions
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_versions_update AFTER UPDATE ON assisted_versions
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_versions_delete AFTER DELETE ON assisted_versions
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_recall_insert AFTER INSERT ON assisted_recall
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_recall_update AFTER UPDATE ON assisted_recall
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_recall_delete AFTER DELETE ON assisted_recall
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_results_insert AFTER INSERT ON assisted_results
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_results_update AFTER UPDATE ON assisted_results
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_assisted_results_delete AFTER DELETE ON assisted_results
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_extraction_grants_insert AFTER INSERT ON extraction_grants
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_extraction_grants_update AFTER UPDATE ON extraction_grants
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_extraction_grants_delete AFTER DELETE ON extraction_grants
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_characters_insert AFTER INSERT ON characters
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_characters_update AFTER UPDATE ON characters
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_characters_delete AFTER DELETE ON characters
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_actors_insert AFTER INSERT ON actors
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_actors_update AFTER UPDATE ON actors
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_actors_delete AFTER DELETE ON actors
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_events_insert AFTER INSERT ON memory_events
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_open_loops_insert AFTER INSERT ON memory_open_loops
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_relations_insert AFTER INSERT ON memory_relations
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_memory_dependencies_insert AFTER INSERT ON memory_dependencies
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;

-- A source can lose authority independently of the destination conversation.
CREATE TRIGGER recall_conversations_update AFTER UPDATE OF state,version,context_generation,owner_id,character_id,id ON conversations
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_conversations_delete AFTER DELETE ON conversations
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_extraction_attempts_update AFTER UPDATE ON extraction_attempts
WHEN EXISTS (SELECT 1 FROM assisted_results WHERE attempt_id=OLD.attempt_id)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_extraction_attempts_delete AFTER DELETE ON extraction_attempts
WHEN EXISTS (SELECT 1 FROM assisted_results WHERE attempt_id=OLD.attempt_id)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_experience_sources_update AFTER UPDATE ON experience_sources
WHEN EXISTS (SELECT 1 FROM memory_evidence
    WHERE (owner_id,character_id,source_event_id)=(OLD.owner_id,OLD.character_id,OLD.source_event_id))
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_conversation_history_update AFTER UPDATE OF content,kind,seq,operation ON conversation_history
WHEN EXISTS (SELECT 1 FROM experience_sources x
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id) WHERE x.history_seq=OLD.seq)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_operations_update AFTER UPDATE OF input,id ON operations
WHEN EXISTS (SELECT 1 FROM experience_sources x
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id) WHERE x.operation=OLD.id)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_conversation_turns_update AFTER UPDATE OF withdrawn_at,context_generation,operation ON conversation_turns
WHEN EXISTS (SELECT 1 FROM experience_sources x
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id) WHERE x.operation=OLD.operation)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_turns_update AFTER UPDATE OF state,operation ON turns
WHEN EXISTS (SELECT 1 FROM experience_sources x
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id) WHERE x.operation=OLD.operation)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_turns_delete AFTER DELETE ON turns
WHEN EXISTS (SELECT 1 FROM experience_sources x
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id) WHERE x.operation=OLD.operation)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_turns_insert AFTER INSERT ON turns
WHEN EXISTS (SELECT 1 FROM experience_sources x
    JOIN memory_evidence e USING(owner_id,character_id,source_event_id) WHERE x.operation=NEW.operation)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;

-- INSERT OR REPLACE can bypass DELETE triggers. Only replacements of
-- existing evidence or authorized conversations can affect this cache.
CREATE TRIGGER recall_conversations_replace BEFORE INSERT ON conversations
WHEN EXISTS (SELECT 1 FROM conversations WHERE id=NEW.id)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_attempt_replace BEFORE INSERT ON extraction_attempts
WHEN EXISTS (SELECT 1 FROM assisted_results WHERE attempt_id=NEW.attempt_id)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_source_replace BEFORE INSERT ON experience_sources
WHEN EXISTS (SELECT 1 FROM memory_evidence WHERE
             (owner_id,character_id,source_event_id)=(NEW.owner_id,NEW.character_id,NEW.source_event_id))
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_history_replace BEFORE INSERT ON conversation_history
WHEN EXISTS (SELECT 1 FROM experience_sources x JOIN memory_evidence e
             USING(owner_id,character_id,source_event_id) WHERE x.history_seq=NEW.seq)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_input_replace BEFORE INSERT ON operations
WHEN EXISTS (SELECT 1 FROM experience_sources x JOIN memory_evidence e
             USING(owner_id,character_id,source_event_id) WHERE x.operation=NEW.id)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
CREATE TRIGGER recall_turn_replace BEFORE INSERT ON conversation_turns
WHEN EXISTS (SELECT 1 FROM experience_sources x JOIN memory_evidence e
             USING(owner_id,character_id,source_event_id) WHERE x.operation=NEW.operation)
BEGIN UPDATE memory_recall_epoch SET epoch=epoch+1; END;
