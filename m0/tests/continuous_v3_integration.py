"""Real Core on a disposable local Messages route. Run with all three schema flags."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aetheria_m0 import hybrid_recall, memory_api, memory_extraction_v3 as v3
from aetheria_m0.cognitive import LiveMemoryContextRequest
from aetheria_m0.continuous_memory import DAY, INTERVAL
from aetheria_m0.identity import new_id, now_ms, Rejected
from m0.tests.model_gateway_integration import cognition
from m0.tests.test_memory import source, scopes_card
from m0.tests.test_schema_pipeline import proposal
from m0.tests.typed_memory_integration import boot, call, provider, route, transitions


async def scenario(dsh, kind):
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                driver = s.core.continuous
                cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
                review = cognition(s, "api_review", maximum=2, days=1)
                assert review["instruction"] == v3.INSTRUCTION and review["discovery_rules"] == v3.SCHEMA
                cognition(s, "api_authorize", maximum=2, days=1, review=review["review"])
                assert not s.db.execute("SELECT 1 FROM extraction_grants").fetchone()
                binding = driver.api_binding()[1]
                try:
                    memory_api.payload(binding, v3.INSTRUCTION, "example")
                except Rejected:
                    pass
                else:
                    raise AssertionError("V3 accepted on legacy transport")
                text = "我偏爱很薄的瓷杯。"
                output = dict(schema=v3.SCHEMA, kind=kind)
                if kind in v3.KINDS:
                    text, fields = next(transitions(kind, 0))
                    output.update(speaker="owner", evidence_id="source", quote=text, content=text,
                                  modality="asserted", **fields)
                elif kind == "fact":
                    output["fact"] = json.loads(proposal(text, schema=v3.MEMORY_SCHEMA, scope="durable"))
                elif kind == "invalid":
                    output = {"schema":"memory_extraction_v2", "kind":"no_candidate"}
                endpoint.responder = lambda *_: json.dumps(output)
                source(s.core.store, s.scope, new_id(), text)
                driver.tick()
                assert not driver.active
                s.delivery("presence", available=True, cognition_idle=True)
                driver.tick()
                assert driver.active, cognition(s, "status")
                await asyncio.wait_for(driver.task, 8)
                item, = cognition(s, "status")["items"]
                assert item["sent_at"] and item.get("model_kind") == kind, item
                request, = endpoint.requests
                assert request["system"] == v3.INSTRUCTION and request["model"] == "deepseek-flash"
                assert request["thinking"] == {"type":"enabled"} and request["output_config"] == {"effort":"low"}
                assert bool(item["candidate_id"]) == (kind not in ("none", "invalid"))
                if kind in v3.KINDS:
                    cid = item["candidate_id"]
                    detail = (await call(s, "memory_inspect", candidate_id=cid))["typed"]
                    confirm = dict(stamp=detail["stamp"], payload=detail["payload"], parents=[], people={"p1":"new"})
                    result = await call(s, "memory_review", target_id=cid, request_key=new_id(),
                                        change=dict(action="accept", expected_version=1, typed=confirm))
                    mid = result["memory_id"]
                    req = LiveMemoryContextRequest(s.scope, "hello", s.core.effective_recipient, s.core.live.snapshot())
                    access = hybrid_recall.authority(s.core.store, req)
                    assert not hybrid_recall.gate(s.db, access, [(mid, 1)], kind, now_ms(), [])
                    key = dict(memory_id=mid, memory_version=1)
                    grant = await call(s, "assisted_recall_review", **key)
                    await call(s, "assisted_recall_set", **key, review=grant["review"], allow=True)
                    assert hybrid_recall.admit(s.db, access, (mid, 1), now_ms(), [])[0].content == text
                print(kind, item["status"], "posts", len(endpoint.requests), flush=True)


async def switch_conversation(dsh):
    from types import SimpleNamespace
    from spikes.avatar import quick_chat

    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                store = s.core.store
                driver = s.core.continuous
                first = s.scope
                second = scopes_card(store, first.character_id)
                chat = quick_chat.QuickChat(SimpleNamespace(state=root, core_state=root,
                    character=first.character_id, conversation=first.conversation_id), lambda _: None)

                async def request(state, method, **fields):
                    return await s.core.command(dict(method=method, **fields))

                async def switch(target):
                    with patch.object(quick_chat, "request", request):
                        result = await chat.handle("chat_bind", target._asdict())
                    assert result["binding"]["conversation_id"] == target.conversation_id
                    s.scope = target
                    return cognition(s, "status")

                def mode(value):
                    return cognition(s, "mode", mode=value, revision=cognition(s, "status")["revision"])

                limits = dict(maximum=2, days=1)
                mode("local")
                single = cognition(s, "api_review", **limits)
                try:
                    cognition(s, "follow_authorize", **limits, review=single["review"])
                except Rejected as e:
                    assert str(e) == "authorization_changed"
                else:
                    raise AssertionError("session consent was widened")
                cognition(s, "api_authorize", **limits, review=single["review"])
                assert (await switch(second))["mode"] == "closed"
                source(store, first, new_id(), "我喜欢木雕。")
                mode("local")
                review = cognition(s, "follow_review", **limits)
                assert review["follow_character"]
                before = cognition(s, "follow_authorize", **limits, review=review["review"])
                old = source(store, second, new_id(), "我喜欢水彩。")
                assert cognition(s, "status")["items"][0]["status"] == "pending"
                after = await switch(first)
                assert after["mode"] == "local" and not after["items"]
                assert after["expires_at"] == before["expires_at"] and after["full_message_api"]["follow_character"]
                assert s.db.execute("SELECT status FROM cognition_opportunities WHERE source_event_id=?",
                                    (old,)).fetchone()[0] == "closed"
                endpoint.responder = lambda *_: json.dumps(dict(schema=v3.SCHEMA, kind="none"))
                source(store, first, new_id(), "我喜欢陶艺。")
                s.delivery("presence", available=True, cognition_idle=True)
                driver.tick()
                await asyncio.wait_for(driver.task, 8)
                assert cognition(s, "status")["items"][0]["model_kind"] == "none"
                s.delivery("retire")
                mode("paused")
                after = await switch(second)
                assert after["mode"] == "paused" and after["used"] == after["sent"] == 1
                assert after["expires_at"] == before["expires_at"] and after["maximum"] == 2
                mode("local")
                cognition(s, "revoke", revision=cognition(s, "status")["revision"])
                assert (await switch(first))["mode"] == "closed"
                for target, change in ((second, "expiry"), (first, "credential")):
                    mode("local")
                    plan = cognition(s, "follow_review", **limits)
                    grant = cognition(s, "follow_authorize", **limits, review=plan["review"])
                    override = (patch.object(driver, "clock", return_value=grant["expires_at"])
                                if change == "expiry" else patch.dict(os.environ, {cfg["credential_ref"]: "replaced"}))
                    with override:
                        assert (await switch(target))["mode"] == "closed"
                assert len(endpoint.requests) == 1
                print("same character, fresh sources, shared usage, pause and revoke passed", flush=True)


async def development_consent(dsh):
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        terms = dict(maximum=None, days=None)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key, "AETHERIA_DEV_CONTINUOUS":"1"}):
            async with boot(root, endpoint, dsh) as s:
                driver, store = s.core.continuous, s.core.store
                now = (now_ms() // 60000 + 1) * 60000 + 1000
                driver.clock = store.cognition_clock = lambda: now
                cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
                bounded = dict(maximum=8, days=7)
                preview = cognition(s, "follow_review", **bounded)
                cognition(s, "follow_authorize", **bounded, review=preview["review"])
                for i in range(9):
                    source(store, s.scope, new_id(), f"我完成了第{i+1}幅素描。")
                plan = cognition(s, "follow_review", **terms)
                assert plan["unlimited"] and plan["keep_pending"]
                try:
                    cognition(s, "follow_authorize", **terms, review=preview["review"])
                except Rejected as exc:
                    assert str(exc) == "authorization_changed"
                else:
                    raise AssertionError("old preview widened")
                st = cognition(s, "follow_authorize", **terms, review=plan["review"])
                assert st["maximum"] is st["expires_at"] is None and st["queued"] == 9
                endpoint.responder = lambda *_: json.dumps(dict(schema=v3.SCHEMA, kind="none"))
                for i in range(9):
                    s.delivery("presence", available=True, cognition_idle=True)
                    driver.tick()
                    assert driver.active
                    await asyncio.wait_for(driver.task, 8)
                    driver.tick()
                    assert not driver.active
                    now += INTERVAL
                assert len(endpoint.requests) == 9
                s.delivery("retire")
                now += 8 * DAY
                driver.refresh_binding()
                other = scopes_card(store, s.scope.character_id)
                cognition(s, "switch", next_conversation_id=other.conversation_id)
                s.scope = other
                st = cognition(s, "status")
                assert st["used"] == st["sent"] == 9 and st["full_message_api"]["unlimited"]
                assert st["full_message_api"]["state"] == "authorized"
                st = cognition(s, "revoke", revision=st["revision"])
                assert st["full_message_api"]["state"] == "not_authorized"
                print("dev: preserved 9 pending, interval enforced, 9 sent, day 8 switch and revoke passed")
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key, "AETHERIA_DEV_CONTINUOUS":"0"}):
            async with boot(root, endpoint, dsh, s.scope.character_id) as other:
                cognition(other, "mode", mode="local", revision=cognition(other, "status")["revision"])
                try:
                    cognition(other, "follow_review", **terms)
                except Rejected as exc:
                    assert str(exc) == "invalid_request"
                else:
                    raise AssertionError("unlimited consent outside development")


async def main(dsh):
    await development_consent(dsh)
    await switch_conversation(dsh)
    for kind in ("none", "invalid", "fact", *v3.KINDS):
        await scenario(dsh, kind)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
