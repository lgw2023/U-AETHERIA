"""Narrow Mac Core prototype. DSH owns execution; this adapter writes Core state."""
from contextlib import contextmanager
import json
from pathlib import Path
import socket
import sqlite3
import time

from probe_dsh import DSH, check
from wire import Reader, WireError, send

PLUGIN = Path(__file__).resolve().parents[3] / "aetheria_m0/dsh_bridge.mjs"


def now_ms():
    return time.time_ns() // 1_000_000


@contextmanager
def launch(argv, root, endpoint, session):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    patch = root / "bridge.patch.yml"
    patch.write_text(
        "- {id: tool-bash, disabled: true}\n"
        "- {id: tool-plugin-manager, disabled: true}\n"
        "- insert:\n"
        "    - id: aetheria-spike-bridge\n"
        f"      name: {json.dumps(str(PLUGIN))}\n"
    )
    parent, child = socket.socketpair()
    with parent, child, parent.makefile("wb") as output:
        env = {"AETHERIA_SPIKE_FD": str(child.fileno()), "AETHERIA_SPIKE_SESSION": session,
               "AETHERIA_SPIKE_EFFECTS": str(root / "effects.txt")}
        with DSH(argv, root, endpoint, patch=patch, extra_env=env,
                 pass_fds=(child.fileno(),)) as runtime:
            child.close()
            runtime.initialize()
            channel = Channel(parent.fileno(), output)
            ready = channel.reader.until(lambda f: f.get("event") == "ready")
            check(ready["version"] == 1, "bridge version mismatch")
            yield runtime, channel


class Channel:
    def __init__(self, fd, output):
        self.reader = Reader(fd)
        self.output = output
        self.seq = 0

    def rpc(self, method, **fields):
        self.seq += 1
        send(self.output, {"method": method, "id": self.seq, **fields})
        response = self.reader.until(lambda f: f.get("id") == self.seq)
        check("result" in response, f"bridge rejected {method}")
        return response["result"]


