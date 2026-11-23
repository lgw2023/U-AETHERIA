-- M1.1 is additive. Only M1.0 scoped experience sources can become evidence.
CREATE UNIQUE INDEX memory_experience_scope ON experience_sources(owner_id,character_id,source_event_id);

CREATE TABLE memory_subjects (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('owner','character','external')),
    actor_id TEXT,
    label TEXT,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    FOREIGN KEY(owner_id,actor_id) REFERENCES actors(owner_id,id),
    CHECK ((kind='external' AND actor_id IS NULL AND label IS NOT NULL)
        OR (kind!='external' AND actor_id IS NOT NULL AND actor_id=id AND label IS NULL))
);
CREATE TRIGGER memory_subject_scope BEFORE INSERT ON memory_subjects
WHEN NEW.actor_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM actors a WHERE a.owner_id=NEW.owner_id AND a.id=NEW.actor_id
      AND a.kind=NEW.kind AND (a.kind='owner' OR a.character_id=NEW.character_id)
)
BEGIN
    SELECT RAISE(ABORT,'memory actor out of scope');
END;
CREATE TRIGGER memory_subject_identity BEFORE UPDATE ON memory_subjects
BEGIN
    SELECT RAISE(ABORT,'memory subject identity is immutable');
END;

CREATE TABLE memory_evidence (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    permission_version INTEGER NOT NULL CHECK (permission_version>0),
    visibility_scope TEXT NOT NULL CHECK (visibility_scope='character_private'),
    granted_by TEXT NOT NULL,
    granted_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,id),
    UNIQUE(owner_id,character_id,source_event_id),
    FOREIGN KEY(owner_id,character_id,source_event_id)
        REFERENCES experience_sources(owner_id,character_id,source_event_id),
    FOREIGN KEY(owner_id,granted_by) REFERENCES actors(owner_id,id)
);
CREATE TABLE memory_items (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    memory_type TEXT NOT NULL CHECK (memory_type IN ('fact','summary','reflection','model')),
    topic TEXT NOT NULL,
    visibility_scope TEXT NOT NULL CHECK (visibility_scope='character_private'),
    UNIQUE(owner_id,character_id,id),
    UNIQUE(owner_id,character_id,subject_actor_id,memory_type,topic,visibility_scope),
    FOREIGN KEY(owner_id,character_id,subject_actor_id) REFERENCES memory_subjects(owner_id,character_id,id)
);
CREATE TABLE memory_candidates (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT,
    subject_kind TEXT NOT NULL CHECK (subject_kind IN ('owner','character','external','unknown')),
    memory_type TEXT NOT NULL CHECK (memory_type IN ('fact','summary','reflection','model')),
    topic TEXT NOT NULL,
    content TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK (sensitivity IN ('ordinary','restricted')),
    visibility_scope TEXT NOT NULL CHECK (visibility_scope='character_private'),
    permission_version INTEGER NOT NULL CHECK (permission_version>0),
    occurred_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    importance REAL NOT NULL CHECK (importance BETWEEN 0 AND 1),
    explicit_request INTEGER NOT NULL CHECK (explicit_request IN (0,1)),
    version INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected')),
    signature TEXT NOT NULL,
    base_version INTEGER NOT NULL,
    memory_id TEXT,
    created_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,id),
    UNIQUE(owner_id,character_id,signature),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    FOREIGN KEY(owner_id,character_id,subject_actor_id) REFERENCES memory_subjects(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,memory_id) REFERENCES memory_items(owner_id,character_id,id)
);
CREATE TRIGGER memory_candidate_subject_insert BEFORE INSERT ON memory_candidates
WHEN NEW.subject_actor_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM memory_subjects WHERE owner_id=NEW.owner_id AND character_id=NEW.character_id
      AND id=NEW.subject_actor_id AND kind=NEW.subject_kind
)
BEGIN
    SELECT RAISE(ABORT,'candidate subject mismatch');
