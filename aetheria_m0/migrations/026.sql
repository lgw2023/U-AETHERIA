-- The Store owns BEGIN IMMEDIATE, foreign_key_check and user_version.
-- Never adopt an unrelated v25 topic, including a rejected candidate.
CREATE TEMP TABLE reserved_memory_namespace (collisions INTEGER CHECK(collisions=0));
INSERT INTO reserved_memory_namespace SELECT EXISTS(
    SELECT 1 FROM memory_items WHERE topic GLOB 'm2.*'
    UNION ALL SELECT 1 FROM memory_candidates WHERE topic GLOB 'm2.*'
);
DROP TABLE reserved_memory_namespace;

-- The suffix is a Core-generated chain ID, never a name, timestamp or model label.
-- These tests concern the storage key only. The owner holds the ledger, not
-- necessarily the role of actor in the event.
CREATE TRIGGER typed_item_insert BEFORE INSERT ON memory_items
WHEN NEW.topic GLOB 'm2.*'
BEGIN
    SELECT RAISE(ABORT,'invalid typed item') WHERE
        NEW.memory_type <> 'summary' OR instr(NEW.topic,char(0)) <> 0 OR
        substr(NEW.topic,1,length(NEW.topic)-32) NOT IN ('m2.event.','m2.relation.','m2.open_loop.') OR
        substr(NEW.topic,-32) GLOB '*[^0-9a-f]*' OR
        NOT EXISTS (SELECT 1 FROM memory_subjects WHERE (owner_id,character_id,id,kind)=
            (NEW.owner_id,NEW.character_id,NEW.subject_actor_id,'owner')) OR
        EXISTS (SELECT 1 FROM memory_items WHERE id=NEW.id OR
            (owner_id,character_id,topic)=(NEW.owner_id,NEW.character_id,NEW.topic));
END;
-- SQLite REPLACE can delete a row without running DELETE triggers.
CREATE TRIGGER typed_item_replace BEFORE INSERT ON memory_items
WHEN NEW.topic NOT GLOB 'm2.*' AND EXISTS (SELECT 1 FROM memory_items WHERE id=NEW.id AND topic GLOB 'm2.*')
BEGIN SELECT RAISE(ABORT,'immutable typed identity'); END;
CREATE TRIGGER typed_item_identity BEFORE UPDATE ON memory_items
WHEN OLD.topic GLOB 'm2.*' OR NEW.topic GLOB 'm2.*'
BEGIN SELECT RAISE(ABORT,'immutable typed identity'); END;

CREATE TRIGGER typed_candidate_insert BEFORE INSERT ON memory_candidates
WHEN NEW.topic GLOB 'm2.*'
BEGIN
    SELECT RAISE(ABORT,'invalid typed candidate') WHERE
        NEW.memory_type <> 'summary' OR NEW.subject_kind <> 'owner' OR NEW.subject_actor_id IS NULL OR
        NEW.created_by <> 'memory_extraction' OR NEW.sensitivity <> 'ordinary' OR
        NEW.status <> 'pending' OR NEW.version <> 1 OR NEW.memory_id IS NOT NULL OR
        instr(NEW.topic,char(0)) <> 0 OR
        substr(NEW.topic,1,length(NEW.topic)-32) NOT IN ('m2.event.','m2.relation.','m2.open_loop.') OR
        substr(NEW.topic,-32) GLOB '*[^0-9a-f]*';
END;
CREATE TRIGGER typed_candidate_identity BEFORE UPDATE OF owner_id,character_id,id,topic,subject_actor_id,
    subject_kind,memory_type,created_by,sensitivity ON memory_candidates
WHEN OLD.topic GLOB 'm2.*' OR NEW.topic GLOB 'm2.*'
BEGIN SELECT RAISE(ABORT,'immutable typed candidate identity'); END;

