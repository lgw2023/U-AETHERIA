"""Core owns this schema and runs every write on its event loop."""
import json
from contextlib import nullcontext
from pathlib import Path
import sqlite3
from uuid import NAMESPACE_URL, uuid5

from .cognitive import CognitiveContextOrchestrator
from .conversation import Conversations
from .emotion import Emotion
from .history_search import prepare_indexes
from .identity import Identity, LEGACY, Rejected, Scope, new_id, now_ms
from .memory import Memory
from .memory_retrieval import KeywordRetrieval, MemoryProjection
from .perception import PermissionService
from .persona import Persona
from .relationship import Relationship
from .social_companion import SocialCompanion
from .social_evidence import SocialEvidence
from .social_projection import LocalSocialProjection

VERSION = 31
QUEUE_LIMIT = 32
IN_FLIGHT = ("dispatching", "running", "cancelling")


def retry_key(operation):
    # Repeated clicks on a particular terminal row identify one new turn.
    return uuid5(NAMESPACE_URL, "aetheria:manual-retry:" + operation).hex


class Store:
    def __init__(self, path, *, emotion_policies=None):
        self.schema_version = VERSION
        self.cognition_clock = now_ms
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
            if VERSION >= 28:
                from .memory_restore import verify
                verify(self.db)
            prepare_indexes(self.db)
            self.identity = Identity(self.db)
            self.perception = PermissionService(self.db, self.identity.owner_id)
            self.conversations = Conversations(self.db, self.identity)
            self.memory = Memory(self.db, self.identity)
            self.retrieval = KeywordRetrieval(self.memory)
            self.memory_projection = MemoryProjection(self.conversations, self.retrieval)
            self.persona = Persona(self.db, self.identity, self.memory_projection)
            evidence = SocialEvidence(self.memory, self.memory_projection)
            self.relationship = Relationship(evidence, self.conversations)
            self.emotion = Emotion(evidence, policies=emotion_policies)
            self.social_companion = SocialCompanion(self)
            self.social_projection = LocalSocialProjection(self.relationship, self.emotion)
            self.cognitive = CognitiveContextOrchestrator(self)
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
               content=None, state=None, occurred_at=None):
        inserted = self.db.execute("""
            INSERT INTO conversation_history(operation,entry_key,kind,source,native_session,native_id,
                                             native_seq,content,state)
            VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(operation,entry_key) DO NOTHING
        """, (op, key, kind, source, session, native_id, native_seq, content, state))
        if inserted.rowcount and kind in {"user", "assistant", "tool_result"}:
            self.conversations.record_experience(op, inserted.lastrowid, kind, occurred_at)

    def retry_input(self, scope, original):
        row = self.db.execute("""
            SELECT o.input FROM operations o JOIN conversation_turns q ON q.operation=o.id
            JOIN turns t ON t.operation=q.operation JOIN conversations c ON c.id=q.conversation_id
            WHERE o.id=? AND (q.owner_id,q.character_id,q.conversation_id)=(?,?,?)
              AND t.state='unknown' AND q.withdrawn_at IS NULL AND q.context_generation=c.context_generation
              AND NOT EXISTS (SELECT 1 FROM messages WHERE operation=o.id)
              AND NOT EXISTS (SELECT 1 FROM tool_executions WHERE operation=o.id)
              AND NOT EXISTS (SELECT 1 FROM conversation_history WHERE operation=o.id AND kind='assistant')
        """, (original, *scope)).fetchone()
        if not row or not self.conversations.active(scope):
            raise Rejected("stale_binding")
        return row[0]

    def submit(self, operation, content, fault=None, *, scope=LEGACY, interrupt=False, live=None, local_reply=None,
               retry_of=None):
        point = fault["point"] if fault else None
        call = fault["callId"] if fault else None
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("""
                SELECT o.input,o.fixture_point,o.fixture_call,t.owner_id,t.character_id,t.conversation_id,
                       coalesce(t.interrupt,0)
                FROM operations o LEFT JOIN conversation_turns t ON t.operation=o.id WHERE o.id=?
            """, (operation,)).fetchone()
            if row:
                if tuple(row) != (content, point, call, *scope, interrupt):
                    raise Rejected("id_conflict")
                return False
            if retry_of is not None and (operation != retry_key(retry_of) or self.retry_input(scope, retry_of) != content):
                raise Rejected("stale_binding")
            if not self.conversations.active(scope):
                raise Rejected("archived")
            if local_reply is None and self.queued() >= QUEUE_LIMIT:
                raise Rejected("queue_full")
            self.db.execute("INSERT INTO operations VALUES (?,?,?,?)", (operation, content, point, call))
            if live is not None and local_reply is None:
                count = self.db.execute("SELECT count(*) FROM live_admissions WHERE grant_id=?",
                                        (live.grant,)).fetchone()[0]
                if count >= live.public["max_calls"]:
                    raise Rejected("live_budget_exhausted")
                self.db.execute("INSERT INTO live_admissions VALUES (?,?,?)",
                                (operation, live.grant, json.dumps(live.snapshot())))
            if scope != LEGACY:
                self.db.execute("""
                    INSERT INTO conversation_turns(id,operation,owner_id,character_id,conversation_id,interrupt)
                    VALUES (?,?,?,?,?,?)
                """, (new_id(), operation, *scope, interrupt))
            self.record(operation, "user", "user", "core", content=content)
            if local_reply is not None:
                # Operation identity is the replay fence. Persist the setting
                # and its reply together, without admitting a provider turn.
                reply = local_reply(scope)
                self.db.execute("INSERT INTO turns(operation,session,state) VALUES (?,?,'dispatching')",
                                (operation, "local-control"))
                # A request for silence has a terminal receipt but no invented assistant message.
                messages = [] if reply is None else [{"messageId": new_id(), "text": reply}]
                self.settle(operation, "completed", messages, source="core", join=True)
            else:
                self.db.execute("INSERT INTO queue(operation) VALUES (?)", (operation,))
            return True

    def queued(self):
        return self.db.execute("SELECT count(*) FROM queue").fetchone()[0]

    def next_input(self):
        row = self.db.execute("""
            SELECT t.owner_id,t.character_id,t.conversation_id,o.id,o.input FROM queue q
            JOIN operations o ON o.id=q.operation
            LEFT JOIN conversation_turns t ON t.operation=q.operation ORDER BY q.position LIMIT 1
        """).fetchone()
        return (Scope(*row[:3]), row["id"], row["input"]) if row else None

    def withdraw_queued(self, owner, character, conversation=None, *, cause="archived"):
        # Lifecycle callers wrap this in the same transaction as the archive.
        rows = self.db.execute("""
            SELECT q.operation FROM queue q JOIN conversation_turns t ON t.operation=q.operation
            WHERE t.owner_id=? AND t.character_id=? AND (? IS NULL OR t.conversation_id=?)
            ORDER BY q.position
        """, (owner, character, conversation, conversation)).fetchall()
        for (op,) in rows:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=? WHERE operation=?", (now_ms(), op))
            self.db.execute("DELETE FROM queue WHERE operation=?", (op,))
            self.record(op, "terminal:cancelled", "terminal", "core", state="cancelled", content=cause)

        if cause == "context_reset":
            self.retire_unmapped_unknowns(conversation)

    def retire_unmapped_unknowns(self, conversation=None):
        # A crash before DSH returned a message ID leaves no recipient to query.
        # The caller owns the transaction that advanced the boundary or recovered the Core.
        rows = self.db.execute("""
            SELECT t.operation,t.session FROM turns t JOIN conversation_turns q USING(operation)
            JOIN conversations d ON d.id=q.conversation_id
            WHERE t.state='unknown' AND t.message IS NULL AND q.context_generation<>d.context_generation
                AND (? IS NULL OR d.id=?)
        """, (conversation, conversation)).fetchall()
        for op, session in rows:
            self.record(op, "terminal:cancelled", "terminal", "core", session=session,
                        state="cancelled", content="context_reset")
            self.db.execute("UPDATE turns SET state='cancelled' WHERE operation=?", (op,))

    def retire_queue(self, grant, cause, join=False):
        """A missing admission belongs to a synthetic Host (including pre-A7 queues)."""
        with (nullcontext() if join else self.db):
            rows = self.db.execute("""
                SELECT q.operation FROM queue q LEFT JOIN live_admissions a USING(operation)
                WHERE a.grant_id IS NOT ?
            """, (grant,)).fetchall()
            for (op,) in rows:
                self.db.execute("DELETE FROM queue WHERE operation=?", (op,))
                self.db.execute("UPDATE conversation_turns SET withdrawn_at=? WHERE operation=?", (now_ms(), op))
                self.record(op, "terminal:cancelled", "terminal", "core", state="cancelled", content=cause)
                # Legacy input lacks a conversation_turns row to carry withdrawal.
                if not self.db.execute("SELECT 1 FROM conversation_turns WHERE operation=?", (op,)).fetchone():
                    self.db.execute("INSERT INTO turns(operation,session,state) VALUES (?,?,'cancelled')",
                                    (op, "retired"))

    def live_route(self, op):
        row = self.db.execute("SELECT route FROM live_admissions WHERE operation=?", (op,)).fetchone()
        return json.loads(row[0]) if row else None

    def claim(self, session, expected=None):
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("""
                SELECT o.id,o.input,o.fixture_point,o.fixture_call FROM queue q
                JOIN operations o ON o.id=q.operation ORDER BY q.position LIMIT 1
            """).fetchone()
            if row and (expected is None or expected == row["id"]):
                self.db.execute("UPDATE conversation_turns SET context_session=? WHERE operation=?", (session, row["id"]))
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

    def turn(self, op, number, native_seq=None, *, attempt=None):
        with self.db:
            self.db.execute("UPDATE turns SET number=?,attempt=COALESCE(?,attempt) WHERE operation=?",
                            (number, attempt, op))
            if native_seq is not None:
                self.db.execute("""
                    UPDATE conversation_history SET native_seq=?
                    WHERE operation=? AND entry_key='user' AND native_seq IS NULL
                """, (native_seq, op))

    def attempt(self, op, attempt):
        with self.db:
            self.db.execute("UPDATE turns SET attempt=? WHERE operation=?", (attempt, op))

    def tool(self, op, call, *, name="spike_effect", arguments=None, native_seq=None, source="dsh", join=False):
        with (nullcontext() if join else self.db):
            inserted = self.db.execute("""
                INSERT INTO tool_executions VALUES (?,?,?,'synthetic_local','unknown',NULL,NULL)
                ON CONFLICT(operation,call_id) DO NOTHING
            """, (op, call, name)).rowcount
            if inserted:
                self.record(op, "tool_call:" + call, "tool_call", source,
                            session=self.native_turn(op)["session"], native_id=call, native_seq=native_seq,
                            content=json.dumps({"name": name, "arguments": arguments}, ensure_ascii=True))
            return bool(inserted)

    def receipt(self, op, call, proof, *, text_worker=False, join=False):
        effect = proof.get("state")
        result = "succeeded" if effect == "succeeded" else (
            "failed" if effect == "unknown" and proof.get("outcome") == "failed" else None
        )
        seq = proof.get("eventSeq")
        expected = "text-worker-journal" if text_worker else "dsh-session-log"
        if text_worker and (result != "failed" or proof.get("result") != "UNKNOWN_TOOL"):
            return
        if not (result in ("succeeded", "failed") and proof.get("source") == expected
                and type(seq) is int and seq >= 0):
            return
        with (nullcontext() if join else self.db):
            updated = self.db.execute("""
                UPDATE tool_executions SET state=?,result_state=?,evidence_seq=?
                WHERE operation=? AND call_id=? AND result_state IS NULL
            """, ("succeeded" if result == "succeeded" else "unknown", result, seq, op, call)).rowcount
            if updated:
                self.record(op, "tool_result:" + call, "tool_result", "core" if text_worker else "dsh_session_log",
                            session=self.native_turn(op)["session"], native_id=call, native_seq=seq,
                            state=result, content=proof.get("result"), occurred_at=proof.get("occurredAt"))

    def record_context(self, session, metadata, scope=LEGACY):
        with self.db:
            self.db.execute("INSERT INTO context_builds VALUES (?,?)",
                            (session, json.dumps(metadata, ensure_ascii=True, sort_keys=True)))
            if scope != LEGACY:
                self.db.execute("INSERT INTO conversation_contexts VALUES (?,?,?,?)", (session, *scope))

    def context_for_turn(self, operation):
        row = self.db.execute("""
            SELECT c.owner_id,c.character_id,c.conversation_id,b.metadata FROM conversation_turns t
            JOIN conversation_contexts c ON c.session=t.context_session
            JOIN context_builds b ON b.session=c.session WHERE t.operation=?
        """, (operation,)).fetchone()
        return (Scope(*row[:3]), json.loads(row["metadata"])) if row else None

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

    def context_reset(self, op):
        if self.schema_version < 14:
            return False
        return self.db.execute("""
            SELECT 1 FROM conversation_turns q JOIN conversations d ON d.id=q.conversation_id
            WHERE q.operation=? AND q.context_generation<>d.context_generation
        """, (op,)).fetchone() is not None

    def settle(self, op, state, messages, *, source="dsh", native_seq=None, cause=None, join=False):
        with (nullcontext() if join else self.db):
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            turn = self.native_turn(op)
            if turn["state"] in ("completed", "cancelled", "failed"):
                return
            if self.context_reset(op):
                state, source, cause = "cancelled", "core", "context_reset"
            if state == "completed":
                for message in messages:
                    self.record(op, "assistant:" + message["messageId"], "assistant", source,
                                session=turn["session"], native_id=message["messageId"],
                                native_seq=message.get("eventSeq"), content=message["text"],
                                occurred_at=message.get("occurredAt"))
                self.db.execute("INSERT INTO messages VALUES (?,?)", (op, "\n".join(m["text"] for m in messages)))
            self.record(op, "terminal:" + state, "terminal", source, session=turn["session"],
                        native_id=turn["message"], native_seq=native_seq, state=state, content=cause)
            self.db.execute("UPDATE turns SET state=? WHERE operation=?", (state, op))
            if state == "completed" and self.schema_version >= 21 and turn["session"] != "local-control":
                from .cognition import discover
                discover(self, op, self.cognition_clock)

    def interrupted(self):
        with self.db:
            if not self.db.in_transaction:
                self.db.execute("BEGIN IMMEDIATE")
            interrupted = self.db.execute("SELECT * FROM turns WHERE state IN (?,?,?)", IN_FLIGHT).fetchall()
            for turn in interrupted:
                self.record(turn["operation"], "terminal:unknown", "terminal", "core",
                            session=turn["session"], native_id=turn["message"], state="unknown")
            self.db.execute("UPDATE turns SET state='unknown' WHERE state IN (?,?,?)", IN_FLIGHT)

            if self.schema_version >= 14:
                self.retire_unmapped_unknowns()

    def tools(self, op):
        return [dict(row) for row in self.db.execute("""
            SELECT t.call_id,t.tool_name,t.effect_class,t.state AS effect_state,t.result_state,t.evidence_seq
            FROM tool_executions t JOIN conversation_history h
              ON h.operation=t.operation AND h.entry_key='tool_call:' || t.call_id
            WHERE t.operation=? ORDER BY h.seq
        """, (op,))]

    def get(self, op):
        row = self.db.execute("""
            SELECT o.id,t.state,t.session,t.message,t.number AS turn,t.attempt,m.text AS response,
                   q.id AS turn_id,q.owner_id,q.character_id,q.conversation_id,q.withdrawn_at
            FROM operations o LEFT JOIN turns t ON t.operation=o.id
            LEFT JOIN messages m ON m.operation=o.id LEFT JOIN conversation_turns q ON q.operation=o.id
            WHERE o.id=?
        """, (op,)).fetchone()
        if not row:
            return None
        tools = self.tools(op)
        single = tools[0] if len(tools) == 1 else {}
        effect_state = None if not tools else (
            "succeeded" if all(call["effect_state"] == "succeeded" for call in tools) else "unknown"
        )
        view = dict(row)
        if route := self.live_route(op):
            view["route"] = route
        view["turn_state"] = view.pop("state") or ("cancelled" if view["withdrawn_at"] else "queued")
        del view["withdrawn_at"]
        if view["turn_id"] is None:
            view["ownership"] = "legacy/unassigned"
            for key in ("turn_id", *Scope._fields):
                del view[key]
        return {**view, "tools": tools, "call_id": single.get("call_id"),
                "effect_state": effect_state, "evidence_seq": single.get("evidence_seq")}

    def reconciliation_targets(self, session=None):
        # Materialize identities only; reconciliation awaits the adapter and
        # Core may accept queued input on the same SQLite connection meanwhile.
        session_predicate = "t.session=? AND" if session is not None else ""
        return self.db.execute(f"""
            SELECT t.operation,t.session,t.message,t.number AS turn,t.attempt,t.state
            FROM turns t
            WHERE {session_predicate} t.message IS NOT NULL AND (
                t.state='unknown' OR EXISTS (
                    SELECT 1 FROM tool_executions x
                    WHERE x.operation=t.operation AND x.result_state IS NULL
                )
            )
            ORDER BY t.session,t.operation
        """, (session,) if session is not None else ()).fetchall()

    def by_message(self, session, message):
        row = self.db.execute("SELECT operation FROM turns WHERE session=? AND message=?", (session, message)).fetchone()
        return self.get(row["operation"]) if row else None