END;
CREATE TRIGGER memory_candidate_subject_update BEFORE UPDATE OF subject_actor_id,subject_kind ON memory_candidates
WHEN NEW.subject_actor_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM memory_subjects WHERE owner_id=NEW.owner_id AND character_id=NEW.character_id
      AND id=NEW.subject_actor_id AND kind=NEW.subject_kind
)
BEGIN
    SELECT RAISE(ABORT,'candidate subject mismatch');
END;

CREATE TABLE memory_extractions (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    candidate_id TEXT,
    extractor TEXT NOT NULL,
    model TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    explicit_request INTEGER NOT NULL CHECK (explicit_request IN (0,1)),
    created_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,evidence_id),
    FOREIGN KEY(owner_id,character_id,evidence_id) REFERENCES memory_evidence(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES memory_candidates(owner_id,character_id,id)
);
CREATE INDEX memory_candidate_evidence ON memory_extractions(owner_id,character_id,candidate_id);
CREATE TABLE memory_reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    candidate_id TEXT,
    memory_id TEXT,
    action TEXT NOT NULL CHECK (action IN ('edit','accept','reject','update','correct','forget')),
    result TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,request_key),
    UNIQUE(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES memory_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,memory_id) REFERENCES memory_items(owner_id,character_id,id),
    FOREIGN KEY(owner_id,created_by) REFERENCES actors(owner_id,id)
);
CREATE INDEX memory_reviews_scope ON memory_reviews(owner_id,character_id,seq);

CREATE TABLE memory_versions (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version>0),
    content TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK (sensitivity='ordinary'),
    permission_version INTEGER NOT NULL CHECK (permission_version>0),
    occurred_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    valid_from INTEGER NOT NULL,
    valid_until INTEGER CHECK (valid_until>=valid_from),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    importance REAL NOT NULL CHECK (importance BETWEEN 0 AND 1),
    status TEXT NOT NULL CHECK (status IN ('active','historical')),
    change_reason TEXT NOT NULL CHECK (change_reason IN ('accepted','temporal_update','user_correction')),
    review_id TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,memory_id) REFERENCES memory_items(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,review_id) REFERENCES memory_reviews(owner_id,character_id,id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY(owner_id,created_by) REFERENCES actors(owner_id,id)
);
CREATE UNIQUE INDEX memory_current_version ON memory_versions(owner_id,character_id,memory_id) WHERE status='active';
CREATE TABLE memory_source_links (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,memory_id,version,evidence_id),
    FOREIGN KEY(owner_id,character_id,memory_id,version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version),
    FOREIGN KEY(owner_id,character_id,evidence_id) REFERENCES memory_evidence(owner_id,character_id,id)
);
CREATE INDEX memory_links_evidence ON memory_source_links(owner_id,character_id,evidence_id);
CREATE TABLE memory_tombstones (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    review_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,memory_id),
    UNIQUE(owner_id,character_id,seq),
    FOREIGN KEY(owner_id,character_id,memory_id) REFERENCES memory_items(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,review_id) REFERENCES memory_reviews(owner_id,character_id,id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE TABLE memory_suppressed_sources (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    tombstone_seq INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,evidence_id),
    FOREIGN KEY(owner_id,character_id,evidence_id) REFERENCES memory_evidence(owner_id,character_id,id),
    FOREIGN KEY(owner_id,character_id,tombstone_seq) REFERENCES memory_tombstones(owner_id,character_id,seq)
);
CREATE TABLE memory_invalidations (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    reason TEXT NOT NULL CHECK (reason IN ('superseded','forgotten','source_suppressed')),
    created_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id,character_id,memory_id,version)
        REFERENCES memory_versions(owner_id,character_id,memory_id,version)
);
CREATE INDEX memory_invalidations_scope ON memory_invalidations(owner_id,character_id,seq);
CREATE VIEW memory_suppressed_turns AS
    SELECT DISTINCT x.owner_id,x.character_id,x.operation FROM memory_suppressed_sources s
    JOIN memory_evidence e USING(owner_id,character_id)
    JOIN experience_sources x USING(owner_id,character_id,source_event_id)
    WHERE e.id=s.evidence_id;
