-- Separate Relationship and Emotion authorities share exact, purpose-scoped evidence.
CREATE UNIQUE INDEX memory_item_subject_identity ON memory_items(owner_id,character_id,subject_actor_id,id);
CREATE TABLE social_evidence_sets (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK (purpose IN ('relationship','emotion')),
    memory_id TEXT NOT NULL,
    memory_version INTEGER NOT NULL,
    permission_version INTEGER NOT NULL CHECK (permission_version>0),
    authorized_by TEXT NOT NULL,
    authorized_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,subject_actor_id,purpose,id),
    UNIQUE(id,owner_id,character_id,memory_id,memory_version),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,memory_id)
        REFERENCES memory_items(owner_id,character_id,subject_actor_id,id),
    FOREIGN KEY(owner_id,character_id,memory_id,memory_version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,authorized_by) REFERENCES actors(owner_id,id)
);
CREATE INDEX social_evidence_memory ON social_evidence_sets(owner_id,character_id,memory_id,memory_version);
CREATE TRIGGER social_evidence_owner BEFORE INSERT ON social_evidence_sets
WHEN NOT EXISTS (SELECT 1 FROM actors WHERE (owner_id,id,kind)=(NEW.owner_id,NEW.authorized_by,'owner'))
BEGIN
    SELECT RAISE(ABORT,'evidence grant requires owner');
END;
CREATE TABLE social_evidence_links (
    evidence_set_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    memory_version INTEGER NOT NULL,
    evidence_id TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    PRIMARY KEY(evidence_set_id,source_event_id),
    FOREIGN KEY(evidence_set_id,owner_id,character_id,memory_id,memory_version)
        REFERENCES social_evidence_sets(id,owner_id,character_id,memory_id,memory_version),
    FOREIGN KEY(owner_id,character_id,memory_id,memory_version,evidence_id)
        REFERENCES memory_source_links(owner_id,character_id,memory_id,version,evidence_id),
    FOREIGN KEY(owner_id,character_id,evidence_id,source_event_id)
        REFERENCES memory_evidence(owner_id,character_id,id,source_event_id)
);

CREATE TABLE relationship_scopes (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    conversation_id TEXT,
    PRIMARY KEY(owner_id,character_id,scope_id),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    FOREIGN KEY(owner_id,character_id,conversation_id) REFERENCES conversations(owner_id,character_id,id),
    CHECK (scope_id=coalesce(conversation_id,'character_private'))
);
CREATE TABLE relationships (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,subject_actor_id,scope_id),
    FOREIGN KEY(owner_id,character_id,scope_id) REFERENCES relationship_scopes(owner_id,character_id,scope_id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id) REFERENCES memory_subjects(owner_id,character_id,id)
);
CREATE TRIGGER relationship_subject BEFORE INSERT ON relationships
WHEN NOT EXISTS (SELECT 1 FROM memory_subjects WHERE (owner_id,character_id,id)=(NEW.owner_id,NEW.character_id,NEW.subject_actor_id)
                 AND kind IN ('owner','external'))
BEGIN
    SELECT RAISE(ABORT,'relationship subject out of scope');
END;
-- Text semantics for the local Proposed registry. Product dimensions remain undecided.
CREATE TABLE relationship_dimensions (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status='proposed')
);
INSERT INTO relationship_dimensions VALUES ('familiarity','proposed'),('trust','proposed'),('intimacy','proposed');
CREATE TABLE relationship_candidates (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    dimension TEXT NOT NULL REFERENCES relationship_dimensions(id),
    base_version INTEGER NOT NULL CHECK (base_version>=0),
    evidence_set_id TEXT NOT NULL UNIQUE,
    purpose TEXT NOT NULL DEFAULT 'relationship' CHECK (purpose='relationship'),
    suggestion TEXT NOT NULL,
    reason TEXT NOT NULL,
    extractor TEXT NOT NULL,
    model TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','accepted','rejected')),
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,id),
    UNIQUE(owner_id,character_id,subject_actor_id,scope_id,dimension,id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,scope_id) REFERENCES relationships,
    FOREIGN KEY(owner_id,character_id,subject_actor_id,purpose,evidence_set_id)
        REFERENCES social_evidence_sets(owner_id,character_id,subject_actor_id,purpose,id)
);
CREATE INDEX relationship_candidate_find ON relationship_candidates(owner_id,character_id,subject_actor_id,scope_id,dimension);
CREATE TRIGGER relationship_evidence_scope BEFORE INSERT ON relationship_candidates
WHEN (SELECT count(*) FROM social_evidence_links WHERE evidence_set_id=NEW.evidence_set_id)<2
    OR (NEW.scope_id<>'character_private' AND EXISTS (
        SELECT 1 FROM social_evidence_links l JOIN experience_sources x ON x.source_event_id=l.source_event_id
        WHERE l.evidence_set_id=NEW.evidence_set_id AND x.conversation_id<>NEW.scope_id
    ))
