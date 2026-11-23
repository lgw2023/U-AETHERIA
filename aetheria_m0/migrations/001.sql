CREATE TABLE operations (
    id TEXT PRIMARY KEY, input TEXT NOT NULL, fixture_point TEXT, fixture_call TEXT
);
CREATE TABLE queue (
    position INTEGER PRIMARY KEY, operation TEXT NOT NULL UNIQUE REFERENCES operations(id)
);
CREATE TABLE turns (
    operation TEXT PRIMARY KEY REFERENCES operations(id),
    session TEXT NOT NULL, message TEXT, number INTEGER, attempt TEXT,
    state TEXT NOT NULL CHECK (state IN ('dispatching','running','cancelling',
                                         'completed','cancelled','failed','unknown')),
    UNIQUE(session,message), UNIQUE(session,number)
);
CREATE TABLE tool_executions (
    operation TEXT PRIMARY KEY REFERENCES turns(operation), call_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('unknown','succeeded')), evidence_seq INTEGER
);
CREATE TABLE messages (
    operation TEXT PRIMARY KEY REFERENCES turns(operation), text TEXT NOT NULL
);
