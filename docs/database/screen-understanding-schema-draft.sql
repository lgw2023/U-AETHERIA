-- U-AETHERIA M2.3 Screen Understanding schema proposal.
-- DESIGN DRAFT ONLY: do not execute as a migration.
-- Preserve v7 L1 perception_grants semantics until an approved v8 migration exists.
-- This draft deliberately includes scope-validation triggers; the final migration
-- must preserve equivalent constraints during v7 -> v8 backfill and rollback.

CREATE TABLE perception_authorizations_v2 (
    permission_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    character_id TEXT NOT NULL,
    data_category TEXT NOT NULL CHECK (
        data_category IN ('screen_image', 'screen_summary', 'screen_capture_metadata')
    ),
    purpose TEXT NOT NULL CHECK (
        purpose IN (
            'local_capture',
            'provider_processing',
            'local_storage',
            'memory_extraction',
            'proactive_use'
        )
    ),
    recipient_id TEXT NOT NULL,
    scope_type TEXT NOT NULL CHECK (
        scope_type IN ('one_shot_request', 'conversation', 'character')
    ),
    scope_ref TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('granted', 'paused', 'revoked', 'expired')),
    version INTEGER NOT NULL CHECK (version > 0),
    policy_version TEXT NOT NULL,
    request_id TEXT,
    granted_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked_at INTEGER,
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, id),
    UNIQUE(permission_id, owner_id),
    UNIQUE(owner_id, request_id, purpose, recipient_id),
    CHECK (expires_at > granted_at),
    CHECK ((status = 'revoked') = (revoked_at IS NOT NULL)),
    CHECK (
        (scope_type = 'one_shot_request' AND request_id IS NOT NULL AND scope_ref = request_id)
        OR (scope_type = 'conversation' AND request_id IS NULL)
        OR (scope_type = 'character' AND request_id IS NULL AND scope_ref = character_id)
    ),
    CHECK (
        (purpose = 'local_capture' AND data_category IN ('screen_image', 'screen_capture_metadata'))
        OR (purpose = 'provider_processing' AND data_category = 'screen_image')
        OR (purpose = 'local_storage' AND data_category IN ('screen_image', 'screen_summary', 'screen_capture_metadata'))
        OR (purpose = 'memory_extraction' AND data_category = 'screen_summary')
        OR (purpose = 'proactive_use' AND data_category = 'screen_summary')
    ),
    CHECK (
        (purpose = 'provider_processing' AND recipient_id <> 'local_core')
        OR (purpose <> 'provider_processing' AND recipient_id = 'local_core')
    )
);

CREATE INDEX perception_authorizations_lookup
    ON perception_authorizations_v2(owner_id, character_id, data_category, purpose, status);

CREATE TRIGGER perception_authorizations_conversation_scope_insert
BEFORE INSERT ON perception_authorizations_v2
WHEN NEW.scope_type = 'conversation' AND NOT EXISTS (
    SELECT 1 FROM conversations c
    WHERE c.owner_id = NEW.owner_id
      AND c.character_id = NEW.character_id
      AND c.id = NEW.scope_ref
)
BEGIN
    SELECT RAISE(ABORT, 'authorization conversation scope mismatch');
END;

CREATE TRIGGER perception_authorizations_conversation_scope_update
BEFORE UPDATE OF owner_id, character_id, scope_type, scope_ref ON perception_authorizations_v2
WHEN NEW.scope_type = 'conversation' AND NOT EXISTS (
    SELECT 1 FROM conversations c
    WHERE c.owner_id = NEW.owner_id
      AND c.character_id = NEW.character_id
      AND c.id = NEW.scope_ref
)
BEGIN
    SELECT RAISE(ABORT, 'authorization conversation scope mismatch');
END;

-- conversation_turns.id is globally unique, but the composite index makes the
-- Owner/Character/Conversation scope explicit in the capture foreign key.
CREATE UNIQUE INDEX conversation_turn_capture_scope
    ON conversation_turns(owner_id, character_id, conversation_id, id);