BEGIN
    SELECT RAISE(ABORT,'relationship evidence out of scope');
END;
CREATE TABLE relationship_versions (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version>0),
    parent_version INTEGER,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,subject_actor_id,scope_id,version),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,scope_id) REFERENCES relationships,
    FOREIGN KEY(owner_id,character_id,subject_actor_id,scope_id,parent_version) REFERENCES relationship_versions,
    CHECK ((version=1 AND parent_version IS NULL) OR
           (version>1 AND parent_version IS NOT NULL AND parent_version=version-1))
);
CREATE TABLE relationship_events (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    dimension TEXT NOT NULL REFERENCES relationship_dimensions(id),
    action TEXT NOT NULL CHECK (action IN ('accept','correct')),
    candidate_id TEXT,
    PRIMARY KEY(owner_id,character_id,subject_actor_id,scope_id,version),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,scope_id,version) REFERENCES relationship_versions,
    FOREIGN KEY(owner_id,character_id,subject_actor_id,scope_id,dimension,candidate_id)
        REFERENCES relationship_candidates(owner_id,character_id,subject_actor_id,scope_id,dimension,id),
    CHECK ((action='accept')=(candidate_id IS NOT NULL))
);
CREATE INDEX relationship_event_dimension ON relationship_events(owner_id,character_id,subject_actor_id,scope_id,dimension,version);
CREATE TABLE relationship_consumption (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    dimension TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,subject_actor_id,scope_id,dimension,source_event_id),
    FOREIGN KEY(owner_id,character_id,source_event_id) REFERENCES experience_sources(owner_id,character_id,source_event_id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,scope_id,dimension,candidate_id)
        REFERENCES relationship_candidates(owner_id,character_id,subject_actor_id,scope_id,dimension,id)
);
CREATE TABLE relationship_reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('accept','reject','correct')),
    candidate_id TEXT,
    actor_id TEXT NOT NULL,
    result TEXT NOT NULL CHECK (json_valid(result)),
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,request_key),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES relationship_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,actor_id) REFERENCES actors(owner_id,id)
);

CREATE TABLE emotion_states (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,subject_actor_id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id) REFERENCES memory_subjects(owner_id,character_id,id)
);
CREATE TRIGGER emotion_character_subject BEFORE INSERT ON emotion_states
WHEN NOT EXISTS (SELECT 1 FROM memory_subjects WHERE
    (owner_id,character_id,id,kind)=(NEW.owner_id,NEW.character_id,NEW.subject_actor_id,'character'))
BEGIN
    SELECT RAISE(ABORT,'emotion subject must be character');
END;
CREATE TABLE emotion_observations (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    evidence_set_id TEXT NOT NULL UNIQUE,
    purpose TEXT NOT NULL DEFAULT 'emotion' CHECK (purpose='emotion'),
    observed_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    valid_until INTEGER NOT NULL CHECK (valid_until>observed_at),
    UNIQUE(owner_id,character_id,source_event_id),
    UNIQUE(owner_id,character_id,subject_actor_id,id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id) REFERENCES emotion_states,
    FOREIGN KEY(owner_id,character_id,subject_actor_id,purpose,evidence_set_id)
        REFERENCES social_evidence_sets(owner_id,character_id,subject_actor_id,purpose,id),
    FOREIGN KEY(evidence_set_id,source_event_id) REFERENCES social_evidence_links
);
CREATE TABLE emotion_candidates (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    observation_id TEXT NOT NULL UNIQUE,
    base_version INTEGER NOT NULL CHECK (base_version>=0),
    signal TEXT NOT NULL,
    reason TEXT NOT NULL,
    policy TEXT NOT NULL CHECK (length(policy) BETWEEN 1 AND 64),
    extractor TEXT NOT NULL,
    model TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending','accepted','rejected')),
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,id),
    UNIQUE(owner_id,character_id,subject_actor_id,id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,observation_id) REFERENCES emotion_observations(owner_id,character_id,subject_actor_id,id)
);
CREATE TABLE emotion_state_versions (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version>0),
    parent_version INTEGER,
    candidate_id TEXT NOT NULL UNIQUE,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,subject_actor_id,version),
    FOREIGN KEY(owner_id,character_id,subject_actor_id,parent_version) REFERENCES emotion_state_versions,
    FOREIGN KEY(owner_id,character_id,subject_actor_id,candidate_id)
        REFERENCES emotion_candidates(owner_id,character_id,subject_actor_id,id),
    CHECK ((version=1 AND parent_version IS NULL) OR
           (version>1 AND parent_version IS NOT NULL AND parent_version=version-1))
);
CREATE TABLE emotion_reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('accept','reject')),
    candidate_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    result TEXT NOT NULL CHECK (json_valid(result)),
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,request_key),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES emotion_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,actor_id) REFERENCES actors(owner_id,id)
);
CREATE TABLE relationship_invalidations (
    candidate_id TEXT NOT NULL REFERENCES relationship_candidates(id),
    reason TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    PRIMARY KEY(candidate_id,reason)
);
CREATE TABLE emotion_invalidations (
    candidate_id TEXT NOT NULL REFERENCES emotion_candidates(id),
    reason TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    PRIMARY KEY(candidate_id,reason)
);
CREATE VIEW relationship_evidence AS
    SELECT c.id AS candidate_id,l.* FROM relationship_candidates c JOIN social_evidence_links l ON l.evidence_set_id=c.evidence_set_id;
