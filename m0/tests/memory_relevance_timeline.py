"""One uninterrupted Store timeline, actual chat POSTs, then a cold Host restart."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from aetheria_m0.__main__ import request
from aetheria_m0.identity import new_id
from m0.tests.cognitive_integration import conversation
from m0.tests.identity_integration import send, state
from m0.tests.integration import ready
from m0.tests.live_integration import host
from m0.tests.memory_relevance_fixture import FIXTURE_KEY, seed
from m0.tests.provider import provider


async def run(root, dsh, endpoint):
    fixture = await seed(root, dsh, endpoint, facts_only=True)
    binding = fixture["scopes"]["owner"]
    mid = fixture["items"]["tea"]
    env = {**os.environ, "AETHERIA_TRIAL_KEY": FIXTURE_KEY}
    endpoint.responder = lambda *_: "回环合成回执"
    rows = []

    async def turn(subject, query, version=None):
        scope = await conversation(root, fixture["scopes"][subject])
        op = new_id()
        count = len(endpoint.requests)
        await send(root, scope, op, query)
        actual = await state(root, scope, op, "completed")
        basis = await request(root, "turn_memory_context", **scope, operation=op, turn_id=actual["turn_id"])
        refs = [(r["memory_id"], r["version"]) for r in basis["items"]]
        assert refs == ([(mid, version)] if version else [])
        content = {1: "我喜欢喝红茶", 2: "我现在喜欢喝绿茶"}
        memory = endpoint.archives[query].get("memory", [])
        assert memory == ([dict(type="fact", content=content[version])] if version else [])
        assert len(endpoint.requests) == count + 1
        rows.append(dict(scope=scope, operation=op, turn=actual["turn_id"], query=query,
                         refs=refs, memory=memory, post=endpoint.requests[-1]))

    async def review(action, version, **extra):
        return await request(root, "memory_review", character_id=binding["character_id"],
                             target_id=mid, request_key=new_id(),
                             change=dict(action=action, expected_version=version, **extra))

    async def allow(enabled):
        fields = dict(**binding, memory_id=mid, memory_version=2)
        receipt = await request(root, "assisted_recall_review", **fields)
        await request(root, "assisted_recall_set", **fields, review=receipt["review"], allow=enabled)

    query = "午后想来杯饮料，你有什么推荐？"
    with host(root, dsh, env):
        await ready(root)
        await turn("owner", query, 1)
        await turn("peer", "红茶")
        await review("correct", 1, content="我现在喜欢喝绿茶")
        await turn("owner", query)
        await allow(True)
        await turn("owner", query, 2)
        await allow(False)
        await turn("owner", query)
        await allow(True)
        await review("forget", 2)
        await turn("owner", query)
    with host(root, dsh, env):
        await ready(root)
        await turn("owner", query)
    assert not endpoint.discovery_requests
    assert len({r["scope"]["conversation_id"] for r in rows}) == len(rows)
    return dict(extractions=6, turns=rows, cold_final=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(dir="/tmp", prefix="a28-") as folder, provider() as endpoint:
        result = asyncio.run(run(Path(folder).resolve()/"s", args.dsh.resolve(), endpoint))
    with args.output.open("x") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
