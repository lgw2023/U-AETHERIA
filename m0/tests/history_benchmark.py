"""Benchmark the deployed M0.1 schema and context builder with synthetic rows."""
import json
from pathlib import Path
from statistics import median
import tempfile
from time import perf_counter_ns

from aetheria_m0.history import build, encode
from aetheria_m0.store import Store, VERSION

TURNS = 50_000
RUNS = 7


def seed(store):
    inputs = ("synthetic historical user input " * 6).strip()
    reply = ("synthetic historical assistant reply " * 9).strip()
    db = store.db
    with db:
        db.executemany("INSERT INTO operations(id,input) VALUES (?,?)",
                       ((f"op-{i}", inputs) for i in range(TURNS)))
        db.execute("""
            INSERT INTO turns(operation,session,message,number,state)
            SELECT id,'m0-benchmark','user-' || id,rowid,'completed' FROM operations
        """)
        db.execute("INSERT INTO messages SELECT id,? FROM operations", (reply,))
        db.executemany("""
            INSERT INTO conversation_history(operation,entry_key,kind,source,native_session,native_id,
                                             content,state)
            VALUES (?,?,?,?,?,?,?,?)
        """, (entry for i in range(TURNS) for entry in (
            (f"op-{i}", "user", "user", "core", "m0-benchmark", f"user-op-{i}", inputs, None),
            (f"op-{i}", f"assistant:{i}", "assistant", "dsh", "m0-benchmark", f"reply-{i}", reply, None),
            (f"op-{i}", "terminal:completed", "terminal", "dsh", "m0-benchmark", f"user-op-{i}", None,
             "completed"),
        )))


def sample(action):
    timings = []
    for _ in range(RUNS):
        start = perf_counter_ns()
        result = action()
        timings.append((perf_counter_ns() - start) / 1_000_000)
    return result, {"median_ms": round(median(timings), 3), "max_ms": round(max(timings), 3)}


def benchmark():
    with tempfile.TemporaryDirectory(prefix="aeth-history-benchmark-") as folder:
        path = Path(folder) / "core.sqlite"
        store = Store(path)
        try:
            seed(store)
            all_rows, full = sample(lambda: [dict(row) for row in store.db.execute(
                "SELECT * FROM conversation_history ORDER BY seq"
            )])
            def build_and_serialize():
                snapshot, metadata = build(store)
                return len(encode(snapshot)), metadata
            (size, metadata), bounded = sample(build_and_serialize)
            assert len(all_rows) == 3 * TURNS and metadata["omitted_turns"] > 0
            assert metadata["included_turns"] + metadata["omitted_turns"] == TURNS
            hashes = [build(store)[1]["hash"] for _ in range(3)]
            assert len(set(hashes)) == 1
            return {"schema": VERSION, "turns": TURNS, "rows": len(all_rows), "runs": RUNS,
                    "database_bytes": path.stat().st_size, "full_scan": full,
                    "bounded_build_and_serialize": bounded, "context": metadata,
                    "context_bytes": size, "three_hashes_match": True}
        finally:
            store.close()


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2, sort_keys=True))
