"""Isolated loopback: optional consent, atomic publication and cross-session use."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aetheria_m0.continuous_memory import INTERVAL
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.live import read_route
from aetheria_m0.memory_extraction_v3 import SCHEMA, MEMORY_SCHEMA
from aetheria_m0.schema_v2 import NATURAL_CHAT
from m0.tests.model_gateway_integration import cognition, submit, completed
from m0.tests.test_memory import source, scopes_card
from m0.tests.test_schema_pipeline import proposal
from m0.tests.typed_memory_integration import boot, call, provider, route


def fact(text, **fields):
    return dict(schema=SCHEMA, kind="fact", fact=json.loads(proposal(
        text, schema=MEMORY_SCHEMA, scope="durable", topic="preference.drink", **fields)))


def plan(text, action):
    return dict(schema=SCHEMA, kind="event", speaker="owner", evidence_id="source", quote=text, content=text,
                phase="planned", modality="planned", actor="owner", action=action, time_quote="明天", precision="relative")


async def run(s):
    driver = s.core.continuous
    now = (now_ms() // 60000 + 1) * 60000 + 1000
    driver.clock = s.core.store.cognition_clock = lambda: now
    terms = dict(maximum=None, days=None)
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    normal = cognition(s, "follow_review", **terms)
    assert "daily_policy" not in normal
    try:
        cognition(s, "daily_authorize", review=normal["review"], **terms)
    except Rejected as error:
        assert str(error) == "authorization_changed"
    else:
        raise AssertionError("ordinary grant widened")
    daily = cognition(s, "daily_review", **terms)
    status = cognition(s, "daily_authorize", review=daily["review"], **terms)
    assert status["full_message_api"]["daily_policy"] == "daily_owner_v2"
    assert not status["items"]

    async def extract(text, response, expected):
        nonlocal now
        source(s.core.store, s.scope, new_id(), text)
        s.endpoint.responder = lambda *_: json.dumps(response)
        s.delivery("presence", available=True, cognition_idle=True)
        driver.tick()
        assert driver.active
        await asyncio.wait_for(driver.task, 10)
        s.delivery("retire")
        now += INTERVAL
        item = cognition(s, "status")["items"][0]
        assert item["review_status"] == expected, (text, item)
        print(expected, text, flush=True)

    with patch.object(s.core.assisted, "recall", side_effect=Rejected("authorization_changed")):
        text = "我喜欢吃米饭。"
        await extract(text, dict(schema=SCHEMA, kind="fact", fact=json.loads(proposal(
            text, schema=MEMORY_SCHEMA, scope="durable", topic="preference.food"))), "pending")
    assert not s.db.execute("SELECT 1 FROM memory_versions").fetchone()
    assert not s.db.execute("SELECT 1 FROM memory_reviews").fetchone()
    text = "我一直喜欢喝绿茶。"
    await extract(text, fact(text), "accepted")
    text = "我明天打算去旅游。"
    await extract(text, plan(text, "去旅游"), "accepted")
    text = "我明天计划跑步。"
    await extract(text, plan(text, "跑步"), "pending")
    for text in ("我喜欢喝红茶。", "我朋友喜欢喝豆浆。"):
        await extract(text, fact(text), "pending")
    before = len(cognition(s, "status")["items"])
    source(s.core.store, s.scope, new_id(), "我喜欢喝牛奶但过敏了。")
    assert len(cognition(s, "status")["items"]) == before
    assert s.db.execute("SELECT count(*) FROM eligible_assisted_recall").fetchone()[0] == 2
    assert s.db.execute("SELECT count(*) FROM memory_reviews WHERE request_key LIKE 'daily_%'").fetchone()[0] == 2
    other = scopes_card(s.core.store, s.scope.character_id)
    cognition(s, "switch", next_conversation_id=other.conversation_id)
    s.scope = other
    status = cognition(s, "status")
    assert status["full_message_api"]["daily_policy"] == "daily_owner_v2"
    cognition(s, "revoke", revision=status["revision"])
    assert cognition(s, "status")["full_message_api"]["state"] == "not_authorized"
    s.endpoint.responder = lambda *_: "好呀。"
    for query, word in [("我喜欢喝什么？", "绿茶"), ("我明天有什么计划？", "旅游")]:
        await completed(s, await submit(s, query))
        memory, = s.endpoint.archives[query]["memory"]
        assert word in memory["content"]
    assert not cognition(s, "status")["items"]
    for mid, version in s.db.execute("SELECT memory_id,version FROM eligible_assisted_recall").fetchall():
        await call(s, "assisted_recall_set", memory_id=mid, memory_version=version, review="", allow=False)
    assert not s.db.execute("SELECT 1 FROM eligible_assisted_recall").fetchone()
    print("automatic admission, conflicts, rollback, switch, revoke and version withdrawal passed")


async def receipts(s):
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    terms = dict(maximum=None, days=None)
    consent = cognition(s, "daily_review", **terms)
    cognition(s, "daily_authorize", review=consent["review"], **terms)
    driver = s.core.continuous
    # Source receipt uses wall time. Keep the test clock moving during submit.
    offset = 0
    driver.clock = s.core.store.cognition_clock = lambda: now_ms() + offset

    async def send(text, proposal):
        nonlocal offset
        s.endpoint.responder = lambda *_: "好呀。"
        op = await submit(s, text)
        await completed(s, op)
        s.endpoint.responder = lambda *_: json.dumps(proposal)
        s.delivery("presence", available=True, cognition_idle=True)
        driver.tick()
        assert driver.active, cognition(s, "status")["items"]
        await asyncio.wait_for(driver.task, 10)
        s.delivery("retire")
        offset += INTERVAL
        return op

    async def status():
        return (await call(s, "conversation_status"))["memory_receipts"]

    mixed = "我朋友爱喝咖啡，我喜欢绿茶"
    pending = await send(mixed, fact(mixed, action="喜欢", object="绿茶"))
    assert (await call(s, "conversation_status"))["memory_states"][pending] == "review"
    assert "有条件的自动保存" in s.endpoint.requests[-2]["system"]
    assert "save_mode" not in json.dumps(s.endpoint.requests[-2])
    assert cognition(s, "status")["items"][0]["review_status"] == "pending" and not await status()
    text = "我明天打算去旅游。"
    await send(text, dict(plan(text, "去旅游"), content="owner 明天打算去旅游。"))
    assert not cognition(s, "status")["items"][0].get("candidate_id") and not await status()
    op = await send(text, plan(text, "去旅游"))
    query = dict(query={"include_typed": True}, limit=5)
    item, = (await call(s, "memory_search", **query))["items"]
    assert item["automatic"]
    d = item["typed"]
    ref = dict(memory_id=item["id"], memory_version=1)
    receipt = dict(**ref, status="auto_saved", plan_day=d["plan_day"], summary=text, chat_revoked=False)
    assert await status() == {op: receipt}
    await call(s, "assisted_recall_set", **ref, allow=False, review="")
    assert await status() == {op: dict(receipt, chat_revoked=True)}
    edit = dict(stamp=d["stamp"], payload=dict(d["payload"], content="我明天计划去旅游。"),
                people={}, parents=d["parents"])
    await call(s, "memory_review", target_id=item["id"], request_key=new_id(),
               change=dict(action="correct", expected_version=1, typed=edit))
    assert await status() == {op: "updated"}
    updated, = (await call(s, "memory_search", **query))["items"]
    assert not updated.get("automatic") and updated["typed"]["plan_day"] == d["plan_day"]
    try:
        await call(s, "memory_review", target_id=item["id"], request_key=new_id(),
                   change=dict(action="forget", expected_version=1))
    except Rejected as error:
        assert str(error) == "version_conflict"
    else:
        raise AssertionError("stale withdrawal")
    ref["memory_version"] = 2
    review = await call(s, "assisted_recall_review", **ref)
    assert not review["enabled"]
    await call(s, "assisted_recall_set", **ref, review=review["review"], allow=True)
    assert (await call(s, "assisted_recall_review", **ref))["enabled"]
    print("silent review, invalid summary, plan receipt, revoke, stale withdrawal and reapproval passed")


async def main(dsh, scenario):
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        cfg["reply_schema"] = NATURAL_CHAT
        path = root/"live-route.json"
        path.write_text(json.dumps(cfg))
        cfg["approved_scope"] = read_route(root).grant
        path.write_text(json.dumps(cfg))
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key, "AETHERIA_DEV_CONTINUOUS":"1",
                                     "AETHERIA_MEMORY_ONNX_DIR":str(root)}):
            async with boot(root, endpoint, dsh) as s:
                await scenario(s)


if __name__ == "__main__":
    for scenario in (run, receipts):
        asyncio.run(main(Path(sys.argv[1]).resolve(), scenario))
