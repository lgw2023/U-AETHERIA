-- A NULL candidate appends a stop to the same character's immutable version chain.
ALTER TABLE emotion_state_versions RENAME TO previous_emotion_versions;
DROP TRIGGER emotion_review_actor;
ALTER TABLE emotion_reviews RENAME TO previous_emotion_reviews;
CREATE TABLE emotion_state_versions (
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_actor_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version>0),
    parent_version INTEGER,
    candidate_id TEXT UNIQUE,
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
    action TEXT NOT NULL CHECK (action IN ('accept','reject','stop')),
    candidate_id TEXT CHECK ((action='stop')=(candidate_id IS NULL)),
    actor_id TEXT NOT NULL,
    result TEXT NOT NULL CHECK (json_valid(result)),
    created_at INTEGER NOT NULL,
    UNIQUE(owner_id,character_id,request_key),
    FOREIGN KEY(owner_id,character_id,candidate_id) REFERENCES emotion_candidates(owner_id,character_id,id),
    FOREIGN KEY(owner_id,actor_id) REFERENCES actors(owner_id,id)
);

INSERT INTO emotion_state_versions(rowid,owner_id,character_id,subject_actor_id,version,parent_version,candidate_id,updated_at)
    SELECT rowid,* FROM previous_emotion_versions ORDER BY version;
INSERT INTO emotion_reviews SELECT * FROM previous_emotion_reviews;
-- Preserve the existing autoincrement watermark, including an unused ledger.
DELETE FROM sqlite_sequence WHERE name='emotion_reviews';
UPDATE sqlite_sequence SET name='emotion_reviews' WHERE name='previous_emotion_reviews';
DROP TABLE previous_emotion_reviews;
DROP TABLE previous_emotion_versions;
CREATE TRIGGER emotion_review_actor BEFORE INSERT ON emotion_reviews
WHEN NOT EXISTS (SELECT 1 FROM actors WHERE (owner_id,id,kind)=(NEW.owner_id,NEW.actor_id,'owner'))
BEGIN
    SELECT RAISE(ABORT,'emotion review requires owner');
END;

CREATE TABLE emotion_expiry_floor (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, expired_through INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE TABLE social_use (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('wording','expression')),
    permission_version INTEGER NOT NULL, version INTEGER NOT NULL CHECK(version>0),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    PRIMARY KEY(owner_id,character_id,purpose),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE TRIGGER retire_social_use AFTER UPDATE OF state,permission_version ON characters
WHEN NEW.state<>OLD.state OR NEW.permission_version<>OLD.permission_version
BEGIN
    UPDATE social_use SET enabled=0,version=version+1,permission_version=NEW.permission_version
    WHERE owner_id=NEW.owner_id AND character_id=NEW.id;
END;
CREATE TABLE social_operations (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, request_key TEXT NOT NULL,
    request_hash TEXT NOT NULL, result TEXT NOT NULL CHECK(json_valid(result)),
    PRIMARY KEY(owner_id,character_id,request_key),
    FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE TABLE proactive_social (
    event_id TEXT PRIMARY KEY REFERENCES proactive_events(event_id) ON DELETE CASCADE,
    frozen TEXT NOT NULL CHECK(json_valid(frozen)), visual TEXT CHECK(json_valid(visual))
);

-- The SDK transport checks proactive_events in its final pre-fetch transaction.
-- Retire the original event in the same commit as a change to its frozen basis.
CREATE TRIGGER social_use_event AFTER UPDATE ON social_use BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='social_state_changed',
        settled_at=CAST(strftime('%s','now') AS INTEGER)*1000
    WHERE status IN ('pending','claimed','displayed') AND owner_id=NEW.owner_id AND character_id=NEW.character_id
        AND event_id IN (SELECT event_id FROM proactive_social WHERE json_type(frozen,'$.'||NEW.purpose)='object');
END;
CREATE TRIGGER social_relation_event AFTER INSERT ON relationship_events BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='social_state_changed',
        settled_at=CAST(strftime('%s','now') AS INTEGER)*1000
    WHERE status IN ('pending','claimed','displayed') AND owner_id=NEW.owner_id AND character_id=NEW.character_id
        AND event_id IN (SELECT s.event_id FROM proactive_social s JOIN relationship_candidates c
             ON c.id=json_extract(s.frozen,'$.wording.candidate_id')
             WHERE (c.subject_actor_id,c.scope_id,c.dimension)=(NEW.subject_actor_id,NEW.scope_id,NEW.dimension));
END;
CREATE TRIGGER social_emotion_event AFTER INSERT ON emotion_state_versions BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='social_state_changed', settled_at=NEW.updated_at
    WHERE status IN ('pending','claimed','displayed') AND owner_id=NEW.owner_id AND character_id=NEW.character_id
        AND event_id IN (SELECT event_id FROM proactive_social WHERE json_type(frozen,'$.expression')='object');
END;
CREATE TRIGGER social_relationship_evidence_event AFTER INSERT ON relationship_invalidations BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='social_state_changed', settled_at=NEW.recorded_at
    WHERE status IN ('pending','claimed','displayed') AND event_id IN
        (SELECT event_id FROM proactive_social WHERE json_extract(frozen,'$.wording.candidate_id')=NEW.candidate_id);
END;
CREATE TRIGGER social_emotion_evidence_event AFTER INSERT ON emotion_invalidations BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='social_state_changed', settled_at=NEW.recorded_at
    WHERE status IN ('pending','claimed','displayed') AND event_id IN
        (SELECT event_id FROM proactive_social WHERE json_extract(frozen,'$.expression.candidate_id')=NEW.candidate_id);
END;

CREATE TRIGGER social_local_chat_priority AFTER INSERT ON queue BEGIN
    UPDATE proactive_events SET status='suppressed', outcome='user_interaction',
        settled_at=CAST(strftime('%s','now') AS INTEGER)*1000
    WHERE status IN ('pending','claimed','displayed') AND content_mode='local'
        AND event_id IN (SELECT event_id FROM proactive_social WHERE frozen<>'{}');
END;

CREATE TABLE social_profile_selection (
    owner_id TEXT PRIMARY KEY REFERENCES owners(id), selection TEXT NOT NULL
);
CREATE TABLE social_review_revision (
    owner_id TEXT NOT NULL, character_id TEXT NOT NULL, revision INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id), FOREIGN KEY(owner_id,character_id) REFERENCES characters(owner_id,id)
);
CREATE TRIGGER social_revision_memory_reviews_insert AFTER INSERT ON memory_reviews BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER social_revision_relationship_candidates_insert AFTER INSERT ON relationship_candidates BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER social_revision_emotion_candidates_insert AFTER INSERT ON emotion_candidates BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER social_revision_relationship_reviews_insert AFTER INSERT ON relationship_reviews BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER social_revision_emotion_reviews_insert AFTER INSERT ON emotion_reviews BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER social_revision_social_use_insert AFTER INSERT ON social_use BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
CREATE TRIGGER social_revision_social_use_update AFTER UPDATE ON social_use BEGIN
    INSERT INTO social_review_revision VALUES(NEW.owner_id,NEW.character_id,1)
    ON CONFLICT(owner_id,character_id) DO UPDATE SET revision=revision+1;
END;
