"""Capture actual Host → Core → DSH → loopback requests and their bound turn evidence."""
import argparse
import asyncio
from contextlib import closing
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from aetheria_m0.__main__ import request
from aetheria_m0.identity import new_id
from m0.tests.identity_integration import send, state
from m0.tests.integration import ready
from m0.tests.live_integration import host
from m0.tests.memory_relevance_fixture import FIXTURE_KEY, seed
from m0.tests.provider import provider

BUDGET_QUERY = "说说我的饮品、主食、阅读和交流偏好。"

# Exercise the repaired phenomena with six eligible facts. Expected versions
# come from the pre-existing regression cases; the product never reads them.
SEMANTIC_CASES = {
    case["query"]: case["expected"]
    for case in json.loads(Path(__file__).with_name("memory_relevance_cases.json").read_text())["cases"]
    if case["id"] in {"Q070", "Q078", "Q092", "Q093", "Q095", "Q097", "Q099", "Q113", "Q125"}
}

QUERIES = {
    "unapproved": [("owner", "红茶")],
    "four": [("owner", "你还记得我喜欢喝什么吗？"), ("owner", "午后想来杯提神的饮料，你有什么推荐？"),
             ("owner", "有什么推荐？"), ("owner", "我喜欢读哪类小说？"), ("peer", "红茶"),
             ("owner", "我想给孩子点杯饮料。"), ("owner", BUDGET_QUERY)],
    "six": [("owner", question) for question in SEMANTIC_CASES],
    "corrected_local": [("owner", "绿茶")],
    "corrected": [("owner", "现在我喜欢喝什么茶？")],
    "revoked": [("owner", "绿茶")],
    "forgotten": [("owner", "还记得我爱喝什么吗？")],
}


async def capture(root, dsh, endpoint, output, *, app=None, verify=False):
    await seed(root, dsh, endpoint)
    index = json.loads((root/"index.json").read_text())
    env = {**os.environ, "AETHERIA_TRIAL_KEY": FIXTURE_KEY}
    endpoint.responder = lambda *_: "回环合成回执"
    with output.open("x") as stream:
        for checkpoint, queries in QUERIES.items():
            # Only this fresh temporary sandbox is reused. Close Host before each restore.
            assert not (root/"core.sqlite-wal").exists()
            shutil.copyfile(root/(checkpoint+".sqlite"), root/"core.sqlite")
            with host(root, dsh, env):
                await ready(root)
                for target, query in queries:
                    scope = {k:v for k,v in index["scopes"][target].items() if k != "owner_id"}
                    # A fresh conversation keeps a previous query out of the next archive.
                    new = await request(root, "conversation_create", character_id=scope["character_id"])
                    scope["conversation_id"] = new["conversation_id"]
                    if query == BUDGET_QUERY:
                        # The real byte estimator escapes < and &. A legal synthetic long profile
                        # leaves room for only some of the four relevant, permitted units.
                        await request(root, "character_edit", character_id=scope["character_id"], expected_version=1,
                                      profile={"display_name":"&"*50, "description":"<"*1180})
                    before = len(endpoint.requests)
                    native = None
                    if app:
                        from memory_relevance_acceptance import native_turn
                        turn, native = await asyncio.to_thread(native_turn, app, root,
                            index["scopes"][target]["owner_id"], scope, query, endpoint)
                        operation = native["selected_turn"]["operation"]
                    else:
                        operation = new_id()
                        await send(root, scope, operation, query)
                        turn = await state(root, scope, operation, "completed")
                    assert len(endpoint.requests) == before+1 and not endpoint.discovery_requests
                    post = endpoint.requests[-1]
                    archive = endpoint.archives[query]
                    basis = await request(root, "turn_memory_context", **scope, operation=operation, turn_id=turn["turn_id"])
                    with closing(sqlite3.connect((root/"core.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
                        metadata, = db.execute("""
                            SELECT b.metadata FROM conversation_turns t JOIN context_builds b ON b.session=t.context_session
                            WHERE (t.operation,t.id,t.character_id,t.conversation_id)=(?,?,?,?)
                        """, (operation,turn["turn_id"],scope["character_id"],scope["conversation_id"])).fetchone()
                        manifest = json.loads(metadata)["cognitive_manifest"]
                        versions = manifest["memory_versions"]
                        assert versions == [{k:i[k] for k in ("memory_id","version")} for i in basis["items"]]
                        content = [dict(zip(("type","content"), db.execute("""
                            SELECT i.memory_type,v.content FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
                            WHERE (i.id,v.version)=(?,?)
                        """, (i["memory_id"],i["version"])).fetchone())) for i in versions]
                    assert content == archive.get("memory", [])
                    if native:
                        displayed = re.findall(r"^(事实|摘要) · v(\d+) · 当前有效\n([^\n]+)$",
                                               native["basis"], re.MULTILINE)
                        labels = {"fact": "事实", "summary": "摘要"}
                        assert displayed == [(labels[item["type"]], str(ref["version"]), item["content"])
                                             for item, ref in zip(content, versions, strict=True)]
                    refs = manifest["included_refs"].get("memory", [])
                    assert [hashlib.sha256(i["content"].encode()).hexdigest() for i in content] == [
                        r["content_sha256"] for r in refs]
                    assert not any(i["memory_id"] in json.dumps(post) for i in versions)
                    assert all(set(i)=={"type","content"} for i in content)
                    if verify and checkpoint == "six":
                        wanted = {(index["items"][name], int(version)) for label in SEMANTIC_CASES[query]
                                  for name, version in [label.split(":")]}
                        received = [(v["memory_id"], v["version"]) for v in versions]
                        assert len(received) == len(wanted) and set(received) == wanted, (query, received, wanted)
                    elif verify and query != BUDGET_QUERY:
                        expected = {"你还记得我喜欢喝什么吗？":("tea",1),
                                    "午后想来杯提神的饮料，你有什么推荐？":("tea",1),
                                    "我喜欢读哪类小说？":("novel",1), "现在我喜欢喝什么茶？":("tea",2)}.get(query)
                        want = [dict(memory_id=index["items"][expected[0]], version=expected[1])] if expected else []
                        assert versions == want, (checkpoint, query, versions, want)
                    if query == BUDGET_QUERY:
                        assert manifest["blocks"]["memory"]["excluded_reasons"].get("byte_budget",0) > 0, manifest["blocks"]
                        assert 0 < len(content) < 4
                    record = dict(checkpoint=checkpoint, role=target, query=query, operation=operation,
                                  post=post, memory=content, manifest=manifest, turn_memory_context=basis, native=native)
                    print(json.dumps(record, ensure_ascii=False), file=stream, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("output", type=Path)
    parser.add_argument("--app", type=Path, help="Signed instrumentation .app for selected-turn UI checks")
    parser.add_argument("--verify", action="store_true", help="Require the A28 version oracle for the loopback cases")
    args = parser.parse_args()
    with TemporaryDirectory(dir="/tmp", prefix="a28-") as temp, provider() as endpoint:
        asyncio.run(capture(Path(temp).resolve()/"s", args.dsh.resolve(), endpoint, args.output, app=args.app, verify=args.verify))