class Adapter:
    def __init__(self, db, runtime, channel, session):
        self.db, self.runtime, self.channel, self.session = db, runtime, channel, session
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS operations (
                operation TEXT PRIMARY KEY, session TEXT NOT NULL, input TEXT NOT NULL,
                turn_state TEXT NOT NULL, message TEXT, turn INTEGER, attempt TEXT,
                call TEXT, effect_state TEXT, event_seq INTEGER,
                UNIQUE(session, message), UNIQUE(session, turn)
            );
            CREATE TABLE IF NOT EXISTS messages (
                session TEXT NOT NULL, message TEXT NOT NULL, operation TEXT NOT NULL REFERENCES operations,
                text TEXT NOT NULL, PRIMARY KEY(session, message)
            );
        """)
        self.resume_required = self.db.execute(
            "SELECT 1 FROM operations WHERE session=? AND (message IS NOT NULL OR turn_state IN ('dispatching','unknown')) LIMIT 1",
            (session,),
        ).fetchone() is not None
        self.mark_interrupted()
        self.revision = None

    def mark_interrupted(self):
        self.write("UPDATE operations SET turn_state='unknown' "
                   "WHERE session=? AND turn_state IN ('dispatching','running','cancelling')", (self.session,))
        self.active = None

    def restore_session(self):
        if self.resume_required:
            self.runtime.rpc("session/resume", sessionId=self.session)
            self.runtime.rpc("session/wait", sessionId=self.session)
            self.resume_required = False

    def write(self, sql, args):
        with self.db:
            self.db.execute(sql, args)

    def get(self, operation):
        row = self.db.execute("SELECT * FROM operations WHERE operation=? AND session=?",
                              (operation, self.session)).fetchone()
        return dict(row) if row else None

    def submit(self, operation, text):
        existing = self.db.execute("SELECT * FROM operations WHERE operation=?", (operation,)).fetchone()
        if existing:
            check(existing["input"] == text and existing["session"] == self.session, "operation ID conflict")
            return dict(existing)
        self.write("INSERT INTO operations(operation, session, input, turn_state) VALUES (?,?,?,'queued')",
                   (operation, self.session, text))
        self.dispatch_next()
        return self.get(operation)

    def dispatch_next(self):
        if self.active is not None or self.resume_required:
            return
        row = self.db.execute("SELECT operation, input FROM operations WHERE session=? AND turn_state='queued' "
                              "ORDER BY rowid LIMIT 1", (self.session,)).fetchone()
        if row is None:
            return
        operation = row["operation"]
        self.write("UPDATE operations SET turn_state='dispatching' WHERE operation=?", (operation,))
        try:
            message = self.runtime.rpc("session/prompt", sessionId=self.session,
                                       contentBlocks=[{"type": "text", "text": row["input"]}])["messageId"]
        except (RuntimeError, EOFError, OSError, WireError):
            self.resume_required = True
            self.mark_interrupted()
            raise
        self.write("UPDATE operations SET message=?, turn_state='running' WHERE operation=?", (message, operation))
        self.active, self.revision = operation, None

    @staticmethod
    def target(row):
        return {"sessionId": row["session"], "messageId": row["message"],
                "turn": row["turn"], "attemptId": row["attempt"]}

    def cancel(self, operation):
        row = self.get(operation)
        if not row or operation != self.active or row["turn_state"] != "running" or row["turn"] is None:
            return False
        intended = self.target(row)
        accepted = self.channel.rpc("cancelTurn", **intended)["accepted"]
        if accepted:
            self.write("UPDATE operations SET turn_state='cancelling' WHERE operation=?", (operation,))
        return accepted

    def reconcile(self, operation):
        row = self.get(operation)
        if not row or not row["call"] or row["effect_state"] != "unknown":
            return row
        proof = self.channel.rpc("toolReceipt", **self.target(row), callId=row["call"])
        self.persist_receipt(row, proof)
        return self.get(operation)

    def persist_receipt(self, row, proof):
        if (proof["state"] == "succeeded" and proof.get("source") == "dsh-session-log"
                and type(proof.get("eventSeq")) is int):
            self.write("UPDATE operations SET effect_state='succeeded', event_seq=? WHERE operation=?",
                       (proof["eventSeq"], row["operation"]))

    def step(self):
        try:
            frame = self.channel.reader.until(lambda f: "event" in f, timeout=12)
        except (EOFError, ConnectionError, WireError):
            self.resume_required = True
            self.mark_interrupted()
            raise
        received = now_ms()
        event = frame["event"]
        check(event not in {"mapping_error", "persistence_error"}, "DSH turn or durability boundary failed")
        message = frame["messageId"]
        stored = self.db.execute("SELECT * FROM operations WHERE session=? AND message=?",
                                 (frame["sessionId"], message)).fetchone()
        check(stored is not None and frame["sessionId"] == self.session, "unmapped DSH message")
        row = dict(stored)
        operation = row["operation"]
        if event == "turn":
            check(operation == self.active and row["turn"] is None, "unexpected turn admission")
            self.write("UPDATE operations SET turn=? WHERE operation=?", (frame["turn"], operation))
        else:
            check(row["turn"] == frame["turn"], "mismatched DSH turn")
            if event in {"attempt", "delta", "terminal"}:
                check(operation == self.active, "inactive turn frame")
            if event == "attempt":
                check(self.revision is None or frame["revision"] > self.revision, "stale attempt")
                self.revision = frame["revision"]
                self.write("UPDATE operations SET attempt=? WHERE operation=?", (frame["attemptId"], operation))
            elif event == "delta":
                check(frame["attemptId"] == row["attempt"] and frame["revision"] > self.revision, "stale delta")
                self.revision = frame["revision"]
                if row["turn_state"] == "cancelling":
                    event = "discarded_delta"
            elif event == "terminal":
                self.commit_terminal(operation, frame)
                frame = {**frame, "coreCommitMs": now_ms()}
            elif event == "tool_call":
                check(row["call"] is None, "prototype supports one tool call per operation")
                self.write("UPDATE operations SET call=?, effect_state='unknown' WHERE operation=?",
                           (frame["callId"], operation))
            elif event == "receipt":
                check(row["call"] == frame["callId"], "unmatched receipt")
                self.persist_receipt(row, frame)
        return {**frame, "event": event, "operation": operation, "coreMs": received}

    def commit_terminal(self, operation, frame):
        aborted_by_user = frame["kind"] == "aborted" and frame["cause"] == "user"
        state = "completed" if frame["kind"] == "completed" else "failed"
        if aborted_by_user:
            state = "cancelled"
        with self.db:
            if state == "completed":
                self.db.executemany("INSERT INTO messages VALUES (?,?,?,?)",
                                    [(self.session, msg["messageId"], operation, msg["text"])
                                     for msg in frame["messages"]])
            self.db.execute("UPDATE operations SET turn_state=? WHERE operation=?", (state, operation))
        self.active = None

    def until(self, event, operation):
        while True:
            frame = self.step()
            if frame["event"] == event and frame["operation"] == operation:
                return frame
