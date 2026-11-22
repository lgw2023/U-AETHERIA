"""Deterministic DSH substitute. Only effect: insert a row in its own receipt DB."""
import argparse
import json
import os
from pathlib import Path
import select
import sqlite3
import sys
import time

from wire import Reader, send


def emit(event, **fields):
    send(sys.stdout.buffer, {"event": event, **fields})


def run(profile):
    home = Path(os.environ["DSH_HOME"])
    manifest = json.loads((home / "profiles" / f"{profile}.json").read_text())
    with sqlite3.connect(home / "receipts.sqlite") as db:
        db.execute("""CREATE TABLE IF NOT EXISTS effects (
            operation_id TEXT PRIMARY KEY, tool_call_id TEXT NOT NULL UNIQUE
        )""")
        reader = Reader(sys.stdin.fileno())
        emit("ready", pid=os.getpid(), profile=profile, plugins=manifest,
             model_configured="SPIKE_MODEL_KEY" in os.environ)
        turn = None
        next_tick = None
        while True:
            timeout = None if next_tick is None else max(0, next_tick - time.monotonic())
            ready, _, _ = select.select([reader.fd], [], [], timeout)
            if not ready:
                turn["sequence"] += 1
                emit("delta", operation_id=turn["operation_id"], sequence=turn["sequence"], text="synthetic")
                if turn["sequence"] == 3 and turn["scenario"] == "chat":
                    emit("done", operation_id=turn["operation_id"], status="succeeded")
                    turn, next_tick = None, None
                else:
                    next_tick = time.monotonic() + 0.08
                continue
            try:
                frames = reader.receive_ready()
            except EOFError:
                return
            for frame in frames:
                method = frame["method"]
                if method == "shutdown":
                    emit("stopped")
                    return
                if method == "probe":
                    emit("status", id=frame["id"], profile=profile, plugins=manifest,
                         isolated=(Path.cwd() == home.parent / "workspace"
                                   and Path.home() == home.parent / "user"
                                   and os.environ.get("SPIKE_MODEL_KEY") == f"synthetic-{profile}"
                                   and "WORK_SECRET" not in os.environ))
                    continue
                if method == "query":
                    row = db.execute("SELECT 1 FROM effects WHERE operation_id=? AND tool_call_id=?",
                                     (frame["operation_id"], frame["tool_call_id"])).fetchone()
                    emit("receipt", operation_id=frame["operation_id"], tool_call_id=frame["tool_call_id"],
                         status="succeeded" if row else "unknown")
                    continue
                if method == "start":
                    turn = {**frame, "sequence": 0}
                    op = turn["operation_id"]
                    scenario = turn["scenario"]
                    if "SPIKE_MODEL_KEY" not in os.environ or scenario == "timeout":
                        status = "model_unconfigured" if "SPIKE_MODEL_KEY" not in os.environ else "provider_timeout"
                        emit("done", operation_id=op, tool_call_id=turn.get("tool_call_id"), status=status)
                        turn = None
                    elif scenario in {"chat", "interrupt"}:
                        next_tick = time.monotonic() + 0.01
                    elif scenario == "crash":
                        os._exit(73)
                    else:
                        emit("approval", operation_id=op, tool_call_id=turn["tool_call_id"])
                    continue
                if turn is None or frame["operation_id"] != turn["operation_id"]:
                    continue
                op, tool = turn["operation_id"], turn.get("tool_call_id")
                if method == "cancel":
                    emit("done", operation_id=op, tool_call_id=tool, status="cancelled")
                elif method == "approve" and not frame["allow"]:
                    emit("done", operation_id=op, tool_call_id=tool, status="denied")
                elif method == "approve":
                    if turn["scenario"] == "tool_cancel":
                        emit("executing", operation_id=op, tool_call_id=tool)
                        continue
                    if turn["scenario"] == "missing_receipt":
                        os._exit(74)
                    with db:
                        db.execute("INSERT INTO effects VALUES (?, ?)", (op, tool))
                    if turn["scenario"] == "lost_receipt":
                        os._exit(75)
                    emit("done", operation_id=op, tool_call_id=tool, status="succeeded")
                turn, next_tick = None, None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    run(parser.parse_args().profile)