CREATE TABLE screen_capture_requests (
    capture_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    character_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    turn_id TEXT,
    capture_generation INTEGER NOT NULL CHECK (capture_generation > 0),
    state TEXT NOT NULL CHECK (
        state IN (
            'requested', 'picker_presented', 'capturing', 'captured',
            'awaiting_provider_approval', 'sending', 'processing',
            'result_ready', 'cancelled', 'expired', 'revoked', 'failed'
        )
    ),
    target_kind TEXT CHECK (target_kind IN ('window', 'display')),
    capture_permission_id TEXT,
    capture_permission_version INTEGER,
    provider_permission_id TEXT,
    provider_permission_version INTEGER,
    provider_id TEXT,
    route_version TEXT,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    captured_at INTEGER,
    provider_sent_at INTEGER,
    completed_at INTEGER,
    failure_code TEXT,
    FOREIGN KEY(owner_id, character_id, conversation_id)
        REFERENCES conversations(owner_id, character_id, id),
    FOREIGN KEY(owner_id, character_id, conversation_id, turn_id)
        REFERENCES conversation_turns(owner_id, character_id, conversation_id, id),
    UNIQUE(owner_id, request_id),
    UNIQUE(owner_id, capture_id),
    FOREIGN KEY(capture_permission_id, owner_id)
        REFERENCES perception_authorizations_v2(permission_id, owner_id),
    FOREIGN KEY(provider_permission_id, owner_id)
        REFERENCES perception_authorizations_v2(permission_id, owner_id),
    CHECK (expires_at > created_at),
    CHECK (
        (capture_permission_id IS NULL AND capture_permission_version IS NULL)
        OR (capture_permission_id IS NOT NULL AND capture_permission_version > 0)
    ),
    CHECK (
        (provider_permission_id IS NULL AND provider_permission_version IS NULL
            AND provider_id IS NULL AND route_version IS NULL)
        OR (provider_permission_id IS NOT NULL AND provider_permission_version > 0
            AND provider_id IS NOT NULL AND route_version IS NOT NULL)
    ),
    CHECK (captured_at IS NULL OR captured_at >= created_at),
    CHECK (provider_sent_at IS NULL OR (captured_at IS NOT NULL AND provider_sent_at >= captured_at))
);

CREATE INDEX screen_capture_requests_scope
    ON screen_capture_requests(owner_id, character_id, conversation_id, created_at);

CREATE TRIGGER screen_capture_request_capture_grant_insert
BEFORE INSERT ON screen_capture_requests
WHEN NEW.capture_permission_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM perception_authorizations_v2 a
    WHERE a.permission_id = NEW.capture_permission_id
      AND a.owner_id = NEW.owner_id
      AND a.character_id = NEW.character_id
      AND a.data_category = 'screen_image'
      AND a.purpose = 'local_capture'
      AND a.recipient_id = 'local_core'
      AND a.scope_type = 'one_shot_request'
      AND a.scope_ref = NEW.request_id
      AND a.request_id = NEW.request_id
      AND a.status = 'granted'
      AND a.version = NEW.capture_permission_version
      AND a.expires_at >= NEW.expires_at
)
BEGIN
    SELECT RAISE(ABORT, 'capture grant scope or version mismatch');
END;

CREATE TRIGGER screen_capture_request_capture_grant_update
BEFORE UPDATE OF owner_id, character_id, request_id, capture_permission_id,
                 capture_permission_version, expires_at ON screen_capture_requests
WHEN NEW.capture_permission_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM perception_authorizations_v2 a
    WHERE a.permission_id = NEW.capture_permission_id
      AND a.owner_id = NEW.owner_id
      AND a.character_id = NEW.character_id
      AND a.data_category = 'screen_image'
      AND a.purpose = 'local_capture'
      AND a.recipient_id = 'local_core'
      AND a.scope_type = 'one_shot_request'
      AND a.scope_ref = NEW.request_id
      AND a.request_id = NEW.request_id
      AND a.status = 'granted'
      AND a.version = NEW.capture_permission_version
      AND a.expires_at >= NEW.expires_at
)
BEGIN
    SELECT RAISE(ABORT, 'capture grant scope or version mismatch');
END;

CREATE TRIGGER screen_capture_request_provider_grant_insert
BEFORE INSERT ON screen_capture_requests
WHEN NEW.provider_permission_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM perception_authorizations_v2 a
    WHERE a.permission_id = NEW.provider_permission_id
      AND a.owner_id = NEW.owner_id
      AND a.character_id = NEW.character_id
      AND a.data_category = 'screen_image'
      AND a.purpose = 'provider_processing'
      AND a.recipient_id = NEW.provider_id
      AND a.scope_type = 'one_shot_request'
      AND a.scope_ref = NEW.request_id
      AND a.request_id = NEW.request_id
      AND a.status = 'granted'
      AND a.version = NEW.provider_permission_version
      AND a.expires_at >= NEW.expires_at
)
BEGIN
    SELECT RAISE(ABORT, 'provider grant recipient, scope or version mismatch');
