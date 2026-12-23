"""Exercise local Messages transport and revocation races under both A12 scopes."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.live import COMBINED_CATEGORIES, PERSONA_CATEGORIES, read_route
from m0.tests.cognitive_integration import cold_forget, discarded
from m0.tests.identity_integration import create, expect_rejected, history, seeing_delta, send, state
from m0.tests.integration import ready
from m0.tests.live_integration import configure, host, run as route_recovery
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory, review_fault_environment


async def exercise(root, dsh, endpoint, categories, mutation, cold):
    cfg = configure(root, endpoint, calls=20, categories=categories, model="deepseek-flash")
    endpoint.key = uuid4().hex
    endpoint.responder = lambda text, archive: "快照答复 迟到终态"
    env = {**os.environ, cfg["credential_ref"]: endpoint.key}
    if cold:
        env.update(review_fault_environment(root/"fault", "memory_review", "revoke-source"))
    with host(root, dsh, env):
        await ready(root)
        card, first = await create(root, "试验角色")
        char = {"character_id": card["character_id"]}
        await request(root, "persona_control", **char, request_key="manual", change=dict(
            action="edit", field_id="interest", value=dict(value="园艺", scene="午后"), expected_persona_version=1))
        mid = await approved_memory(root, first, "observe", "我们完成了散步", count=2)
        await approved_memory(root, first, "workday", "我的工作日是周一")
        candidate = await request(root, "persona_evaluate", **char, memory_id=mid, memory_version=1,
                                  allow=True, permission_version=1, expected_persona_version=2)
        await request(root, "persona_control", **char, request_key="accept-growth", change=dict(
            action="accept", candidate_id=candidate["candidate_id"], expected_candidate_version=1, expected_persona_version=2))
        second = {**char, "conversation_id": (await request(root, "conversation_create", **char))["conversation_id"]}
        text = "我的工作日是哪一天"
        gate = endpoint.hold(text)
        try:
            await send(root, second, "v3", text)
            await seeing_delta(root, second, "v3")
            await request(root, "persona_control", **char, request_key="manual-update", change=dict(
                action="edit", field_id="interest", value=dict(value="烹饪", scene="午后"), expected_persona_version=3))
        finally:
            gate.set()
        old = await state(root, second, "v3", "completed")
        assert old["response"] == "快照答复 迟到终态"
        bound = dict(operation="v3", turn_id=old["turn_id"])
        before = await request(root, "turn_persona_context", **second, **bound)
        assert before["version"] == 3 and before["items"][0]["value"] == "园艺"
        assert [f["field"] for f in endpoint.archives[text]["persona"]] == ["interest", "habit"]
        assert ("memory" in endpoint.archives[text]) == (categories == COMBINED_CATEGORIES)
        await expect_rejected(root, "not_found", "turn_persona_context", **first, **bound)

        change = dict(action=mutation, expected_version=1)
        if mutation == "correct":
            change["content"] = "共同完成：读书计划"
        async def revoke():
            return await request(root, "memory_review", **char, target_id=mid, request_key="revoke-source", change=change)

        if cold:
            with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
                config = SimpleNamespace(node=Path(shutil.which("node")), dsh=dsh, live=read_route(root))
                terminal = await cold_forget(root, endpoint, config, second, revoke, expected_reply=old["response"],
                                             invalidation="persona_evidence_invalidated")
                assert terminal == ["unknown", "failed"]
        else:
            held = endpoint.hold("在途工作日")
            try:
                await send(root, second, "held", "在途工作日")
                await seeing_delta(root, second, "held")
                op = await request(root, "get", **second, operation="held")
                keys = dict(operation="held", turn_id=op["turn_id"])
                assert (await request(root, "stream_prefix", **second, **keys))["prefix"]["text"] == "快照答复"
                await revoke()
                assert (await request(root, "stream_prefix", **second, **keys))["prefix"] is None
            finally:
                held.set()
            await discarded(root, second, "held", "persona_evidence_invalidated")
            assert endpoint.requested["在途工作日"] == 1

        await ready(root)
        view = await request(root, "turn_persona_context", **second, **bound)
        assert view["items"][0] == before["items"][0] and view["items"][1] == dict(field="habit", status="invalid")
        assert view["version"] == 3
        await send(root, second, "after", "最新工作日")
        await state(root, second, "after", "completed")
        doc = endpoint.archives["最新工作日"]
        assert doc["persona"] == [dict(field="interest", value="烹饪", scene="午后")]
        assert (await request(root, "persona_get", **char))["version"] == 4
        assert "快照答复" not in json.dumps(doc["turns"], ensure_ascii=False)
        assert old["response"] in [r["content"] for r in await history(root, second)]
        assert (await request(root, "get", **second, operation="v3"))["turn_state"] == "completed"


async def main(dsh):
    with tempfile.TemporaryDirectory(prefix="a12-recovery-", dir="/tmp") as tmp, provider() as endpoint:
        await route_recovery(Path(tmp), dsh, endpoint, PERSONA_CATEGORIES)
        print("PASS persona route cancellation, recovery, service failures, recipient change and durable quota", flush=True)
    for categories in (PERSONA_CATEGORIES, COMBINED_CATEGORIES):
        for mutation in ("correct", "forget"):
            for cold in (False, True):
                with tempfile.TemporaryDirectory(prefix="a12-m-", dir="/tmp") as tmp, provider() as endpoint:
                    await exercise(Path(tmp), dsh, endpoint, categories, mutation, cold)
                    print(f"PASS {categories[-2:]} {mutation} cold={cold} local_requests={len(endpoint.requests)}", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", type=Path, required=True)
    asyncio.run(main(cli.parse_args().dsh.resolve()))
