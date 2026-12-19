"""Opt-in live regression. Uses synthetic inputs and an isolated temporary ledger only."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from aetheria_m0.assisted_memory import AssistedMemory
from aetheria_m0.continuous_memory import INTERVAL
from aetheria_m0.identity import new_id, now_ms, Rejected
from aetheria_m0.live import read_route, MEMORY_CATEGORIES
from aetheria_m0.memory_extraction_v3 import parse
from aetheria_m0.schema_v2 import NATURAL_CHAT
from m0.tests import typed_memory_integration as tests
from m0.tests.model_gateway_integration import submit, completed, cognition
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.typed_memory_integration import call

inputs = ["我一直喜欢吃豆浆油条。", "我朋友小林一直喜欢喝咖啡。", "我明天打算去西湖旅游。"]
original = AssistedMemory.parse_result


def observed(driver, raw, plan):
    print("extraction output", raw, flush=True)
    try:
        return original(driver, raw, plan)
    except Rejected:
        try:
            parse(raw, plan["text"])
        except Rejected:
            print("invalid before literal check")
        else:
            print("literal mismatch")
        raise


async def main(dsh):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        cfg = dict(version=2, service="Synthetic chat", endpoint="https://api.deepseek.com/anthropic",
                   model="deepseek-flash", provider="deepseek-official", credential_ref="AETHERIA_TRIAL_KEY",
                   data_categories=MEMORY_CATEGORIES, max_calls=12, max_output_tokens=8192, enabled=True,
                   approved_scope="", thinking_effort="low", role_schema="semantic_roles_v1", reply_schema=NATURAL_CHAT)
        file = root/"live-route.json"
        file.write_text(json.dumps(cfg))
        cfg["approved_scope"] = read_route(root).grant
        file.write_text(json.dumps(cfg))
        with patch.object(
                tests, 'new_conversation', lambda store: new_conversation(store, '栖光')), patch.object(
                AssistedMemory, "parse_result", observed):
            async with tests.boot(root, None, dsh) as s:
                driver = s.core.continuous
                now = (now_ms() // 60000 + 1) * 60000 + 1000
                driver.clock = s.core.store.cognition_clock = lambda: now
                cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
                grant = cognition(s, "api_review", maximum=len(inputs), days=1)
                cognition(s, "api_authorize", maximum=len(inputs), days=1, review=grant["review"])
                for text, expected in zip(inputs, ("豆浆油条", "咖啡", "西湖")):
                    op = await submit(s, text)
                    await completed(s, op)
                    print(text, s.core.store.get(op)["response"])
                    s.delivery("presence", available=True, cognition_idle=True)
                    driver.tick()
                    assert driver.active, cognition(s, "status")["items"]
                    while not driver.task.done():
                        await asyncio.wait({driver.task}, timeout=1)
                        s.delivery("presence", available=True, cognition_idle=True)
                    await driver.task
                    s.delivery("retire")
                    now += INTERVAL
                    item = cognition(s, "status")["items"][0]
                    print("extraction", item["status"], item.get("model_kind"))
                    cid = item["candidate_id"]
                    assert cid and item["sent_at"]
                    detail = await call(s, "memory_inspect", candidate_id=cid)
                    assert expected in detail["content"] and not detail["conflicts"] and not detail["blocks"]
                    change = dict(action="accept", expected_version=1)
                    if detail.get("typed"):
                        typed = detail["typed"]
                        payload = typed["payload"]
                        people = {v["external_id"]:"new" for v in payload.values() if isinstance(v,dict)}
                        if "小林" in text:
                            assert people and payload["actor"]["mention"] == "小林"
                        else:
                            assert payload["actor"] == "owner" and payload["phase"] == "planned"
                        change["typed"] = dict(stamp=typed["stamp"], payload=payload, parents=[], people=people)
                    else:
                        assert expected == "豆浆油条"
                    receipt = await call(s, "memory_review", target_id=cid, request_key=new_id(), change=change)
                    assert receipt["status"] == "accepted"
                    key = dict(memory_id=receipt["memory_id"], memory_version=receipt["memory_version"])
                    grant = await call(s, "assisted_recall_review", **key)
                    await call(s, "assisted_recall_set", **key, review=grant["review"], allow=True)
                char = s.scope.character_id
            for prompt, expected in [("我一直喜欢吃什么？", "豆浆油条"), ("我的朋友小林喜欢喝什么？", "咖啡"),
                                     ("我明天打算去哪里旅游？", "西湖")]:
                async with tests.boot(root, None, dsh, char) as s:
                    build = s.core.store.cognitive.build_live_memory
                    seen = []

                    def capture(*args, **kwargs):
                        snap = build(*args, **kwargs)
                        assert not snap.document["turns"]
                        seen.append(snap.document.get("memory"))
                        print("blank", seen[-1])
                        return snap
                    with patch.object(s.core.store.cognitive, "build_live_memory", capture):
                        op = await submit(s, prompt)
                        await completed(s, op)
                        reply = s.core.store.get(op)["response"]
                        print(prompt, reply)
                        assert seen and all(items and len(items) == 1 and expected in items[0]["content"]
                                            for items in seen)
                        assert expected in reply


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dsh", type=Path)
    parser.add_argument("--send-synthetic", action="store_true", required=True)
    args = parser.parse_args()
    if not os.getenv("AETHERIA_TRIAL_KEY") or not os.getenv("AETHERIA_MEMORY_ONNX_DIR"):
        parser.error("Set the trial credential and local ONNX directory first")
    asyncio.run(main(args.dsh.resolve()))
