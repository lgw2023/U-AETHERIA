"""Core owns this schema and runs every write on its event loop."""
import json
from pathlib import Path
import sqlite3

VERSION = 2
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
        if not 0 <= version <= VERSION:
            self.db.close()
            raise Rejected("unsupported_version")
        try:
            for target in range(version + 1, VERSION + 1):
                self.migrate(target)
        except Exception:
            self.db.close()
            raise

    def migrate(self, target):
        path = Path(__file__).with_name("migrations") / f"{target:03d}.sql"
        with self.db:
            self.db.executescript("BEGIN IMMEDIATE;\n" + path.read_text())
            if self.db.execute("PRAGMA foreign_key_check").fetchone():
                raise sqlite3.IntegrityError("migration foreign key check")
            self.db.execute(f"PRAGMA user_version={target}")

    def close(self):
        self.db.close()

    def record(self, op, key, kind, source, *, session=None, native_id=None, native_seq=None,
               content=None, state=None):
        self.db.execute("""
            INSERT INTO conversation_history(operation,entry_key,kind,source,native_session,native_id,
                                             native_seq,content,state)
            VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(operation,entry_key) DO NOTHING
        """, (op, key, kind, source, session, native_id, native_seq, content, state))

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
            self.record(operation, "user", "user", "core", content=content)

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
                self.db.execute("""
                    UPDATE conversation_history SET native_session=?
                    WHERE operation=? AND entry_key='user'
                """, (session, row["id"]))
                fault = ({"point": row["fixture_point"], "callId": row["fixture_call"]}
                         if row["fixture_point"] else None)
                return row["id"], row["input"], fault
        return None

    def bound(self, op, message):
        with self.db:
            self.db.execute("UPDATE turns SET message=?,state='running' WHERE operation=?", (message, op))
            self.db.execute("""
                UPDATE conversation_history SET native_id=?,
                    native_session=(SELECT session FROM turns WHERE operation=?)
                WHERE operation=? AND entry_key='user'
            """, (message, op, op))

    def turn(self, op, number, native_seq=None):
        with self.db:
            self.db.execute("UPDATE turns SET number=? WHERE operation=?", (number, op))
            if native_seq is not None:
                self.db.execute("""
                    UPDATE conversation_history SET native_seq=?
                    WHERE operation=? AND entry_key='user' AND native_seq IS NULL
                """, (native_seq, op))

    def attempt(self, op, attempt):
        with self.db:
            self.db.execute("UPDATE turns SET attempt=? WHERE operation=?", (attempt, op))

    def tool(self, op, call, *, name="spike_effect", arguments=None, native_seq=None, source="dsh"):
        with self.db:
            inserted = self.db.execute("""
                INSERT INTO tool_executions VALUES (?,?,?,'synthetic_local','unknown',NULL,NULL)
                ON CONFLICT(operation,call_id) DO NOTHING
            """, (op, call, name)).rowcount
            if inserted:
                self.record(op, "tool_call:" + call, "tool_call", source,
                            session=self.native_turn(op)["session"], native_id=call, native_seq=native_seq,
                            content=json.dumps({"name": name, "arguments": arguments}, ensure_ascii=True))
            return bool(inserted)

    def receipt(self, op, call, proof):
        effect = proof.get("state")
        result = "succeeded" if effect == "succeeded" else (
            "failed" if effect == "unknown" and proof.get("outcome") == "failed" else None
        )
        seq = proof.get("eventSeq")
        if not (result in ("succeeded", "failed") and proof.get("source") == "dsh-session-log"
                and type(seq) is int and seq >= 0):
            return
        with self.db:
            updated = self.db.execute("""
                UPDATE tool_executions SET state=?,result_state=?,evidence_seq=?
                WHERE operation=? AND call_id=? AND result_state IS NULL
            """, ("succeeded" if result == "succeeded" else "unknown", result, seq, op, call)).rowcount
            if updated:
                self.record(op, "tool_result:" + call, "tool_result", "dsh_session_log",
                            session=self.native_turn(op)["session"], native_id=call, native_seq=seq,
                            state=result, content=proof.get("result"))

    def record_context(self, session, metadata):
        with self.db:
            self.db.execute("INSERT INTO context_builds VALUES (?,?)",
                            (session, json.dumps(metadata, ensure_ascii=True, sort_keys=True)))

    def tool_requested(self, op, call):
        text = self.db.execute("SELECT input FROM operations WHERE id=?", (op,)).fetchone()[0]
        if text.startswith("tool:"):
            return text.removeprefix("tool:") == call
        if text.startswith("tool-batch:"):
            ids = text.removeprefix("tool-batch:").split(",")
            return 1 <= len(ids) <= 8 and len(set(ids)) == len(ids) and call in ids
        return False

    def native_turn(self, op):
        return self.db.execute("SELECT * FROM turns WHERE operation=?", (op,)).fetchone()

    def cancellation_requested(self, op):
        with self.db:
            self.db.execute("UPDATE turns SET state='cancelling' WHERE operation=? AND state='running'", (op,))

    def settle(self, op, state, messages, *, source="dsh", native_seq=None, cause=None):
        with self.db:
            turn = self.native_turn(op)
            if turn["state"] in ("completed", "cancelled", "failed"):
                return
            if state == "completed":
                for message in messages:
                    self.record(op, "assistant:" + message["messageId"], "assistant", source,
                                session=turn["session"], native_id=message["messageId"],
                                native_seq=message.get("eventSeq"), content=message["text"])
                self.db.execute("INSERT INTO messages VALUES (?,?)", (op, "\n".join(m["text"] for m in messages)))
            self.record(op, "terminal:" + state, "terminal", source, session=turn["session"],
                        native_id=turn["message"], native_seq=native_seq, state=state, content=cause)
            self.db.execute("UPDATE turns SET state=? WHERE operation=?", (state, op))

    def interrupted(self):
        with self.db:
            interrupted = self.db.execute("SELECT * FROM turns WHERE state IN (?,?,?)", IN_FLIGHT).fetchall()
            for turn in interrupted:
                self.record(turn["operation"], "terminal:unknown", "terminal", "core",
                            session=turn["session"], native_id=turn["message"], state="unknown")
            self.db.execute("UPDATE turns SET state='unknown' WHERE state IN (?,?,?)", IN_FLIGHT)

    def tools(self, op):
        return [dict(row) for row in self.db.execute("""
            SELECT t.call_id,t.tool_name,t.effect_class,t.state AS effect_state,t.result_state,t.evidence_seq
            FROM tool_executions t JOIN conversation_history h
              ON h.operation=t.operation AND h.entry_key='tool_call:' || t.call_id
            WHERE t.operation=? ORDER BY h.seq
        """, (op,))]

    def get(self, op):
        row = self.db.execute("""
            SELECT o.id,coalesce(t.state,'queued') AS turn_state,t.session,t.message,t.number AS turn,t.attempt,
                   m.text AS response
            FROM operations o LEFT JOIN turns t ON t.operation=o.id
            LEFT JOIN messages m ON m.operation=o.id WHERE o.id=?
        """, (op,)).fetchone()
        if not row:
            return None
        tools = self.tools(op)
        single = tools[0] if len(tools) == 1 else {}
        effect_state = None if not tools else (
            "succeeded" if all(call["effect_state"] == "succeeded" for call in tools) else "unknown"
        )
        return {**dict(row), "tools": tools, "call_id": single.get("call_id"),
                "effect_state": effect_state, "evidence_seq": single.get("evidence_seq")}

    def reconciliation_targets(self):
        # Materialize identities only; reconciliation awaits the adapter and
        # Core may accept queued input on the same SQLite connection meanwhile.
        return self.db.execute("""
            SELECT t.operation,t.session,t.message,t.number AS turn,t.state
            FROM turns t
            WHERE t.message IS NOT NULL AND (
                t.state='unknown' OR EXISTS (
                    SELECT 1 FROM tool_executions x
                    WHERE x.operation=t.operation AND x.result_state IS NULL
                )
            )
            ORDER BY t.session,t.operation
        """).fetchall()

    def by_message(self, session, message):
        row = self.db.execute("SELECT operation FROM turns WHERE session=? AND message=?", (session, message)).fetchone()
        return self.get(row["operation"]) if row else None
