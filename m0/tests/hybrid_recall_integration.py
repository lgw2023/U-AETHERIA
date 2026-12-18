"""Synthetic V3 Core, text worker, provider archives and stored witnesses."""

import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from aetheria_m0 import core, text_authority
from aetheria_m0.hybrid_recall import Recall
from aetheria_m0.identity import now_ms
from aetheria_m0.memory_embedding import Encoder
from m0.tests.hybrid_recall_benchmark import seed, setup, NEEDLE
from m0.tests.model_gateway_integration import completed, submit
from m0.tests.typed_memory_integration import boot, provider, route, Store

QUERY = "我去沙漠拍流星雨是在什么时候？"


def response(*_):
    return json.dumps(dict(schema="grounded_reply_v3", parts=[dict(kind="feeling", text="我有点好奇。")]))


async def scenario(dsh, encoder, stage, expire):
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        endpoint.responder = response
        store = Store(root / "core.sqlite")
        source = setup(store)
        store.close()
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh, source.character_id) as s:
                host = s.core
                binding = host.assisted.binding(s.scope, recall=True)[0]
                limit = now_ms() + (1600 if stage == "cold" and expire else 60000)
                parent_text = "下周交照片。"
                payload = dict(
                    kind="open_loop",
                    quote=parent_text,
                    content=parent_text,
                    holder="owner",
                    speaker="owner",
                    evidence_id="source",
                    modality="asserted",
                    loop_kind="owner_plan",
                    state="open",
                    commitment="交照片",
                    due_until=limit,
                    time_quote="下周",
                    precision="relative",
                )
                with s.db:
                    args = dict(binding=binding, recipient=host.effective_recipient)
                    parent = seed(host.store, source, 1, parent_text, payload=payload, **args)
                    mid = seed(
                        host.store,
                        source,
                        2,
                        NEEDLE,
                        reviewed_object="流星雨",
                        parents=[(parent, 1, "context")],
                        **args,
                    )
                host.hybrid_recall = Recall(os.environ["AETHERIA_MEMORY_ONNX_DIR"])
                host.hybrid_recall.worker.encoder = encoder
                original, settle = text_authority.handoff, core.settle_text
                changed = []

                def invalidate():
                    changed.append(True)
                    if expire:
                        host.store.cognitive.clock = lambda: limit
                    else:
                        with s.db:
                            s.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (parent,))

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

                gate = endpoint.hold(QUERY, before_text=True) if stage == "flight" else None
                with (
                    patch.object(text_authority, "handoff", handoff),
                    patch.object(core, "settle_text", intercept),
                ):
                    op = await submit(s, QUERY)
                    if gate:
                        try:
                            await s.wait(lambda: endpoint.requested[QUERY], renew=False)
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
                (ref,) = manifest["included_refs"]["memory"]
                assert (
                    ref["memory_id"] == mid
                    and ref["progress_sources"][0]["memory_id"] == parent
                    and "progress" not in ref
                )
                assert ref["valid_until"] == manifest["expires_at"] == limit
                assert text_authority.earliest_expiry(host.store, s.scope, meta, None) == limit
                if stage != "handoff":
                    archive = endpoint.archives[QUERY]
                    assert archive["memory"] == [dict(type="summary", content=NEEDLE)]
                    assert not any(k in str(archive) for k in (parent, mid, "progress_sources", "qualifiers"))
                else:
                    assert not endpoint.requests
                if stage == "history":
                    invalidate()
                    question = "今天呢？"
                    await completed(s, await submit(s, question))
                    archive = endpoint.archives[question]
                    assert not archive.get("memory")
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


async def reviewed(dsh, encoder, kind):
    """Real synthetic submission, extraction, review, explicit grant, restart and retrieval."""
    from m0.tests.typed_memory_integration import step, transitions, call
    from aetheria_m0.identity import new_id

    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                source = s.scope
                text, fields = next(transitions(kind, 0))
                mid, _ = await step(s, kind, text, fields, None, 0, None)
                key = dict(memory_id=mid, memory_version=1)
                grant = await call(s, "assisted_recall_review", **key)
                await call(s, "assisted_recall_set", **key, review=grant["review"], allow=True)
            async with boot(root, endpoint, dsh, source.character_id) as s:
                assert source.conversation_id != s.scope.conversation_id
                endpoint.responder = response
                s.core.hybrid_recall = Recall(os.environ["AETHERIA_MEMORY_ONNX_DIR"])
                s.core.hybrid_recall.worker.encoder = encoder
                op = new_id()
                s.core.config.selected_objects = {op: ("阿桐", "木刻")}
                query = "我和阿桐之前提过木刻的什么事？"
                await call(s, "submit", operation=op, text=query)
                await completed(s, op)
                assert endpoint.archives[query]["memory"] == [dict(type="summary", content=text)]
                manifest = s.core.store.context_for_turn(op)[1]["cognitive_manifest"]
                assert manifest["memory_versions"] == [dict(memory_id=mid, version=1)]
                assert len(endpoint.requests) == 3
                print(json.dumps(dict(stage="reviewed", kind=kind, posts=3, exact=True)), flush=True)


async def main(dsh):
    encoder = Encoder(os.environ["AETHERIA_MEMORY_ONNX_DIR"])
    for kind in ("event", "relation", "open_loop"):
        await reviewed(dsh, encoder, kind)
    for stage in ("history", "handoff", "flight", "settle", "cold"):
        for expiry in (False, True):
            await scenario(dsh, encoder, stage, expiry)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
