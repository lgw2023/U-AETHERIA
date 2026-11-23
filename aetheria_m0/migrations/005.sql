-- M1.2 local Persona authority. All character data stays in the original database.
CREATE TABLE personas (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0,1)),
    PRIMARY KEY(owner_id,character_id),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE TABLE persona_fields (
    id TEXT PRIMARY KEY,
    field_group TEXT NOT NULL CHECK (field_group IN ('identity','core','trait','dynamic','relationship')),
    value_schema TEXT NOT NULL,
    -- 'review_only' is the deliberately unresolved local policy.
    mutability TEXT NOT NULL CHECK (mutability IN ('immutable','user_only','auto_with_evidence','dynamic','review_only')),
    visibility_scope TEXT NOT NULL CHECK (visibility_scope='character_private'),
    provenance_policy TEXT NOT NULL,
    evidence_requirements INTEGER NOT NULL CHECK (evidence_requirements>=0),
    version INTEGER NOT NULL CHECK (version>0)
);
INSERT INTO persona_fields VALUES
    ('character_id','identity','stable_id','immutable','character_private','identity_authority',0,1),
    ('values','core','scoped_text','review_only','character_private','user_or_reviewed',3,1),
    ('core_trait','core','scoped_text','review_only','character_private','user_or_reviewed',3,1),
    ('self_definition','core','scoped_text','review_only','character_private','user_or_reviewed',3,1),
    ('boundaries','core','scoped_text','review_only','character_private','user_or_reviewed',3,1),
    ('interest','trait','scoped_text','review_only','character_private','user_or_reviewed',2,1),
    ('habit','trait','scoped_text','review_only','character_private','user_or_reviewed',2,1),
    ('expression_style','trait','scoped_text','review_only','character_private','user_or_reviewed',2,1),
    ('interaction_preference','trait','scoped_text','review_only','character_private','user_or_reviewed',2,1),
    ('energy','dynamic','external','dynamic','character_private','separate_state',0,1),
    ('relationship','relationship','external','immutable','character_private','separate_state',0,1);

CREATE TABLE persona_versions (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version>0),
    parent_version INTEGER,
    restored_from INTEGER,
    candidate_id TEXT,
    action TEXT NOT NULL CHECK (action IN ('initial','edit','accept','auto','rollback')),
    created_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,version),
    CHECK ((version=1 AND action='initial' AND parent_version IS NULL) OR
           (version>1 AND action!='initial' AND parent_version IS NOT NULL AND parent_version=version-1)),
    CHECK ((action='rollback')=(restored_from IS NOT NULL)),
    CHECK (restored_from IS NULL OR restored_from<version),
    CHECK ((action IN ('accept','auto'))=(candidate_id IS NOT NULL)),
    FOREIGN KEY(owner_id,character_id) REFERENCES personas(owner_id,character_id),
    FOREIGN KEY(owner_id,character_id,parent_version) REFERENCES persona_versions(owner_id,character_id,version),
    FOREIGN KEY(owner_id,character_id,restored_from) REFERENCES persona_versions(owner_id,character_id,version),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES evolution_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,created_by) REFERENCES actors(owner_id,id)
);
CREATE TABLE persona_field_values (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    field_id TEXT NOT NULL REFERENCES persona_fields(id),
    field_version INTEGER NOT NULL CHECK (field_version>0),
    value TEXT NOT NULL CHECK (json_valid(value)),
    origin_version INTEGER NOT NULL CHECK (origin_version<=version),
    PRIMARY KEY(owner_id,character_id,version,field_id),
    FOREIGN KEY(owner_id,character_id,version) REFERENCES persona_versions(owner_id,character_id,version),
    FOREIGN KEY(owner_id,character_id,origin_version,field_id)
        REFERENCES persona_field_values(owner_id,character_id,version,field_id)
);
CREATE TABLE evolution_candidates (
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    base_persona_version INTEGER NOT NULL,
    permission_version INTEGER NOT NULL CHECK (permission_version>0),
    visibility_scope TEXT NOT NULL CHECK (visibility_scope='character_private'),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    extractor TEXT NOT NULL,
    model TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    reason TEXT NOT NULL,
    signature TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','rejected','stale','invalid')),
    version INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,id),
    UNIQUE(owner_id,character_id,signature),
    FOREIGN KEY(owner_id,character_id,base_persona_version) REFERENCES persona_versions(owner_id,character_id,version),
    FOREIGN KEY(owner_id,character_id,subject_actor_id) REFERENCES memory_subjects(owner_id,character_id,id)
);
CREATE TABLE evolution_candidate_changes (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    field_id TEXT NOT NULL REFERENCES persona_fields(id),
    suggested_value TEXT NOT NULL CHECK (json_valid(suggested_value)),
    edited_value TEXT CHECK (json_valid(edited_value)),
    PRIMARY KEY(owner_id,character_id,candidate_id),
    UNIQUE(owner_id,character_id,candidate_id,field_id),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES evolution_candidates(owner_id,character_id,id)
);
CREATE UNIQUE INDEX evolution_evidence_identity ON memory_evidence(owner_id,character_id,id,source_event_id);
CREATE TABLE evolution_evidence (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    field_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    memory_version INTEGER NOT NULL,
    evidence_id TEXT NOT NULL,
    source_event_id TEXT NOT NULL,
    authorized_by TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,candidate_id,evidence_id),
    -- Independent source consumption survives version changes, rejection and rollback.
    UNIQUE(owner_id,character_id,field_id,source_event_id),
    FOREIGN KEY(owner_id,character_id,candidate_id,field_id)
        REFERENCES evolution_candidate_changes(owner_id,character_id,candidate_id,field_id),
    FOREIGN KEY(owner_id,character_id,memory_id,memory_version,evidence_id)
        REFERENCES memory_source_links(owner_id,character_id,memory_id,version,evidence_id),
    FOREIGN KEY(owner_id,character_id,evidence_id,source_event_id)
        REFERENCES memory_evidence(owner_id,character_id,id,source_event_id),
    FOREIGN KEY(owner_id,authorized_by) REFERENCES actors(owner_id,id)
);
CREATE TABLE persona_reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    candidate_id TEXT,
    action TEXT NOT NULL CHECK (action IN ('edit','accept','auto','reject','edit_candidate','lock','pause','rollback')),
    result TEXT NOT NULL CHECK (json_valid(result)),
    created_by TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,request_key),
    FOREIGN KEY(owner_id,character_id) REFERENCES personas(owner_id,character_id),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES evolution_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,created_by) REFERENCES actors(owner_id,id)
);
CREATE INDEX persona_audit_scope ON persona_reviews(owner_id,character_id,seq);
CREATE TABLE persona_locks (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    field_id TEXT NOT NULL REFERENCES persona_fields(id),
    locked INTEGER NOT NULL CHECK (locked IN (0,1)),
    updated_by TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,field_id),
    FOREIGN KEY(owner_id,character_id) REFERENCES personas(owner_id,character_id),
    FOREIGN KEY(owner_id,updated_by) REFERENCES actors(owner_id,id)
);
CREATE TABLE persona_change_history (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    field_id TEXT NOT NULL REFERENCES persona_fields(id),
    PRIMARY KEY(owner_id,character_id,version,field_id),
    FOREIGN KEY(owner_id,character_id,version) REFERENCES persona_versions(owner_id,character_id,version)
);

