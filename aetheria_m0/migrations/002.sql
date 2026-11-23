CREATE TABLE tool_ledger (
    operation TEXT NOT NULL REFERENCES turns(operation),
    call_id TEXT NOT NULL,
    tool_name TEXT,
    effect_class TEXT NOT NULL CHECK (effect_class IN ('legacy_unclassified','synthetic_local')),
    state TEXT NOT NULL CHECK (state IN ('unknown','succeeded')),
    result_state TEXT CHECK (result_state IN ('failed','succeeded')),
    evidence_seq INTEGER,
    PRIMARY KEY(operation, call_id)
);
INSERT INTO tool_ledger
    SELECT operation,call_id,NULL,'legacy_unclassified',state,
           CASE WHEN state='succeeded' THEN 'succeeded' END,evidence_seq FROM tool_executions;
DROP TABLE tool_executions;
ALTER TABLE tool_ledger RENAME TO tool_executions;

CREATE TABLE conversation_history (
    seq INTEGER PRIMARY KEY,
    operation TEXT NOT NULL REFERENCES operations(id),
    entry_key TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('user','assistant','tool_call','tool_result','terminal')),
    source TEXT NOT NULL CHECK (source IN ('core','dsh','dsh_session_log','m0_backfill')),
    native_session TEXT,
    native_id TEXT,
    native_seq INTEGER,
    content TEXT,
    state TEXT,
    UNIQUE(operation, entry_key)
);
CREATE INDEX conversation_history_users ON conversation_history(seq DESC) WHERE kind='user';

-- M0 did not retain event chronology across operations, or individual assistant
-- IDs. Backfill a deterministic operation/entry order and preserve known evidence.
INSERT INTO conversation_history(operation,entry_key,kind,source,native_session,native_id,native_seq,content,state)
SELECT id,entry_key,kind,source,native_session,native_id,native_seq,content,state FROM (
    SELECT o.rowid AS submission, 0 AS position, o.id, 'user' AS entry_key, 'user' AS kind,
           'm0_backfill' AS source, t.session AS native_session, t.message AS native_id,
           NULL AS native_seq, o.input AS content, NULL AS state
      FROM operations o LEFT JOIN turns t ON t.operation=o.id
    UNION ALL
    SELECT o.rowid, 1, o.id, 'tool_call:' || x.call_id, 'tool_call', 'm0_backfill',
           t.session, x.call_id, NULL, NULL, NULL
      FROM tool_executions x JOIN turns t ON t.operation=x.operation JOIN operations o ON o.id=x.operation
    UNION ALL
    SELECT o.rowid, 2, o.id, 'tool_result:' || x.call_id, 'tool_result', 'dsh_session_log',
           t.session, x.call_id, x.evidence_seq, NULL, x.state
      FROM tool_executions x JOIN turns t ON t.operation=x.operation JOIN operations o ON o.id=x.operation
     WHERE x.state='succeeded'
    UNION ALL
    SELECT o.rowid, 3, o.id, 'assistant:legacy', 'assistant', 'm0_backfill',
           t.session, NULL, NULL, m.text, NULL
      FROM messages m JOIN turns t ON t.operation=m.operation JOIN operations o ON o.id=m.operation
    UNION ALL
    SELECT o.rowid, 4, o.id, 'terminal:' || t.state, 'terminal', 'm0_backfill',
           t.session, t.message, NULL, NULL, t.state
      FROM turns t JOIN operations o ON o.id=t.operation
     WHERE t.state IN ('completed','cancelled','failed','unknown')
) ORDER BY submission,position;

CREATE TABLE context_builds (
    session TEXT PRIMARY KEY, metadata TEXT NOT NULL
);
