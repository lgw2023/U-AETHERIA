"""Named V3 Core and the local provider. No external calls or persisted credentials."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aetheria_m0 import core, text_authority
from aetheria_m0.live import STYLE_CATEGORY, read_route
from aetheria_m0.identity import now_ms
from m0.tests.hybrid_recall_integration import response, submit, completed, route, boot, provider
from m0.tests.test_social_companion import DailyTests, approved
from m0.tests.test_identity_conversation import new_conversation
from aetheria_m0.store import Store
from contextlib import closing


def style_route(root, endpoint):
    cfg = route(root, endpoint)
    cfg["data_categories"] = [*cfg["data_categories"], STYLE_CATEGORY]
    path = root / "live-route.json"
    path.write_text(json.dumps(cfg))
    assert read_route(root).state == "approval_required"
    cfg["approved_scope"] = read_route(root).grant
    path.write_text(json.dumps(cfg))
    return cfg


async def scenario(dsh, stage, expire):
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = style_route(root, endpoint)
        endpoint.responder = response
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key, "AETHERIA_EMOTION_PROJECTION": "1"}):
            with closing(Store(root / "core.sqlite")) as store:
                _, source = new_conversation(store)
                daily = DailyTests()
                daily.store = store
                daily.binding = dict(owner_id=source.owner_id, character_id=source.character_id)
                mid = approved(store, source, ["我们一起完成了阅读计划"])
                cid = daily.evaluate("emotion", mid)["candidate_id"]
                daily.apply("emotion", "accept", 0, candidate_id=cid)
                daily.apply("emotion", "use", 0, enabled=True)
                limit = now_ms() + (1800 if stage == "cold" and expire else 60000)
                with store.db:
                    store.db.execute("UPDATE memory_versions SET valid_until=? WHERE memory_id=?", (limit, mid))
            async with boot(root, endpoint, dsh, source.character_id) as s:
                host = s.core
                daily.store = host.store
                original, settle = text_authority.handoff, core.settle_text
                changed = []
                query = "Hello"

                def invalidate():
                    changed.append(True)
                    if expire:
                        host.store.cognitive.clock = lambda: limit
                    else:
                        daily.apply("emotion", "use", 1, enabled=False)

                async def handoff(*args):
                    if stage == "handoff":
                        invalidate()
                    await original(*args)

                def intercept(*args):
                    if stage == "settle":
                        invalidate()
                    if stage == "cold":
                        invalidate()
                        raise asyncio.CancelledError
                    return settle(*args)

                gate = endpoint.hold(query, before_text=True) if stage == "flight" else None
                with (
                    patch.object(text_authority, "handoff", handoff),
                    patch.object(core, "settle_text", intercept),
                ):
                    op = await submit(s, query)
                    if gate:
                        try:
                            await s.wait(lambda: endpoint.requested[query], renew=False)
                            invalidate()
                            host.wake.set()
                            await s.wait(lambda: host.store.get(op)["turn_state"] == "failed", renew=False)
                        finally:
                            gate.set()
                    elif stage == "cold":
                        await s.wait(host.runtime.done, renew=False)
                    elif stage == "history":
                        await completed(s, op)
                    else:
                        await s.wait(lambda: host.store.get(op)["turn_state"] == "failed", renew=False)
                meta = host.store.context_for_turn(op)[1]
                manifest = meta["cognitive_manifest"]
                (ref,) = manifest["included_refs"]["emotion"]
                assert ref["candidate_id"] == cid
                assert ref["valid_until"] == manifest["expires_at"] == limit
                assert text_authority.earliest_expiry(host.store, s.scope, meta, None) == limit
                if stage != "handoff":
                    archive = endpoint.archives[query]
                    assert archive["CURRENT_EMOTION_STYLE"]["state"] == "engaged"
                    assert not any(k in str(archive) for k in (cid, mid, "evidence_refs", "阅读计划"))
                else:
                    assert not endpoint.requests
                if stage == "history":
                    invalidate()
                    question = "今天呢？"
                    await completed(s, await submit(s, question))
                    archive = endpoint.archives[question]
                    assert not archive.get("CURRENT_EMOTION_STYLE")
                    assert not any(e["role"] == "assistant" for t in archive["turns"] for e in t["entries"])
                elif stage != "cold":
                    assert not host.store.get(op)["response"]
                assert changed
            if stage == "cold":
                if expire:
                    await asyncio.sleep(max(0, (limit - now_ms() + 30) / 1000))
                async with boot(root, endpoint, dsh, source.character_id) as reboot:
                    row = reboot.core.store.get(op)
                    assert row["turn_state"] == "failed" and not row["response"], row["turn_state"]
            assert len(endpoint.requests) == (0 if stage == "handoff" else 2 if stage == "history" else 1)
            print(
                json.dumps(dict(stage=stage, expiry=expire, posts=len(endpoint.requests), recovery_posts=0)),
                flush=True,
            )


async def main(dsh):
    for stage in ("history", "handoff", "flight", "settle", "cold"):
        for expiry in (False, True):
            await scenario(dsh, stage, expiry)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
