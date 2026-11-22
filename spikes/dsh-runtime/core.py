"""Mac Core stand-in. The Core alone updates operation state."""
import fcntl
import hmac
import json
import os
from pathlib import Path
import re
import select
import sqlite3
import sys
from subprocess import TimeoutExpired
import uuid

from isolation import launch_fixture
from wire import Reader, WireError, send

VERSION = 1
ACTIVE = ("streaming", "awaiting_approval", "executing", "cancelling")
SCENARIOS = {"chat", "interrupt", "tool", "tool_cancel", "timeout", "crash",
             "lost_receipt", "missing_receipt"}
TOOL_SCENARIOS = {"tool", "tool_cancel", "lost_receipt", "missing_receipt"}
IDENTITY = re.compile(r"[a-zA-Z0-9_-]{1,64}")
CAPABILITIES = {"host": {"start", "approve", "cancel", "status", "restart", "shutdown"},
                "projection": {"status"}}


class Core:
    def __init__(self, root, db, credential, model):
        self.db = db
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS operations (
            operation_id TEXT PRIMARY KEY, scenario TEXT NOT NULL,
            tool_call_id TEXT UNIQUE, status TEXT NOT NULL
        )""")
        self.run_sql("UPDATE operations SET status='unknown' WHERE status IN (?,?,?,?)", ACTIVE)
        self.root = root
        self.token = credential['token']
        self.capabilities = CAPABILITIES[credential['scope']]
        self.model = model
        self.generation = uuid.uuid4().hex
        self.sequence = 0
        self.authenticated = False
        self.host = Reader(sys.stdin.fileno())
        self.runtime = None
        self.active = None
        self.runtime_reader = None
        self.delta_sequence = 0

    def run_sql(self, query, args=()):
        with self.db:
            self.db.execute(query, args)

    def emit(self, event, **fields):
        send(sys.stdout.buffer, {"event": event, "generation": self.generation, **fields})

    def launch(self):
        runtime = launch_fixture(self.root / "companion", "companion", self.model)
        self.runtime = runtime
        self.runtime_reader = Reader(runtime.stdout.fileno())
        ready = self.runtime_reader.until(lambda f: f["event"] == "ready", timeout=5)
        self.emit("runtime_ready", pid=ready["pid"], profile=ready["profile"],
                  plugins=ready["plugins"], model_configured=ready["model_configured"])

    def close_runtime(self):
        runtime = self.runtime
        self.runtime = self.runtime_reader = None
        if runtime is None:
            return
        with runtime:
            # Closing the owned pipe also provides cleanup when Core is killed.
            if runtime.poll() is None:
                try:
                    send(runtime.stdin, {"method": "shutdown"})
                except BrokenPipeError:
                    pass
                runtime.stdin.close()
                try:
                    runtime.wait(timeout=0.5)
                except TimeoutExpired:
                    runtime.kill()

    def lose_runtime(self):
        if self.active:
            self.transition(self.active, "unknown")
        self.close_runtime()
        self.emit("runtime_unavailable")

    def operation(self, op):
        return self.db.execute("SELECT * FROM operations WHERE operation_id=?", (op,)).fetchone()

    def transition(self, op, status):
        self.run_sql("UPDATE operations SET status=? WHERE operation_id=?", (status, op))
        if op == self.active and status not in ACTIVE:
            self.active = None
        self.emit("operation", **dict(self.operation(op)))

    def dispatch(self, frame):
        seq = frame.get("seq")
        method = frame.get("method")
        def reply(**fields):
            self.emit("response", seq=seq, **fields)

        if not self.authenticated:
            token = frame.get("token")
            if (method == "hello" and frame.get("version") == VERSION
                    and frame.get("generation") == self.generation and isinstance(token, str)
                    and token.isascii() and hmac.compare_digest(self.token, token)):
                self.authenticated = True
                reply(ok=True)
                self.launch()
            else:
                reply(error="unauthenticated")
            return True
        if (type(seq) is not int or seq <= self.sequence or frame.get("generation") != self.generation):
            reply(error="stale_or_replayed")
            return True
        self.sequence = seq
        if not isinstance(method, str) or method not in self.capabilities:
            reply(error="forbidden")
            return True
        if method == "shutdown":
            reply(ok=True)
            return False
        if method == "restart":
            if self.runtime is not None:
                reply(error="runtime_present")
            else:
                self.launch()
                reply(ok=True)
            return True

        op = frame.get("operation_id")
        if not isinstance(op, str) or not IDENTITY.fullmatch(op):
            reply(error="invalid_operation")
            return True
        stored = self.operation(op)
        if method == "status":
            if stored and stored["status"] == "unknown" and stored["tool_call_id"] and self.runtime:
                self.to_runtime("query", op, stored["tool_call_id"])
            reply(operation=dict(stored) if stored else None)
        elif method == "start":
            scenario = frame.get("scenario")
            if not isinstance(scenario, str) or scenario not in SCENARIOS:
                reply(error="invalid_scenario")
            elif stored:
                if scenario != stored["scenario"]:
                    reply(error="id_conflict")
                else:
                    reply(operation=dict(stored))
            elif not self.runtime or self.active:
                reply(error="unavailable_or_busy")
            else:
                tool = uuid.uuid4().hex if scenario in TOOL_SCENARIOS else None
                self.run_sql("INSERT INTO operations VALUES (?, ?, ?, 'streaming')", (op, scenario, tool))
                self.active, self.delta_sequence = op, 0
                reply(operation=dict(self.operation(op)))
                self.to_runtime("start", op, tool, scenario=scenario)
        elif not stored or op != self.active:
            reply(error="operation_inactive")
        elif method == "approve":
            if (stored["status"] != "awaiting_approval" or frame.get("tool_call_id") != stored["tool_call_id"]
                    or type(frame.get("allow")) is not bool):
                reply(error="invalid_approval")
            else:
                self.transition(op, "executing")
                self.to_runtime("approve", op, stored["tool_call_id"], allow=frame["allow"])
                reply(ok=True)
        elif stored["status"] == "cancelling":
            reply(ok=True)
        else:
            self.transition(op, "cancelling")
            self.to_runtime("cancel", op, stored["tool_call_id"])
            reply(ok=True)
        return True

    def to_runtime(self, method, op, tool, **fields):
        try:
            send(self.runtime.stdin, {"method": method, "operation_id": op, "tool_call_id": tool, **fields})
        except BrokenPipeError:
            self.lose_runtime()

    def runtime_event(self, frame):
        event, op = frame["event"], frame.get("operation_id")
        if not op or (stored := self.operation(op)) is None:
            return
        if frame.get("tool_call_id") != stored["tool_call_id"]:
            return
        current = stored["status"]
        if event == "receipt" and current == "unknown":
            if frame["status"] == "succeeded":
                self.transition(op, "succeeded")
            self.emit("reconciled", operation_id=op, tool_call_id=stored["tool_call_id"],
                      status=self.operation(op)["status"])
        elif op == self.active:
            if event == "delta" and current == "streaming" and frame["sequence"] == self.delta_sequence + 1:
                self.delta_sequence = frame["sequence"]
                self.emit("delta", operation_id=op, sequence=self.delta_sequence, text=frame["text"])
            elif event == "approval" and current == "streaming":
                self.transition(op, "awaiting_approval")
            elif event == "executing" and current == "executing":
                self.emit("tool_running", operation_id=op, tool_call_id=stored["tool_call_id"])
            elif event == "done" and frame["status"] in {
                "succeeded", "cancelled", "denied", "model_unconfigured", "provider_timeout",
            }:
                self.transition(op, frame["status"])

    def run(self):
        self.emit("core_ready", version=VERSION, pid=os.getpid())
        while True:
            reader = self.runtime_reader
            sources = [self.host.fd]
            if reader:
                sources.append(reader.fd)
            ready, _, _ = select.select(sources, [], [])
            # Process Host cancel before forwarding any newly ready delta.
            if self.host.fd in ready:
                for frame in self.host.receive_ready():
                    was_authenticated = self.authenticated
                    if not self.dispatch(frame):
                        return
                    if not was_authenticated and not self.authenticated:
                        return
            if reader and reader is self.runtime_reader and reader.fd in ready:
                try:
                    for frame in reader.receive_ready():
                        self.runtime_event(frame)
                except (EOFError, WireError):
                    self.lose_runtime()


def main():
    root = Path(sys.argv[1])
    with os.fdopen(int(sys.argv[2]), encoding="ascii") as inherited:
        credential = json.load(inherited)
    with (root / "writer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 2
        with sqlite3.connect(root / "operations.sqlite") as db:
            core = Core(root, db, credential, model=sys.argv[3] == "configured")
            try:
                core.run()
            except (EOFError, BrokenPipeError, WireError):
                pass
            finally:
                core.close_runtime()
    return 0


if __name__ == "__main__":
    sys.exit(main())
