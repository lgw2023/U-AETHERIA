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
from aetheria_m0.identity import new_id, now_ms, Rejected
from m0.tests.model_gateway_integration import cognition
from m0.tests.test_memory import source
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


async def main(dsh):
    for kind in ("none", "invalid", "fact", *v3.KINDS):
        await scenario(dsh, kind)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
