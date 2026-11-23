"""Core owns this schema and runs every write on its event loop."""
import sqlite3
import uuid

VERSION = 1
QUEUE_LIMIT = 32
IN_FLIGHT = ("dispatching", "running", "cancelling")


class Rejected(Exception):
    pass


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        version = self.db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            self.db.executescript("""
                BEGIN IMMEDIATE;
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
                PRAGMA user_version=1;
                COMMIT;
            """)
        elif version != VERSION:
            self.db.close()
            raise Rejected("unsupported_version")

    def close(self):
        self.db.close()

    def submit(self, operation, content, fault=None):
        point = fault["point"] if fault else None
        call = fault["callId"] if fault else None
        with self.db:
            row = self.db.execute("SELECT input,fixture_point,fixture_call FROM operations WHERE id=?",
                                  (operation,)).fetchone()
            if row:
                if tuple(row) != (content, point, call):
                    raise Rejected("id_conflict")
                return
            if self.queued() >= QUEUE_LIMIT:
                raise Rejected("queue_full")
            self.db.execute("INSERT INTO operations VALUES (?,?,?,?)", (operation, content, point, call))
            self.db.execute("INSERT INTO queue(operation) VALUES (?)", (operation,))

    def queued(self):
        return self.db.execute("SELECT count(*) FROM queue").fetchone()[0]

    def claim(self, session):
        with self.db:
            row = self.db.execute("""
                SELECT o.id,o.input,o.fixture_point,o.fixture_call FROM queue q
                JOIN operations o ON o.id=q.operation ORDER BY q.position LIMIT 1
            """).fetchone()
            if row:
                self.db.execute("INSERT INTO turns(operation,session,state) VALUES (?,?,'dispatching')",
                                (row["id"], session))
                self.db.execute("DELETE FROM queue WHERE operation=?", (row["id"],))
                fault = ({"point": row["fixture_point"], "callId": row["fixture_call"]}
                         if row["fixture_point"] else None)
                return row["id"], row["input"], fault
        return None

    def bound(self, op, message):
        with self.db:
            self.db.execute("UPDATE turns SET message=?,state='running' WHERE operation=?", (message, op))

    def turn(self, op, number):
        with self.db:
            self.db.execute("UPDATE turns SET number=? WHERE operation=?", (number, op))

    def attempt(self, op, attempt):
        with self.db:
            self.db.execute("UPDATE turns SET attempt=? WHERE operation=?", (attempt, op))

    def tool(self, op, call):
        with self.db:
            self.db.execute("INSERT INTO tool_executions VALUES (?,?,'unknown',NULL)", (op, call))

    def receipt(self, op, call, proof):
        if (proof.get("state") == "succeeded" and proof.get("source") == "dsh-session-log"
                and type(proof.get("eventSeq")) is int and proof["eventSeq"] >= 0):
            with self.db:
                self.db.execute("UPDATE tool_executions SET state='succeeded',evidence_seq=? "
                                "WHERE operation=? AND call_id=?", (proof["eventSeq"], op, call))

    def cancellation_requested(self, op):
        with self.db:
            self.db.execute("UPDATE turns SET state='cancelling' WHERE operation=? AND state='running'", (op,))

    def settle(self, op, state, text):
        with self.db:
            if state == "completed":
                self.db.execute("INSERT INTO messages VALUES (?,?)", (op, text))
            self.db.execute("UPDATE turns SET state=? WHERE operation=?", (state, op))

    def interrupted(self):
        with self.db:
            self.db.execute("UPDATE turns SET state='unknown' WHERE state IN (?,?,?)", IN_FLIGHT)

    def get(self, op):
        row = self.db.execute("""
            SELECT o.id,coalesce(t.state,'queued') AS turn_state,t.session,t.message,t.number AS turn,t.attempt,
                   x.call_id,x.state AS effect_state,x.evidence_seq,m.text AS response
            FROM operations o LEFT JOIN turns t ON t.operation=o.id
            LEFT JOIN tool_executions x ON x.operation=o.id LEFT JOIN messages m ON m.operation=o.id
            WHERE o.id=?
        """, (op,)).fetchone()
        return dict(row) if row else None

    def receipts_to_check(self):
        return self.db.execute("""
            SELECT x.operation AS id,t.session,t.message,t.number AS turn,x.call_id FROM tool_executions x
            JOIN turns t ON t.operation=x.operation WHERE x.state='unknown'
        """).fetchall()

    def by_message(self, session, message):
        row = self.db.execute("SELECT operation FROM turns WHERE session=? AND message=?", (session, message)).fetchone()
        return self.get(row["operation"]) if row else None

    def turns_to_check(self):
        return [self.get(row["id"]) for row in self.db.execute("""
            SELECT operation AS id FROM turns WHERE state='unknown' AND message IS NOT NULL
        """)]
