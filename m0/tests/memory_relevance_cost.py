"""Measure retrieval at fixed eligible cardinalities on constrained legacy-topic fixtures."""
import argparse
from contextlib import closing
import json
import math
import os
from pathlib import Path
import resource
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import tracemalloc
from unittest.mock import patch

from aetheria_m0.cognitive import LiveMemoryContextRequest
from aetheria_m0.core import Core
from aetheria_m0.identity import Scope
from aetheria_m0.store import Store
from m0.tests.memory_relevance_benchmark import sha
from m0.tests.memory_relevance_fixture import FIXTURE_KEY, config

SIZES = (6, 96, 512)
QUERIES = ("你还记得我喜欢喝什么吗？", "按我的阅读喜好推荐一本书。", "今天的天气怎样？")


def populate(folder, output):
    index = json.loads((folder/"index.json").read_text())
    output.mkdir()
    for count in SIZES:
        path = output/f"{count}.sqlite"
        shutil.copyfile(folder/"six.sqlite", path)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            mid = index["items"]["tea"]
            templates = {
                "memory_items": dict(db.execute("SELECT * FROM memory_items WHERE id=?", (mid,)).fetchone()),
                "memory_versions": dict(db.execute("SELECT * FROM memory_versions WHERE memory_id=?", (mid,)).fetchone()),
                "memory_source_links": dict(db.execute("SELECT * FROM memory_source_links WHERE memory_id=?", (mid,)).fetchone()),
            }
            for i in range(count-6):
                # Constrained load fixtures only. These private legacy topics share one synthetic evidence link.
                # No extraction, review throughput or authority conclusions are drawn from the cloned records.
                key = f"synthetic-load-{i:04}"
                changes = {"memory_items":dict(id=key, topic=f"legacy.{i}"),
                           "memory_versions":dict(memory_id=key, content=f"画册第{i}页记录了石桥"),
                           "memory_source_links":dict(memory_id=key)}
                for table, template in templates.items():
                    row = {**template, **changes[table]}
                    db.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                               tuple(row.values()))
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def measure(folder, scaled, count):
    index = json.loads((folder/"index.json").read_text())
    scope = Scope(**index["scopes"]["owner"])
    path = scaled/f"{count}.sqlite"
    with TemporaryDirectory() as tmp, patch.dict(os.environ, {"AETHERIA_TRIAL_KEY":FIXTURE_KEY}):
        copy = Path(tmp)/"core.sqlite"
        shutil.copyfile(path, copy)
        with closing(Store(copy)) as store:
            core = Core(config(folder), store)
            stamp = index["checkpoints"]["six"]
            requests = [LiveMemoryContextRequest(scope, q, core.effective_recipient, core.live.snapshot()) for q in QUERIES]
            _, policy = store.cognitive.live_permission(scope, requests[0].recipient, requests[0].route)
            def block(req):
                return store.cognitive.live_memory_block(req, policy, stamp)
            included = [[u.reference["memory_id"] for u in block(req).units] for req in requests]
            samples = []
            for _ in range(12):
                for req in requests:
                    start = perf_counter_ns()
                    block(req)
                    samples.append((perf_counter_ns()-start)/1e6)
            steps = []
            for req in requests:
                calls = 0
                def progress():
                    nonlocal calls
                    calls += 1
                    return 0
                store.db.set_progress_handler(progress, 100)
                try:
                    block(req)
                finally:
                    store.db.set_progress_handler(None, 0)
                steps.append(getattr(store.memory_projection, "last_recall_vm_steps_floor1000", calls*100))
            tracemalloc.start()
            try:
                for req in requests:
                    block(req)
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
            ordered = sorted(samples)
            return dict(eligible=count, db_sha256=sha(path), queries=QUERIES, returned=included, samples_ms=samples,
                        p50_ms=ordered[math.ceil(.5*len(ordered))-1], p95_ms=ordered[math.ceil(.95*len(ordered))-1],
                        sqlite_vm_steps=steps, vm_step_resolution=1000 if hasattr(store.memory_projection, "last_recall_vm_steps_floor1000") else 100, python_peak_bytes=peak,
                        process_peak_rss_bytes_macos=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fixture", type=Path)
    cli.add_argument("scaled", type=Path)
    cli.add_argument("--size", type=int, choices=SIZES)
    args = cli.parse_args()
    if args.size:
        print(json.dumps(measure(args.fixture, args.scaled, args.size), ensure_ascii=False))
    else:
        populate(args.fixture, args.scaled)