INSERT INTO personas(owner_id,character_id) SELECT owner_id,id FROM characters;
INSERT INTO persona_versions(owner_id,character_id,version,action,created_by,created_at)
    SELECT c.owner_id,c.id,1,'initial',a.id,c.created_at FROM characters c
    JOIN actors a ON a.owner_id=c.owner_id AND a.kind='owner';
CREATE TRIGGER persona_on_character_created AFTER INSERT ON characters
BEGIN
    INSERT INTO personas(owner_id,character_id) VALUES (NEW.owner_id,NEW.id);
    INSERT INTO persona_versions(owner_id,character_id,version,action,created_by,created_at)
        SELECT NEW.owner_id,NEW.id,1,'initial',id,NEW.created_at
        FROM actors WHERE owner_id=NEW.owner_id AND kind='owner';
END;
CREATE TRIGGER persona_reject_unversioned_fields BEFORE INSERT ON persona_field_values
WHEN NOT EXISTS (SELECT 1 FROM persona_fields WHERE id=NEW.field_id AND version=NEW.field_version
                  AND field_group IN ('core','trait'))
BEGIN
    SELECT RAISE(ABORT,'field out of persona');
END;
CREATE TRIGGER evolution_character_subject BEFORE INSERT ON evolution_candidates
WHEN NOT EXISTS (SELECT 1 FROM memory_subjects
    WHERE (owner_id,character_id,id,kind)=(NEW.owner_id,NEW.character_id,NEW.subject_actor_id,'character'))
BEGIN
    SELECT RAISE(ABORT,'evolution subject out of scope');
END;
CREATE TRIGGER evolution_memory_subject BEFORE INSERT ON evolution_evidence
WHEN NOT EXISTS (SELECT 1 FROM evolution_candidates c JOIN memory_items m
    ON (m.owner_id,m.character_id,m.id)=(NEW.owner_id,NEW.character_id,NEW.memory_id)
    WHERE (c.owner_id,c.character_id,c.id,c.subject_actor_id)=(NEW.owner_id,NEW.character_id,NEW.candidate_id,m.subject_actor_id))
BEGIN
    SELECT RAISE(ABORT,'evolution evidence subject out of scope');
END;

-- Locally authorized Owner actions and automated test decisions have distinct principals.
CREATE TRIGGER persona_version_author BEFORE INSERT ON persona_versions
WHEN NOT EXISTS (SELECT 1 FROM actors
    WHERE (owner_id,id)=(NEW.owner_id,NEW.created_by)
      AND ((NEW.action<>'auto' AND kind='owner')
        OR (NEW.action='auto' AND character_id=NEW.character_id AND kind='agent')))
BEGIN
    SELECT RAISE(ABORT,'persona version author out of scope');
END;
CREATE TRIGGER persona_review_author BEFORE INSERT ON persona_reviews
WHEN NOT EXISTS (SELECT 1 FROM actors
    WHERE (owner_id,id)=(NEW.owner_id,NEW.created_by)
      AND ((NEW.action<>'auto' AND kind='owner')
        OR (NEW.action='auto' AND character_id=NEW.character_id AND kind='agent')))
BEGIN
    SELECT RAISE(ABORT,'persona review author out of scope');
END;
CREATE TRIGGER evolution_evidence_owner_grant BEFORE INSERT ON evolution_evidence
WHEN NOT EXISTS (SELECT 1 FROM actors WHERE (owner_id,id,kind)=(NEW.owner_id,NEW.authorized_by,'owner'))
BEGIN
    SELECT RAISE(ABORT,'evolution grant out of scope');
END;
CREATE TRIGGER persona_version_append_only BEFORE UPDATE ON persona_versions
BEGIN
    SELECT RAISE(ABORT,'persona versions are immutable');
END;
CREATE TRIGGER persona_value_append_only BEFORE UPDATE ON persona_field_values
BEGIN
    SELECT RAISE(ABORT,'persona values are immutable');
END;
CREATE TRIGGER evolution_evidence_append_only BEFORE UPDATE ON evolution_evidence
BEGIN
    SELECT RAISE(ABORT,'evolution evidence is immutable');
END;
