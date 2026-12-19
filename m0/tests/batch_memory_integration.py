"""Opt-in loopback Core smoke with the actual foreground SDK and local ONNX encoder."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

from aetheria_m0.batch_protocol import SCHEMA
from aetheria_m0.identity import new_id, now_ms, Rejected
from aetheria_m0.live import read_route
from aetheria_m0.schema_v2 import NATURAL_CHAT
from m0.tests.model_gateway_integration import cognition, completed, submit
from m0.tests.test_memory import source, scopes_card
from m0.tests.typed_memory_integration import boot, call, provider, route


def enable(s):
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    review = cognition(s, "batch_review", maximum=None, days=None)
    assert review["discovery_rules"] == SCHEMA
    cognition(s, "batch_authorize", maximum=None, days=None, review=review["review"])


async def accept(s, cid):
    item = await call(s, "memory_inspect", candidate_id=cid)
    d = item["typed"]
    review = dict(stamp=d["stamp"], payload=d["payload"], people={}, parents=[])
    result = await call(
        s,
        "memory_review",
        target_id=cid,
        request_key=new_id(),
        change=dict(action="accept", expected_version=1, typed=review),
    )
    key = dict(memory_id=result["memory_id"], memory_version=1)
    preview = await call(s, "assisted_recall_review", **key)
    await call(s, "assisted_recall_set", **key, review=preview["review"], allow=True)
    return result["memory_id"]


async def scenario(s, realtime):
    enable(s)
    driver, db = s.core.continuous, s.db
    clock = now_ms() + 10000
    if not realtime:
        driver.clock = s.core.store.cognition_clock = lambda: clock
    s.delivery("presence", available=True, cognition_idle=False)
    coffee = dict(
        source=1,
        content="我平时只喝无糖拿铁",
        actor="owner",
        action="喝",
        object="无糖拿铁",
        phase="in_progress",
        stance="like",
    )
    plan = dict(
        source=1,
        content="我明天去西湖",
        actor="owner",
        action="去",
        object="西湖",
        phase="planned",
        time_quote="明天",
        stance="event",
    )
    text = "唉我平时只喝无糖拿铁，明天还得去西湖。"
    s.endpoint.responder = lambda *_: "早点休息吧。"
    await completed(s, await submit(s, text))
    start = time.monotonic()
    (sid,) = db.execute("SELECT source_event_id FROM memory_inbox").fetchone()
    driver.tick()
    assert not driver.batches.task

    async def batch(*items):
        s.endpoint.responder = lambda *_: json.dumps(dict(schema=SCHEMA, items=items), ensure_ascii=False)
        last = driver.batches.task
        driver.tick()
        task = driver.batches.task
        assert task and task is not last, [dict(r) for r in db.execute("SELECT * FROM memory_inbox")]
        await asyncio.wait_for(task, 15)
        row = db.execute("SELECT * FROM memory_batches ORDER BY rowid DESC LIMIT 1").fetchone()
        assert row["state"] == "done", dict(row)
        return db.execute(
            "SELECT * FROM memory_batch_items WHERE batch_id=? ORDER BY item_no", (row["attempt_id"],)
        ).fetchall()

    if realtime:
        await asyncio.sleep(44)
    else:
        clock += 44999
    driver.tick()
    assert not driver.batches.task
    if realtime:
        await asyncio.sleep(1.05)
    else:
        clock += 1
    a, b = await batch(coffee, plan)
    print("silence", time.monotonic() - start, "seconds incl transport", flush=True)
    assert a["evidence_id"] == b["evidence_id"] and a["candidate_id"] != b["candidate_id"]
    ma, mb = [await accept(s, row["candidate_id"]) for row in (a, b)]
    assert s.core.hybrid_recall.worker.encoder

    def enqueue(message):
        for msg in [message, "好呀", "嗯嗯", "太好了"]:
            source(s.core.store, s.scope, new_id(), msg)

    enqueue("咖啡我习惯点不加糖的拿铁")
    (dup,) = await batch(
        dict(coffee, content="我习惯点不加糖的拿铁。", object="不加糖的拿铁", action="点", stance="habit")
    )
    assert dup["decision"] == "duplicate" and dup["memory_id"] == ma, dict(dup)
    refs = s.core.store.memory.evidence_page(s.scope.character_id, None, ma, 1, 0, 20)["items"]
    assert len(refs) == 2 and all("quote" in r for r in refs)
    enqueue("我不喜欢无糖拿铁了")
    (changed,) = await batch(dict(coffee, content="我不喜欢无糖拿铁了", stance="dislike"))
    assert changed["decision"] == "conflict" and changed["memory_id"] == ma, dict(changed)
    assert (await call(s, "memory_inspect", candidate_id=changed["candidate_id"]))["conflicts"]
    await call(
        s, "memory_review", target_id=ma, request_key=new_id(), change=dict(action="forget", expected_version=1)
    )
    assert not db.execute("SELECT 1 FROM memory_suppressed_turns").fetchone()
    try:
        s.core.store.memory.extract(s.scope.character_id, sid)
    except Rejected:
        pass
    else:
        raise AssertionError("replay")
    s.endpoint.responder = lambda *_: "你打算去西湖。"
    prompt = "我明天打算去哪儿？"
    await completed(s, await submit(s, prompt))
    delivered = s.endpoint.archives[prompt]["memory"]
    assert len(delivered) == 1 and "西湖" in delivered[0]["content"], delivered
    assert text in str(s.endpoint.archives[prompt]["turns"])
    await call(
        s, "memory_review", target_id=mb, request_key=new_id(), change=dict(action="forget", expected_version=1)
    )
    enqueue(text)
    (fresh,) = await batch(dict(coffee, source=2))
    assert fresh["decision"] == "candidate"
    assert await accept(s, fresh["candidate_id"]) != ma
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    print("four turns, duplicate, conflict, A/B recall and independent forget, new source OK", flush=True)

    # Keep the old queue across departure and a same-character switch.
    original = s.scope
    cognition(s, "depart")
    target = scopes_card(s.core.store, original.character_id)
    cognition(s, "switch", next_conversation_id=target.conversation_id)
    s.scope = target
    assert cognition(s, "status")["batch"]["queued"] == 1
    with db:
        db.execute("UPDATE memory_inbox SET quiet_since=quiet_since-45000 WHERE state='pending'")
    assert not await batch()
    assert not db.execute("SELECT 1 FROM memory_inbox WHERE state='pending'").fetchone()
    print("departure, same-character switch and asynchronous drain OK", flush=True)

    # Hold a sent batch at the server. Chat must still emit before its own EOF.
    s.endpoint.responder = lambda *_: "好呀。"
    previous = driver.batches.task
    for message in ("我平时喜欢喝豆浆", "明天要去看花", "有点困呢", "今天开心！"):
        await completed(s, await submit(s, message))
        if message != "今天开心！":
            driver.tick()
            assert driver.batches.task is previous
    assert cognition(s, "status")["batch"]["queued"] == 4
    sent = asyncio.Event()
    loop = asyncio.get_running_loop()
    from threading import Event

    release = Event()

    def responder(text, archive):
        if archive is not None:
            return "我在。 慢慢说。"
        loop.call_soon_threadsafe(sent.set)
        release.wait(12)
        return json.dumps(dict(schema=SCHEMA, items=[coffee]))

    s.endpoint.responder = responder
    driver.tick()
    await asyncio.wait_for(sent.wait(), 5)
    assert len(json.loads(s.endpoint.requests[-1]["messages"][0]["content"][0]["text"])) == 4
    prompt = "只看这一条，我明天有什么计划？"
    gate = s.endpoint.hold(prompt)
    start = time.monotonic()
    try:
        op = await submit(s, prompt)
        await s.wait(lambda: any(d["id"] == op for d in s.core.deltas), renew=False)
        print("foreground prefix ms", round(1000 * (time.monotonic() - start), 2), flush=True)
        assert not driver.batches.task.done() and not release.is_set()
        assert not ({"turns", "memory"} & s.endpoint.archives[prompt].keys())
        cognition(s, "revoke", revision=cognition(s, "status")["revision"])
    finally:
        release.set()
        gate.set()
    await completed(s, op)
    await driver.batches.task
    result = db.execute("SELECT state FROM memory_batches ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert result == "authorization_changed", result
    assert not db.execute("SELECT 1 FROM memory_inbox WHERE state IN ('pending','running')").fetchone()
    print("revocation discarded late result and current-only omitted empty archive fields", flush=True)


async def main(dsh, realtime=False):
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        cfg["reply_schema"] = NATURAL_CHAT
        path = root / "live-route.json"
        path.write_text(json.dumps(cfg))
        cfg["approved_scope"] = read_route(root).grant
        path.write_text(json.dumps(cfg))
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                await scenario(s, realtime)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), "--realtime" in sys.argv))
