"""Foreground streaming and background ingestion on an isolated loopback Messages route."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.avatar_signal import AvatarProjection

from aetheria_m0.identity import new_id
from aetheria_m0.live import read_route
from aetheria_m0.memory_extraction_v3 import SCHEMA
from aetheria_m0.schema_v2 import NATURAL_CHAT
from m0.tests.model_gateway_integration import cognition, completed, submit
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.typed_memory_integration import boot, call, provider, route


async def streamed(s, prompt, prefix, ending, *, cancel=False):
    gate = s.endpoint.hold(prompt)
    s.endpoint.responder = lambda *_: "<face:surprised>" + prefix + " " + ending
    try:
        op = await submit(s, prompt)
        await s.wait(lambda: any(d["id"] == op for d in s.core.deltas)
                     or s.core.store.get(op)["turn_state"] in ("failed", "unknown"), renew=False)
        row = s.core.store.get(op)
        assert row["turn_state"] == "running", (row, s.core.connection)
        event = await call(s, "events", operation=op, generation=s.core.generation, after=0)
        assert "".join(d["text"] for d in event["deltas"]) == prefix
        args = dict(operation=op, turn_id=row["turn_id"])
        partial = await call(s, "stream_prefix", **args)
        assert partial["prefix"]["text"] == prefix and not gate.is_set()
        assert not row["response"]
        if cancel:
            assert (await call(s, "cancel", operation=op))["accepted"]
    finally:
        gate.set()
    if cancel:
        await s.wait(lambda: s.core.store.get(op)["turn_state"] == "cancelled", renew=False)
        assert not s.core.store.get(op)["response"]
    else:
        await completed(s, op)
        assert s.core.store.get(op)["response"] == prefix + " " + ending
    assert (await call(s, "stream_prefix", **args))["prefix"] is None
    assert s.endpoint.requested[prompt] == 1
    packet = s.endpoint.requests[-1]
    assert packet["stream"] and not packet.get("tools")
    assert all(k not in json.dumps(packet) for k in ("grounded_reply", "evidence_id", "grounding"))
    print("prefix before EOF, single POST,", "cancelled" if cancel else "completed", flush=True)


async def controls(s):
    prompt = "请记住，我明天打算去旅游。"
    posts = len(s.endpoint.requests)
    await streamed(s, "帮我记住下周汇报我好紧张", "紧张很正常。", "要不要一起过一遍开头？")
    assert list((await call(s, "conversation_status"))["memory_receipts"].values()) == ["not_saved"]
    await streamed(s, "记住这次教训！", "这次不容易。", "先歇一会儿吧。")
    assert len((await call(s, "conversation_status"))["memory_receipts"]) == 1
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    grant = cognition(s, "api_review", maximum=2, days=1)
    cognition(s, "api_authorize", maximum=2, days=1, review=grant["review"])
    s.endpoint.responder = lambda *_: "想去哪里呀？"
    op = await submit(s, prompt)
    await completed(s, op)
    row = await call(s, "submit", operation=op, text=prompt)
    assert row["response"] == "想去哪里呀？"
    assert (await call(s, "conversation_status"))["memory_receipts"][op] == "queued"
    assert len(s.endpoint.requests) == posts + 3
    assert len(cognition(s, "status")["items"]) == 1
    assert not s.db.execute("SELECT 1 FROM memory_versions").fetchone()
    # A contradictory result is discarded in the background, never shown as speech.
    s.endpoint.responder = lambda *_: json.dumps(dict(schema=SCHEMA, kind="event", speaker="owner",
        evidence_id="source", quote=prompt, content="我已去旅游。", actor="owner", action="旅游",
        modality="planned", phase="completed"))
    s.delivery("presence", available=True, cognition_idle=True)
    driver = s.core.continuous
    driver.tick()
    assert driver.active
    await asyncio.wait_for(driver.task, 10)
    item, = cognition(s, "status")["items"]
    assert item["status"] == "invalid_output" and not item["candidate_id"], item
    assert len(s.endpoint.requests) == posts + 4
    assert (await call(s, "conversation_status"))["memory_receipts"][op] == "not_saved"
    assert not s.db.execute("SELECT 1 FROM memory_versions").fetchone()
    assert s.core.store.get(op)["turn_state"] == "completed"
    print("real enqueue receipt, idempotent replay, invalid plan discarded", flush=True)


async def reviewed_plan(s):
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    grant = cognition(s, "api_review", maximum=1, days=1)
    cognition(s, "api_authorize", maximum=1, days=1, review=grant["review"])
    text = "请记住，我明天打算去西湖旅游。"
    s.endpoint.responder = lambda *_: "西湖的风景很美呀。"
    remember = await submit(s, text)
    await completed(s, remember)
    s.endpoint.responder = lambda *_: json.dumps(dict(schema=SCHEMA, kind="event", speaker="owner",
        evidence_id="source", quote=text, content="我计划去西湖旅游。", actor="owner", action="去",
        object="西湖", modality="planned", phase="planned", time_quote="明天", precision="relative"))
    s.delivery("presence", available=True, cognition_idle=True)
    driver = s.core.continuous
    driver.tick()
    await asyncio.wait_for(driver.task, 10)
    item, = cognition(s, "status")["items"]
    assert item["status"] == "candidate", item
    assert not s.db.execute("SELECT 1 FROM memory_versions").fetchone()
    assert (await call(s, "conversation_status"))["memory_receipts"][remember] == "review"
    cid = item["candidate_id"]
    detail = (await call(s, "memory_inspect", candidate_id=cid))["typed"]
    assert detail["payload"]["precision"] == "day" and detail["payload"]["valid_at"] > 0
    review = dict(stamp=detail["stamp"], payload=detail["payload"], parents=[], people={})
    receipt = await call(s, "memory_review", target_id=cid, request_key=new_id(),
                         change=dict(action="accept", expected_version=1, typed=review))
    assert receipt["status"] == "accepted" and receipt["memory_version"] == 1
    assert (await call(s, "conversation_status"))["memory_receipts"][remember] == "saved"
    key = dict(memory_id=receipt["memory_id"], memory_version=1)
    grant = await call(s, "assisted_recall_review", **key)
    await call(s, "assisted_recall_set", **key, review=grant["review"], allow=True)
    op = new_id()
    s.core.config.selected_objects = {op: ("西湖",)}
    prompt = "我之前说的西湖呢？"
    s.endpoint.responder = lambda *_: "你计划去西湖，后来去成了吗？"
    # The explicit literal selector exercises the real index without an embedding download.
    with patch.dict(os.environ, AETHERIA_MEMORY_ONNX_DIR=str(s.core.config.state)):
        await call(s, "submit", operation=op, text=prompt)
        await completed(s, op)
    memory, = s.endpoint.archives[prompt]["memory"]
    from datetime import datetime
    day = datetime.fromtimestamp(detail["payload"]["valid_at"] / 1000).date().isoformat()
    weekday = "一二三四五六日"[datetime.fromisoformat(day).weekday()]
    from aetheria_m0.plan_calendar import local_clock
    stamp = s.core.store.context_for_turn(op)[1]["cognitive_manifest"]["generated_at"]
    assert s.endpoint.archives[prompt]["local_date"] == local_clock(stamp)
    assert memory == dict(type="summary", content=f"明天（{day} 周{weekday}） 我计划去西湖旅游。",
                          event=dict(actor="owner", phase="planned", follow_up=False)), memory
    print("review receipt and separately authorized plan recalled without local IDs", flush=True)


def check_dependencies():
    reviewers = {"fact_review", "sharing_review", "wording_review", "relation_review"}
    reviewers.update({"progress_event", "progress_dialogue", "narrative", "shared_scene", "visit"})
    loaded = {f"aetheria_m0.{name}" for name in reviewers}.intersection(sys.modules)
    assert not loaded, loaded


async def main(dsh):
    check_dependencies()
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        cfg["approved_scope"] = "previous"
        path = root / "live-route.json"
        path.write_text(json.dumps(cfg))
        assert read_route(root).state == "approval_required"
        cfg["approved_scope"] = read_route(root).grant
        path.write_text(json.dumps(cfg))
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}), patch(
                "m0.tests.typed_memory_integration.new_conversation", lambda store: new_conversation(store, "栖光")):
            async with boot(root, endpoint, dsh) as s:
                assert s.core.natural_chat and s.core.settings.status()["natural_chat_available"]
                preview = AvatarProjection(s.core, s.scope, 1)
                with patch.object(s.core.proactive, "desktop", SimpleNamespace(projection=preview)):
                    await streamed(s, "你叫什么？", "我是栖光。", "很高兴见到你。")
                    assert (await preview.snapshot())["turnExpression"] == "surprised"
                assert "<face:surprised>" not in "\n".join(s.db.iterdump())
                files = list(root.rglob("*.sse"))
                assert files and all(b"surprised" not in file.read_bytes() for file in files)
                prefix, = root.rglob("*.prefix.json")
                raw = prefix.read_bytes()
                assert "".join(json.loads(raw)["parts"]).startswith("<face:surprised>我是栖光。")
                proof = json.loads((prefix.parent / ("proof-" + prefix.name.split(".")[0] + ".json")).read_text())
                assert proof["files"]["prefix.json"] == dict(bytes=len(raw), sha256=sha256(raw).hexdigest())
                assert endpoint.archives["你叫什么？"]["identity"]["display_name"] == "栖光"
                await streamed(s, "比如我喜欢豆浆油条。", "早餐想吃豆浆油条呀。", "喜欢咸的还是甜的？")
                await streamed(s, "那我喜欢什么？", "你说过喜欢豆浆油条。", "今天也想吃吗？")
                assert "比如我喜欢豆浆油条。" in str(endpoint.archives["那我喜欢什么？"]["turns"])
                await streamed(s, "先聊两句", "慢慢来。", "不着急。", cancel=True)
                await s.wait(lambda: s.core.runtime_state == "ready" and not s.core.retire_session, renew=False)
                await controls(s)
                op = await submit(s, "tool:untrusted")
                await s.wait(lambda: s.core.store.get(op)["turn_state"] == "failed", renew=False)
                row = s.core.store.get(op)
                assert not row["response"] and row["effect_state"] != "succeeded"
                assert not endpoint.rosters["tool:untrusted"]
                print("unrequested tool had no effect or success receipt", flush=True)
                endpoint.responder = lambda *_: "<face:sad>\n： 下次接着聊。"
                with patch("aetheria_m0.core.settle_text", side_effect=asyncio.CancelledError):
                    op = await submit(s, "待会儿见")
                    await s.wait(s.core.runtime.done, renew=False)
                char = s.scope.character_id
            async with boot(root, endpoint, dsh, char) as reboot:
                row = reboot.core.store.get(op)
                assert row["turn_state"] == "completed" and row["response"] == "下次接着聊。", row
                assert endpoint.requested["待会儿见"] == 1
                assert "turnExpression" not in await AvatarProjection(reboot.core, s.scope, 2).snapshot()
                print("cold recovery preserved speech without a second POST", flush=True)
            with TemporaryDirectory() as other:
                root = Path(other).resolve()
                (root / "live-route.json").write_text(json.dumps(cfg))
                async with boot(root, endpoint, dsh) as s:
                    await reviewed_plan(s)
    check_dependencies()


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]).resolve()))