CREATE VIEW emotion_evidence AS
    SELECT c.id AS candidate_id,l.* FROM emotion_candidates c JOIN emotion_observations o ON o.id=c.observation_id
    JOIN social_evidence_links l ON l.evidence_set_id=o.evidence_set_id;

CREATE TRIGGER social_memory_invalidated AFTER INSERT ON memory_invalidations
BEGIN
    INSERT OR IGNORE INTO relationship_invalidations
        SELECT c.id,NEW.reason,NEW.created_at FROM social_evidence_sets s
        JOIN relationship_candidates c ON c.evidence_set_id=s.id
        WHERE (s.owner_id,s.character_id,s.memory_id,s.memory_version)=(NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version);
    INSERT OR IGNORE INTO emotion_invalidations
        SELECT c.id,NEW.reason,NEW.created_at FROM social_evidence_sets s
        JOIN emotion_observations o ON o.evidence_set_id=s.id JOIN emotion_candidates c ON c.observation_id=o.id
        WHERE (s.owner_id,s.character_id,s.memory_id,s.memory_version)=(NEW.owner_id,NEW.character_id,NEW.memory_id,NEW.version);
END;
CREATE TRIGGER social_permission_invalidated AFTER UPDATE OF permission_version ON characters
WHEN OLD.permission_version<>NEW.permission_version
BEGIN
    INSERT OR IGNORE INTO relationship_invalidations
        SELECT id,'permission_changed',unixepoch()*1000 FROM relationship_candidates
        WHERE (owner_id,character_id)=(NEW.owner_id,NEW.id);
    INSERT OR IGNORE INTO emotion_invalidations
        SELECT id,'permission_changed',unixepoch()*1000 FROM emotion_candidates
        WHERE (owner_id,character_id)=(NEW.owner_id,NEW.id);
END;
CREATE TRIGGER relationship_scope_invalidated AFTER UPDATE OF state ON conversations
WHEN NEW.state='archived' AND OLD.state<>NEW.state
BEGIN
    INSERT OR IGNORE INTO relationship_invalidations
        SELECT id,'scope_archived',unixepoch()*1000 FROM relationship_candidates
        WHERE (owner_id,character_id,scope_id)=(NEW.owner_id,NEW.character_id,NEW.id);
END;

CREATE TRIGGER social_links_sealed BEFORE INSERT ON social_evidence_links
WHEN EXISTS (SELECT 1 FROM relationship_candidates WHERE evidence_set_id=NEW.evidence_set_id)
  OR EXISTS (SELECT 1 FROM emotion_observations WHERE evidence_set_id=NEW.evidence_set_id)
BEGIN
    SELECT RAISE(ABORT,'attached evidence set is sealed');
END;
CREATE TRIGGER social_links_immutable BEFORE UPDATE ON social_evidence_links
BEGIN
    SELECT RAISE(ABORT,'evidence links are immutable');
END;
CREATE TRIGGER relationship_review_actor BEFORE INSERT ON relationship_reviews
WHEN NOT EXISTS (SELECT 1 FROM actors WHERE (owner_id,id,kind)=(NEW.owner_id,NEW.actor_id,'owner'))
BEGIN
    SELECT RAISE(ABORT,'relationship review requires owner');
END;
CREATE TRIGGER emotion_review_actor BEFORE INSERT ON emotion_reviews
WHEN NOT EXISTS (SELECT 1 FROM actors WHERE (owner_id,id,kind)=(NEW.owner_id,NEW.actor_id,'owner'))
BEGIN
    SELECT RAISE(ABORT,'emotion review requires owner');
END;