END;

CREATE TRIGGER screen_capture_request_provider_grant_update
BEFORE UPDATE OF owner_id, character_id, request_id, provider_permission_id,
                 provider_permission_version, provider_id, route_version, expires_at
ON screen_capture_requests
WHEN NEW.provider_permission_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM perception_authorizations_v2 a
    WHERE a.permission_id = NEW.provider_permission_id
      AND a.owner_id = NEW.owner_id
      AND a.character_id = NEW.character_id
      AND a.data_category = 'screen_image'
      AND a.purpose = 'provider_processing'
      AND a.recipient_id = NEW.provider_id
      AND a.scope_type = 'one_shot_request'
      AND a.scope_ref = NEW.request_id
      AND a.request_id = NEW.request_id
      AND a.status = 'granted'
      AND a.version = NEW.provider_permission_version
      AND a.expires_at >= NEW.expires_at
)
BEGIN
    SELECT RAISE(ABORT, 'provider grant recipient, scope or version mismatch');
END;

CREATE TABLE screen_capture_artifacts (
    artifact_id TEXT PRIMARY KEY,
    capture_id TEXT NOT NULL UNIQUE REFERENCES screen_capture_requests(capture_id),
    media_type TEXT NOT NULL,
    pixel_width INTEGER NOT NULL CHECK (pixel_width > 0),
    pixel_height INTEGER NOT NULL CHECK (pixel_height > 0),
    byte_count INTEGER NOT NULL CHECK (byte_count > 0),
    content_sha256 TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    cleanup_state TEXT NOT NULL CHECK (cleanup_state IN ('pending', 'completed', 'failed')),
    cleaned_at INTEGER,
    CHECK (expires_at >= created_at),
    CHECK (
        (cleanup_state = 'completed' AND cleaned_at IS NOT NULL)
        OR (cleanup_state IN ('pending', 'failed') AND cleaned_at IS NULL)
    )
    -- No image BLOB, user path, reusable URL, or provider credential is stored here.
);

CREATE TABLE screen_capture_processing (
    processing_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    capture_id TEXT NOT NULL,
    provider_permission_id TEXT NOT NULL,
    provider_permission_version INTEGER NOT NULL CHECK (provider_permission_version > 0),
    provider_id TEXT NOT NULL,
    route_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('approved', 'sending', 'sent', 'processing', 'completed',
                   'cancelled', 'expired', 'revoked', 'failed', 'unknown')
    ),
    provider_request_id TEXT,
    sent_at INTEGER,
    completed_at INTEGER,
    result_disposition TEXT NOT NULL CHECK (
        result_disposition IN ('discarded', 'available_to_current_turn', 'unavailable')
    ),
    FOREIGN KEY(owner_id, capture_id)
        REFERENCES screen_capture_requests(owner_id, capture_id),
    FOREIGN KEY(provider_permission_id, owner_id)
        REFERENCES perception_authorizations_v2(permission_id, owner_id),
    UNIQUE(capture_id, provider_permission_id),
    CHECK (sent_at IS NULL OR completed_at IS NULL OR completed_at >= sent_at)
);

CREATE TRIGGER screen_capture_processing_provider_grant_insert
BEFORE INSERT ON screen_capture_processing
WHEN NOT EXISTS (
    SELECT 1
    FROM screen_capture_requests c
    JOIN perception_authorizations_v2 a
      ON a.permission_id = NEW.provider_permission_id
     AND a.owner_id = NEW.owner_id
    WHERE c.owner_id = NEW.owner_id
      AND c.capture_id = NEW.capture_id
      AND c.provider_permission_id = NEW.provider_permission_id
      AND c.provider_permission_version = NEW.provider_permission_version
      AND c.provider_id = NEW.provider_id
      AND c.route_version = NEW.route_version
      AND a.character_id = c.character_id
      AND a.data_category = 'screen_image'
      AND a.purpose = 'provider_processing'
      AND a.recipient_id = NEW.provider_id
      AND a.scope_type = 'one_shot_request'
      AND a.scope_ref = c.request_id
      AND a.request_id = c.request_id
      AND a.status = 'granted'
      AND a.version = NEW.provider_permission_version
)
BEGIN
    SELECT RAISE(ABORT, 'processing recipient or provider grant mismatch');
END;

-- Migration review must define v7 grant backfill, idempotency, retention,
-- crash cleanup, indexes, foreign_key_check and failure-injection rollback.
