"""Isolated full natural-chat assembly, including warm retrieval and the actual evidence joins."""
import asyncio
import sys
from aetheria_m0 import recall_timing
from contextlib import closing
from dataclasses import asdict, replace
from datetime import date, timedelta
import json
import os
from pathlib import Path
import tempfile
from .assembly_spans import Timeline
from unittest.mock import patch

from aetheria_m0 import care, chapters, continuity, evolution_contract, evolution_ledger as ledger
from aetheria_m0.hybrid_recall import Recall
from aetheria_m0.identity import now_ms
from aetheria_m0.memory import digest
from aetheria_m0.schema_v2 import Decision
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import generate, NEEDLE, RECIPIENT, ROUTE, LiveMemoryContextRequest
from m0.tests.test_continuity import Continuity
from m0.tests.test_memory import scopes_card


def seed(store):
    db = store.db
    char = db.execute("SELECT character_id FROM memory_items LIMIT 1").fetchone()[0]
    fixture = Continuity()
    fixture.db, fixture.store = db, store
    fixture.bound = dict(continuity="owner_history_v1", chat_recipient=digest(asdict(RECIPIENT)),
                         follow_character=True, chat_binding="binding", discovery_rules="memory_batch_v1",
                         **evolution_contract.controls())
    store.cognitive.assisted_binding = lambda *args, **kw: ("binding",)
    for i in range(1024):
        if i % 16 == 0:
            scope = scopes_card(store, char)
            sid = fixture.open_scope(scope)
        fixture.add(scope, sid, f"第{i}次和你一起挑选摄影画册的封面。")
    scope = scopes_card(store, char)
    fixture.open_scope(scope)
    request = LiveMemoryContextRequest(scope, "我去沙漠拍流星雨是在什么时候？", RECIPIENT, ROUTE)
    grant = continuity.grant(store, request)
    lines = tuple(continuity.sources(store, request, grant))
    assert len(lines) == 1024
    with db:
        care.write(db, scope, "chapters", approval=chapters.approval(grant[1]), after=0)
        for i, line in enumerate(lines):
            row = replace(line, day=(date.today()-timedelta(days=i)).isoformat())
            ledger.apply(store.persona, scope[:2], 1, [row], [row],
                         dict(positive=False, summary="摄影画册", mood="neutral", corrections=[]), now_ms())
    return request


async def run(path):
    generate(path, 513)
    timer = Timeline()
    with closing(Recall(os.environ["AETHERIA_MEMORY_ONNX_DIR"])) as engine, timer.instrument(engine), \
            closing(Store(path)) as store, patch.object(store, "live_route", return_value=ROUTE):
        req = seed(store)
        engine.preheat()
        engine.activate(store, req)
        await engine.building
        await engine.episodes.task
        assert engine.index.count == 513 and len(engine.episodes.vectors) == 1024
        samples = []
        for i in range(101):
            with recall_timing.sample() as timing:
                timer.start()
                decision = Decision()
                prepared = await engine.prepare(store, req, decision)
                snap = store.cognitive.build_live_memory(req, schema_query=decision, prepared=prepared)
                ns, spans = timer.finish()
                assert sum(spans.values()) == ns
                if i:
                    assert all(spans.get(k, 0) > 0 for k in (
                        "dispatch", "resume", "embedding", "scene", "rank", "memory", "companionship"))
                elapsed = ns / 1e6
                timing["exclusive_ns"] = spans
            print(json.dumps(dict(us=round(elapsed*1000), **timing)), file=sys.stderr)
            assert NEEDLE in str(snap.document["memory"])
            assert "互动1024天" in str(snap.document["companionship"]["state"])
            assert len(snap.document["companionship"]["recent"]) == 4
            assert len(snap.manifest["growth_sources"][0]["sources"]) <= 24
            samples.append(elapsed)
        first, *warm = samples
        p95 = sorted(warm)[94]
        print(json.dumps(dict(first=first, p95=p95, raw=warm)))
        assert p95 <= 15


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(run(Path(tmp) / "513"))
