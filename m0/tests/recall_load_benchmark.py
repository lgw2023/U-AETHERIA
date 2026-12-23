"""Opt-in synthetic 513-entry benchmark. Run when other tests have stopped."""
import asyncio
import sys
from aetheria_m0 import recall_timing
from contextlib import ExitStack, closing
import json
import math
import os
from pathlib import Path
from statistics import median
import tempfile
from time import perf_counter

from aetheria_m0.cognitive import LiveMemoryContextRequest
from aetheria_m0.hybrid_recall import Recall
from aetheria_m0.identity import now_ms
from aetheria_m0.schema_v2 import Decision
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import generate, NEEDLE, RECIPIENT, ROUTE, scopes_card


def sample(name, rows):
    times = [ms for ms, hit in rows]
    print(json.dumps(dict(tier=name, samples=len(rows), hits=sum(hit for ms, hit in rows),
                          p50=median(times), p95=sorted(times)[math.ceil(.95 * len(times)) - 1],
                          raw=rows)), flush=True)


async def run(path):
    root = os.environ["AETHERIA_MEMORY_ONNX_DIR"]
    generate(path, 513)
    with ExitStack() as stack:
        store = stack.enter_context(closing(Store(path)))
        char = store.db.execute("SELECT character_id FROM memory_items LIMIT 1").fetchone()[0]
        store.cognitive.assisted_binding = lambda *a, **kw: ("binding",)
        request = LiveMemoryContextRequest(scopes_card(store, char), "我去沙漠拍流星雨是在什么时候？",
                                           RECIPIENT, ROUTE)
        decision = Decision()
        print("fixture journal", store.db.execute("PRAGMA journal_mode").fetchone()[0], file=sys.stderr)

        async def timed(engine):
            with recall_timing.sample() as timing:
                start = perf_counter()
                result = await engine.prepare(store, request, decision)
                projected = result.project(store, request, decision, now_ms()) if result else []
                ms = 1000 * (perf_counter() - start)
            print(json.dumps(dict(us=round(ms*1000), **timing)), file=sys.stderr)
            return ms, bool(projected and projected[0][0]["content"] == NEEDLE)

        # Fresh service and empty index, OS page cache retained. Include
        # foreground lexical fallback, never wait for the asynchronous rebuild.
        cold = []
        for _ in range(30):
            engine = Recall(root)
            try:
                cold.append(await timed(engine))
            finally:
                engine.close()
                engine.pool.shutdown(wait=True)
                engine.foreground.shutdown(wait=True)
                await asyncio.sleep(0)
        sample("cold", cold)

        async def warm():
            engine = stack.enter_context(closing(Recall(root)))
            await timed(engine)
            await engine.building
            assert engine.index.count == 513 and engine.worker.encoder is not None
            assert (await timed(engine))[1]
            return engine

        primary = await warm()
        sample("warm", [await timed(primary) for _ in range(100)])
        # Three independent ONNX workers, same read-only fixture and loop.
        # Start all three together on each iteration. Keep all samples.
        workers = [primary, await warm(), await warm()]
        rows = []
        for _ in range(100):
            rows.extend(await asyncio.gather(*(timed(e) for e in workers)))
        sample("parallel_3", rows)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(run(Path(folder) / "513"))
