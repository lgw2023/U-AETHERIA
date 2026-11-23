-- M2.2 preview. Observations and provider samples have no persistent table.
CREATE TABLE perception_installations (
    owner_id TEXT PRIMARY KEY REFERENCES owners(id),
    installation_id TEXT NOT NULL UNIQUE
);
INSERT INTO perception_installations(owner_id, installation_id)
    SELECT id, lower(hex(randomblob(16))) FROM owners WHERE local_slot=1;

CREATE TABLE perception_grants (
    permission_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),
    data_category TEXT NOT NULL CHECK(data_category IN ('frontmost_app','idle_state','window_metadata','window_title')),
    status TEXT NOT NULL CHECK(status IN ('granted','paused','revoked')),
    version INTEGER NOT NULL CHECK(version > 0),
    purpose TEXT NOT NULL CHECK(purpose='local_capture'),
    recipient TEXT NOT NULL CHECK(recipient='local_core'),
    capture_scope TEXT NOT NULL CHECK(capture_scope='active_login_session'),
    changed_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    UNIQUE(owner_id,data_category)
);
CREATE TABLE perception_rules (
    owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),
    bundle_id TEXT NOT NULL,
    window_identifier TEXT NOT NULL DEFAULT '',
    rule TEXT NOT NULL CHECK(rule IN ('exclude','window_allow')),
    CHECK((rule='exclude')=(window_identifier='')),
    PRIMARY KEY(owner_id,bundle_id,window_identifier)
);

-- A receipt binds a single UI action to a grant transition. Contains no observations.
CREATE TABLE perception_requests (
    owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),
    request_id TEXT NOT NULL,
    category TEXT NOT NULL, action TEXT NOT NULL, expected_version INTEGER NOT NULL,
    duration_ms INTEGER, result_status TEXT NOT NULL, result_version INTEGER NOT NULL,
    PRIMARY KEY(owner_id,request_id)
);
