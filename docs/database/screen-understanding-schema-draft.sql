-- U-AETHERIA M2.3 Screen Understanding schema proposal.
-- DESIGN DRAFT ONLY: do not execute as a migration.
-- Preserve v7 L1 perception_grants semantics until an approved v8 migration exists.

CREATE TABLE perception_authorizations_v2 (
    permission_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(id),
    character_id TEXT,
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
    scope_ref TEXT,
    status TEXT NOT NULL CHECK (status IN ('granted', 'paused', 'revoked', 'expired')),
    version INTEGER NOT NULL CHECK (version > 0),
    policy_version TEXT NOT NULL,
    request_id TEXT,
    granted_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked_at INTEGER,
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, id),
    UNIQUE(permission_id, owner_id),
    UNIQUE(owner_id, request_id, purpose, recipient_id)
);

CREATE INDEX perception_authorizations_lookup
    ON perception_authorizations_v2(owner_id, character_id, data_category, purpose, status);

CREATE TABLE screen_capture_requests (
    capture_id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL UNIQUE,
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
    FOREIGN KEY(turn_id) REFERENCES conversation_turns(id),
    UNIQUE(owner_id, capture_id),
    FOREIGN KEY(capture_permission_id, owner_id)
        REFERENCES perception_authorizations_v2(permission_id, owner_id),
    FOREIGN KEY(provider_permission_id, owner_id)
        REFERENCES perception_authorizations_v2(permission_id, owner_id)
);

CREATE INDEX screen_capture_requests_scope
    ON screen_capture_requests(owner_id, character_id, conversation_id, created_at);

CREATE TABLE screen_capture_artifacts (
    artifact_id TEXT PRIMARY KEY,
    capture_id TEXT NOT NULL REFERENCES screen_capture_requests(capture_id),
    media_type TEXT NOT NULL,
    pixel_width INTEGER NOT NULL CHECK (pixel_width > 0),
    pixel_height INTEGER NOT NULL CHECK (pixel_height > 0),
    byte_count INTEGER NOT NULL CHECK (byte_count > 0),
    content_sha256 TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    cleanup_state TEXT NOT NULL CHECK (cleanup_state IN ('pending', 'completed', 'failed')),
    cleaned_at INTEGER,
    UNIQUE(capture_id)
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
    FOREIGN KEY(owner_id, capture_id) REFERENCES screen_capture_requests(owner_id, capture_id),
    FOREIGN KEY(provider_permission_id, owner_id)
        REFERENCES perception_authorizations_v2(permission_id, owner_id),
    UNIQUE(capture_id, provider_permission_id)
);

-- Migration review must define v7 grant backfill, idempotency, retention,
-- crash cleanup, indexes, foreign_key_check and failure-injection rollback.
