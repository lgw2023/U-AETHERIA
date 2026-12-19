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
    assert status["full_message_api"]["daily_policy"] == "daily_owner_v1"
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
    assert status["full_message_api"]["daily_policy"] == "daily_owner_v1"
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


async def main(dsh):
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
                await run(s)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]).resolve()))