CREATE TABLE memory_candidate_details (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL, candidate_version INTEGER NOT NULL CHECK(candidate_version>0),
    kind TEXT NOT NULL CHECK(kind IN ('event','relation','open_loop')),
    payload_schema TEXT NOT NULL CHECK(payload_schema='memory_extraction_v3'),
    payload TEXT NOT NULL CHECK(length(payload) BETWEEN 2 AND 32768 AND json_valid(payload)
        AND json_type(payload)='object' AND json_extract(payload,'$.kind') IS kind),
    base_memory_id TEXT, base_version INTEGER NOT NULL,
    source_manifest_hash TEXT NOT NULL CHECK(length(source_manifest_hash)=64
        AND source_manifest_hash NOT GLOB '*[^0-9a-f]*'),
    created_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,candidate_id,candidate_version),
    CHECK((base_memory_id IS NULL AND base_version=0) OR (base_memory_id IS NOT NULL AND base_version>0)),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES memory_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,base_memory_id,base_version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version)
) STRICT;
CREATE TRIGGER typed_candidate_snapshot BEFORE INSERT ON memory_candidate_details
WHEN EXISTS (SELECT 1 FROM memory_candidate_details WHERE (owner_id,character_id,candidate_id,candidate_version)=
    (NEW.owner_id,NEW.character_id,NEW.candidate_id,NEW.candidate_version)) OR NOT EXISTS (
    SELECT 1 FROM memory_candidates c
    WHERE (c.owner_id,c.character_id,c.id,c.version,c.base_version,c.status)=
        (NEW.owner_id,NEW.character_id,NEW.candidate_id,NEW.candidate_version,NEW.base_version,'pending')
      AND c.topic GLOB ('m2.'||NEW.kind||'.*')
      AND NOT EXISTS (SELECT 1 FROM memory_tombstones t JOIN memory_items i ON i.id=t.memory_id
          WHERE (i.owner_id,i.character_id,i.topic)=(c.owner_id,c.character_id,c.topic))
      AND (NEW.base_memory_id IS NULL OR EXISTS (
          SELECT 1 FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
          WHERE (i.id,i.topic,v.version,v.status)=(NEW.base_memory_id,c.topic,NEW.base_version,'active')))
)
BEGIN SELECT RAISE(ABORT,'invalid candidate snapshot'); END;

-- References denote entries in the reviewed source manifest. The typed writer
-- checks span boundaries, digests and complete role lists under the same lock.
CREATE TABLE memory_events (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    supersedes_version INTEGER,
    valid_at INTEGER, invalid_at INTEGER,
    time_precision TEXT NOT NULL CHECK(time_precision IN ('unknown','instant','day','month','year','interval','relative')),
    time_zone TEXT, time_quote_ref TEXT,
    modality TEXT NOT NULL CHECK(modality IN ('asserted','denied','planned','reported','conditional','corrected','asked')),
    source_speaker_id TEXT NOT NULL, source_evidence_id TEXT NOT NULL,
    qualifiers TEXT NOT NULL DEFAULT '{}' CHECK(length(qualifiers)<=4096 AND json_valid(qualifiers)
        AND json_type(qualifiers)='object'),
    phase TEXT NOT NULL CHECK(phase IN ('intended','planned','in_progress','changed','cancelled','completed')),
    actor_id TEXT NOT NULL, action_ref TEXT NOT NULL CHECK(length(action_ref)>0),
    object_id TEXT, object_ref TEXT, recipient_id TEXT, location_ref TEXT, quantity_ref TEXT,
    participant_roles TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(participant_roles)
        AND json_type(participant_roles)='array' AND json_array_length(participant_roles)<=16),
    related_event_id TEXT, related_event_version INTEGER,
    PRIMARY KEY(owner_id,character_id,memory_id,version),
    CHECK((version=1 AND supersedes_version IS NULL) OR (version>1 AND supersedes_version IS version-1)),
    CHECK(invalid_at IS NULL OR valid_at IS NULL OR invalid_at>valid_at),
    CHECK((related_event_id IS NULL)=(related_event_version IS NULL)),
    FOREIGN KEY(owner_id,character_id,source_speaker_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,actor_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,object_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,recipient_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,related_event_id,related_event_version)
        REFERENCES memory_events(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,supersedes_version)
        REFERENCES memory_events(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(memory_id,version) REFERENCES assisted_versions(memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,version,source_evidence_id)
        REFERENCES memory_source_links(owner_id,character_id,memory_id,version,evidence_id)
) STRICT;
CREATE INDEX memory_events_actor_id ON memory_events(owner_id,character_id,actor_id,phase,valid_at);
CREATE INDEX memory_events_recipient_id ON memory_events(owner_id,character_id,recipient_id,valid_at);
CREATE TRIGGER events_namespace BEFORE INSERT ON memory_events
WHEN NOT EXISTS (
    SELECT 1 FROM memory_items i JOIN memory_versions v ON i.id=v.memory_id
    WHERE (v.owner_id,v.character_id,v.memory_id,v.version)=(NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version)
      AND i.topic GLOB 'm2.event.*' AND i.memory_type='summary' AND v.status='active'
      AND NOT EXISTS (SELECT 1 FROM memory_reviews WHERE id=v.review_id)
) OR EXISTS (SELECT 1 FROM memory_events WHERE (owner_id,character_id,memory_id,version)=
    (NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version))
BEGIN SELECT RAISE(ABORT,'invalid event version'); END;

CREATE TABLE memory_relations (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    supersedes_version INTEGER,
    valid_at INTEGER, invalid_at INTEGER,
    time_precision TEXT NOT NULL CHECK(time_precision IN ('unknown','instant','day','month','year','interval','relative')),
    time_zone TEXT, time_quote_ref TEXT,
    modality TEXT NOT NULL CHECK(modality IN ('asserted','denied','planned','reported','conditional','corrected','asked')),
    source_speaker_id TEXT NOT NULL, source_evidence_id TEXT NOT NULL,
    qualifiers TEXT NOT NULL DEFAULT '{}' CHECK(length(qualifiers)<=4096 AND json_valid(qualifiers)
        AND json_type(qualifiers)='object'),
    from_subject_id TEXT NOT NULL, to_subject_id TEXT NOT NULL,
    relation_ref TEXT NOT NULL CHECK(length(relation_ref)>0),
    direction TEXT NOT NULL CHECK(direction IN ('directed','mutual')),
    state TEXT NOT NULL CHECK(state IN ('confirmed','ended','corrected')),
    basis_event_id TEXT, basis_event_version INTEGER,
    PRIMARY KEY(owner_id,character_id,memory_id,version),
    CHECK((version=1 AND supersedes_version IS NULL) OR (version>1 AND supersedes_version IS version-1)),
    CHECK(invalid_at IS NULL OR valid_at IS NULL OR invalid_at>valid_at),
    CHECK((basis_event_id IS NULL)=(basis_event_version IS NULL)),
    CHECK(from_subject_id<>to_subject_id),
    FOREIGN KEY(owner_id,character_id,source_speaker_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,from_subject_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,to_subject_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,basis_event_id,basis_event_version)
        REFERENCES memory_events(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,supersedes_version)
        REFERENCES memory_relations(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(memory_id,version) REFERENCES assisted_versions(memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,version,source_evidence_id)
        REFERENCES memory_source_links(owner_id,character_id,memory_id,version,evidence_id)
) STRICT;
CREATE INDEX memory_relations_from_subject_id ON memory_relations(owner_id,character_id,from_subject_id,state,valid_at);
CREATE INDEX memory_relations_to_subject_id ON memory_relations(owner_id,character_id,to_subject_id,state,valid_at);
CREATE TRIGGER relations_namespace BEFORE INSERT ON memory_relations
WHEN NOT EXISTS (
    SELECT 1 FROM memory_items i JOIN memory_versions v ON i.id=v.memory_id
    WHERE (v.owner_id,v.character_id,v.memory_id,v.version)=(NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version)
      AND i.topic GLOB 'm2.relation.*' AND i.memory_type='summary' AND v.status='active'
      AND NOT EXISTS (SELECT 1 FROM memory_reviews WHERE id=v.review_id)
) OR EXISTS (SELECT 1 FROM memory_relations WHERE (owner_id,character_id,memory_id,version)=
    (NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version))
BEGIN SELECT RAISE(ABORT,'invalid relation version'); END;

CREATE TABLE memory_open_loops (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    supersedes_version INTEGER,
    valid_at INTEGER, invalid_at INTEGER,
    time_precision TEXT NOT NULL CHECK(time_precision IN ('unknown','instant','day','month','year','interval','relative')),
    time_zone TEXT, time_quote_ref TEXT,
    modality TEXT NOT NULL CHECK(modality IN ('asserted','denied','planned','reported','conditional','corrected','asked')),
    source_speaker_id TEXT NOT NULL, source_evidence_id TEXT NOT NULL,
    qualifiers TEXT NOT NULL DEFAULT '{}' CHECK(length(qualifiers)<=4096 AND json_valid(qualifiers)
        AND json_type(qualifiers)='object'),
    kind TEXT NOT NULL CHECK(kind IN ('owner_plan','agreement','pending_confirmation')),
    owner_subject_id TEXT NOT NULL, counterparty_id TEXT,
    commitment_ref TEXT NOT NULL CHECK(length(commitment_ref)>0),
    due_from INTEGER, due_until INTEGER,
    state TEXT NOT NULL CHECK(state IN ('open','deferred','completed','withdrawn','expired')),
    contact_policy TEXT NOT NULL DEFAULT 'none' CHECK(contact_policy IN ('none','denied')),
    closure_event_id TEXT, closure_event_version INTEGER,
    PRIMARY KEY(owner_id,character_id,memory_id,version),
    CHECK((version=1 AND supersedes_version IS NULL) OR (version>1 AND supersedes_version IS version-1)),
    CHECK(invalid_at IS NULL OR valid_at IS NULL OR invalid_at>valid_at),
    CHECK((closure_event_id IS NULL)=(closure_event_version IS NULL)),
    CHECK(due_from IS NULL OR due_until IS NULL OR due_until>due_from),
    CHECK(closure_event_id IS NULL OR state='completed'),
    FOREIGN KEY(owner_id,character_id,source_speaker_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,owner_subject_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,counterparty_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,closure_event_id,closure_event_version)
        REFERENCES memory_events(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,supersedes_version)
        REFERENCES memory_open_loops(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(memory_id,version) REFERENCES assisted_versions(memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id,version,source_evidence_id)
        REFERENCES memory_source_links(owner_id,character_id,memory_id,version,evidence_id)
) STRICT;
CREATE INDEX memory_open_loops_state ON memory_open_loops(owner_id,character_id,state,due_until);
CREATE INDEX memory_open_loops_closure_event_id ON memory_open_loops(owner_id,character_id,closure_event_id,closure_event_version);
CREATE TRIGGER open_loops_namespace BEFORE INSERT ON memory_open_loops
WHEN NOT EXISTS (
    SELECT 1 FROM memory_items i JOIN memory_versions v ON i.id=v.memory_id
    WHERE (v.owner_id,v.character_id,v.memory_id,v.version)=(NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version)
      AND i.topic GLOB 'm2.open_loop.*' AND i.memory_type='summary' AND v.status='active'
      AND NOT EXISTS (SELECT 1 FROM memory_reviews WHERE id=v.review_id)
) OR EXISTS (SELECT 1 FROM memory_open_loops WHERE (owner_id,character_id,memory_id,version)=
    (NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version))
BEGIN SELECT RAISE(ABORT,'invalid open_loop version'); END;

CREATE TABLE memory_dependencies (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, memory_id TEXT NOT NULL, version INTEGER NOT NULL,
    parent_memory_id TEXT NOT NULL, parent_version INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('basis','related','closure','identity','context')),
    PRIMARY KEY(owner_id,character_id,memory_id,version,parent_memory_id,parent_version,role),
    CHECK(memory_id<>parent_memory_id),
    FOREIGN KEY(owner_id,character_id,memory_id,version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,parent_memory_id,parent_version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(parent_memory_id,parent_version) REFERENCES assisted_versions(memory_id,version)
) STRICT;
CREATE INDEX memory_dependencies_parent ON memory_dependencies(owner_id,character_id,parent_memory_id,parent_version);

-- Edges run from an unsealed version to a previously sealed version. A cycle
-- would require modifying a sealed version. Supersession is not an edge.
CREATE TRIGGER typed_dependency BEFORE INSERT ON memory_dependencies
WHEN NOT EXISTS (
    SELECT 1 FROM memory_versions child JOIN memory_items i ON i.id=child.memory_id
    JOIN memory_versions parent USING(owner_id,character_id)
    JOIN memory_reviews r ON r.id=parent.review_id
    WHERE (child.owner_id,child.character_id,child.memory_id,child.version)=
        (NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version)
      AND (parent.memory_id,parent.version)=(NEW.parent_memory_id,NEW.parent_version)
      AND child.status='active' AND parent.status='active' AND i.topic GLOB 'm2.*'
      AND child.permission_version=parent.permission_version
      AND NOT EXISTS (SELECT 1 FROM memory_reviews WHERE id=child.review_id)
      AND NOT EXISTS (SELECT 1 FROM memory_tombstones WHERE memory_id=parent.memory_id)
      AND NOT EXISTS (SELECT 1 FROM memory_invalidations
          WHERE (memory_id,version)=(parent.memory_id,parent.version))
)
BEGIN SELECT RAISE(ABORT,'invalid memory dependency'); END;

-- The existing deferred review FK lets us check the whole write at the last
-- step. Order: version, assisted/source links, typed row, edges, review.
CREATE INDEX memory_version_review ON memory_versions(review_id);
CREATE TRIGGER typed_review_identity BEFORE UPDATE ON memory_reviews
WHEN EXISTS (SELECT 1 FROM memory_versions v JOIN memory_items i ON i.id=v.memory_id
             WHERE v.review_id IN (OLD.id,NEW.id) AND i.topic GLOB 'm2.*')
BEGIN SELECT RAISE(ABORT,'immutable typed review'); END;
CREATE TRIGGER typed_version_insert BEFORE INSERT ON memory_versions
WHEN EXISTS (SELECT 1 FROM memory_items WHERE id=NEW.memory_id AND topic GLOB 'm2.*')
BEGIN
    SELECT RAISE(ABORT,'invalid typed write') WHERE NEW.status<>'active'
        OR (NEW.version=1 AND NEW.change_reason<>'accepted')
        OR (NEW.version>1 AND NEW.change_reason='accepted')
        OR EXISTS (SELECT 1 FROM memory_reviews WHERE id=NEW.review_id)
        OR EXISTS (SELECT 1 FROM memory_tombstones WHERE memory_id=NEW.memory_id)
        OR EXISTS (SELECT 1 FROM memory_versions WHERE memory_id=NEW.memory_id AND version=NEW.version);
END;
CREATE TRIGGER typed_version_payload BEFORE UPDATE ON memory_versions
WHEN EXISTS (SELECT 1 FROM memory_items WHERE id IN (OLD.memory_id,NEW.memory_id) AND topic GLOB 'm2.*')
AND NOT (OLD.status='active' AND NEW.status='historical' AND NEW.valid_until IS NOT NULL
    AND (NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version,NEW.content,NEW.sensitivity,NEW.permission_version,
         NEW.occurred_at,NEW.received_at,NEW.valid_from,NEW.confidence,NEW.importance,NEW.change_reason,
         NEW.review_id,NEW.created_by,NEW.created_at)
     IS (OLD.owner_id,OLD.character_id,OLD.memory_id,OLD.version,OLD.content,OLD.sensitivity,OLD.permission_version,
         OLD.occurred_at,OLD.received_at,OLD.valid_from,OLD.confidence,OLD.importance,OLD.change_reason,
         OLD.review_id,OLD.created_by,OLD.created_at))
BEGIN SELECT RAISE(ABORT,'immutable typed version'); END;

CREATE TRIGGER typed_review BEFORE INSERT ON memory_reviews
WHEN EXISTS (SELECT 1 FROM memory_versions v JOIN memory_items i ON i.id=v.memory_id
             WHERE v.review_id=NEW.id AND i.topic GLOB 'm2.*')
BEGIN
    SELECT RAISE(ABORT,'incomplete typed review') WHERE EXISTS (
        SELECT 1 FROM memory_versions v JOIN memory_items i ON i.id=v.memory_id
        WHERE v.review_id=NEW.id AND i.topic GLOB 'm2.*' AND (
            NEW.memory_id IS NOT v.memory_id OR NEW.created_by<>i.subject_actor_id OR
            EXISTS (SELECT 1 FROM memory_reviews WHERE id=NEW.id) OR
            NEW.action<>CASE v.change_reason WHEN 'accepted' THEN 'accept'
                WHEN 'temporal_update' THEN 'update' ELSE 'correct' END OR
            NOT EXISTS (SELECT 1 FROM characters WHERE id=i.character_id AND state='active'
                AND permission_version=v.permission_version) OR
            EXISTS (
                SELECT 1 FROM memory_source_links l JOIN memory_evidence e ON e.id=l.evidence_id
                JOIN experience_sources x ON x.source_event_id=e.source_event_id
                WHERE (l.owner_id,l.character_id,l.memory_id,l.version)=(v.owner_id,v.character_id,v.memory_id,v.version)
                AND (e.permission_version<>v.permission_version OR EXISTS (
                    SELECT 1 FROM memory_suppressed_turns s
                    WHERE (s.owner_id,s.character_id,s.operation)=(l.owner_id,l.character_id,x.operation)))) OR
            (NEW.action<>'correct' AND NOT EXISTS (
                SELECT 1 FROM memory_candidates c JOIN memory_candidate_details d
                  ON (d.owner_id,d.character_id,d.candidate_id,d.candidate_version)=
                     (c.owner_id,c.character_id,c.id,c.version-1)
                WHERE c.id=NEW.candidate_id AND c.status='accepted' AND c.memory_id=i.id
                  AND c.topic=i.topic AND c.permission_version=v.permission_version
                  AND EXISTS (SELECT 1 FROM candidate_sources x JOIN memory_source_links l USING(evidence_id)
                      WHERE x.candidate_id=c.id AND (l.memory_id,l.version)=(v.memory_id,v.version))
                  AND d.base_version=v.version-1 AND (d.base_memory_id IS NULL OR d.base_memory_id=i.id))) OR
            NOT EXISTS (
                SELECT 1 FROM memory_events e WHERE (e.owner_id,e.character_id,e.memory_id,e.version)=
                    (v.owner_id,v.character_id,v.memory_id,v.version)
                UNION ALL SELECT 1 FROM memory_relations r WHERE (r.owner_id,r.character_id,r.memory_id,r.version)=
                    (v.owner_id,v.character_id,v.memory_id,v.version)
                UNION ALL SELECT 1 FROM memory_open_loops l WHERE (l.owner_id,l.character_id,l.memory_id,l.version)=
                    (v.owner_id,v.character_id,v.memory_id,v.version))
        )
    );
    SELECT RAISE(ABORT,'missing event dependency') WHERE EXISTS (
        SELECT 1 FROM (
            SELECT version,related_event_id AS parent,related_event_version AS revision,'related' AS role
                FROM memory_events WHERE (owner_id,character_id,memory_id)=
                    (NEW.owner_id,NEW.character_id,NEW.memory_id)
            UNION ALL SELECT version,basis_event_id,basis_event_version,'basis'
                FROM memory_relations WHERE (owner_id,character_id,memory_id)=
                    (NEW.owner_id,NEW.character_id,NEW.memory_id)
            UNION ALL SELECT version,closure_event_id,closure_event_version,'closure'
                FROM memory_open_loops WHERE (owner_id,character_id,memory_id)=
                    (NEW.owner_id,NEW.character_id,NEW.memory_id)
        ) a JOIN memory_versions v ON v.memory_id=NEW.memory_id AND v.version=a.version
        WHERE v.review_id=NEW.id AND a.parent IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM memory_dependencies d
            WHERE (d.owner_id,d.character_id)=(NEW.owner_id,NEW.character_id)
                  AND (d.memory_id,d.version,d.parent_memory_id,d.parent_version,d.role)=
                  (v.memory_id,v.version,a.parent,a.revision,a.role))
    );
END;

CREATE TRIGGER memory_candidate_details_no_update BEFORE UPDATE ON memory_candidate_details
BEGIN SELECT RAISE(ABORT,'immutable memory_candidate_details'); END;
CREATE TRIGGER memory_candidate_details_no_delete BEFORE DELETE ON memory_candidate_details
BEGIN SELECT RAISE(ABORT,'immutable memory_candidate_details'); END;

CREATE TRIGGER memory_dependencies_no_update BEFORE UPDATE ON memory_dependencies
BEGIN SELECT RAISE(ABORT,'immutable memory_dependencies'); END;
CREATE TRIGGER memory_dependencies_no_delete BEFORE DELETE ON memory_dependencies
BEGIN SELECT RAISE(ABORT,'immutable memory_dependencies'); END;

CREATE TRIGGER memory_events_no_update BEFORE UPDATE ON memory_events
BEGIN SELECT RAISE(ABORT,'immutable memory_events'); END;
CREATE TRIGGER memory_events_no_delete BEFORE DELETE ON memory_events
BEGIN SELECT RAISE(ABORT,'immutable memory_events'); END;

CREATE TRIGGER memory_relations_no_update BEFORE UPDATE ON memory_relations
BEGIN SELECT RAISE(ABORT,'immutable memory_relations'); END;
CREATE TRIGGER memory_relations_no_delete BEFORE DELETE ON memory_relations
BEGIN SELECT RAISE(ABORT,'immutable memory_relations'); END;

CREATE TRIGGER memory_open_loops_no_update BEFORE UPDATE ON memory_open_loops
BEGIN SELECT RAISE(ABORT,'immutable memory_open_loops'); END;
CREATE TRIGGER memory_open_loops_no_delete BEFORE DELETE ON memory_open_loops
BEGIN SELECT RAISE(ABORT,'immutable memory_open_loops'); END;
