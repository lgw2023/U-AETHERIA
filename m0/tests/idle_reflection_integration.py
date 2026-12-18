"""Synthetic owner review, idle lease and a single local Messages exchange."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from aetheria_m0.identity import new_id, Rejected
from m0.tests.assisted_persona_integration import CASES
from m0.tests.model_gateway_integration import cognition
from m0.tests.test_memory import source
from m0.tests.typed_memory_integration import boot, call, provider, route


async def scenario(dsh, stage):
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        cfg = route(root, endpoint)
        with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
            async with boot(root, endpoint, dsh) as s:
                store, driver = s.core.store, s.core.reflection
                cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
                field, one, two, value, scene = CASES[0]
                for topic, quote in (one, two):
                    sid = source(store, s.scope, new_id(), quote)
                    plan = await call(s, "observation_source", source_event_id=sid)
                    recorded = await call(s, "observation_record", source_event_id=sid, confirmed=True,
                                          review=plan["review"], start=0, end=len(quote),
                                          topic="observation."+field+"."+topic)
                    store.memory.review(s.scope.character_id, recorded["candidate_id"], new_id(),
                                        dict(action="accept", expected_version=1))
                growth = cognition(s, "growth", field_id=field)
                selection = [{k:r[k] for k in ("memory_id","memory_version","evidence_id")}
                             for r in growth["items"]]
                key = new_id()
                req = dict(field_id=field, selection=selection, renderer_pid=os.getpid(), request_key=key)
                s.delivery("presence", available=True, cognition_idle=False)
                plan = await call(s, "reflection_preview", **req)
                try:
                    await call(s, "reflection_defer", **req, preview=plan["preview"])
                except Rejected as exc:
                    assert str(exc) == "authorization_changed"
                else:
                    raise AssertionError("missing independent grant")
                await call(s, "reflection_authorize", **req, review=plan["review"], max_calls=1)
                plan = await call(s, "reflection_preview", **req)
                req["preview"] = plan["preview"]
                now = s.core.continuous.clock()
                s.core.continuous.clock = lambda: now
                saved = await call(s, "reflection_defer", **req)
                stamp = store.db.execute("SELECT admitted_at,expires_at FROM reflection_attempts WHERE request_key=?",
                                         (key,)).fetchone()
                assert tuple(stamp) == (now, now + 15 * 60_000)
                assert saved["status"] == "waiting_idle" and saved == await call(s, "reflection_defer", **req)
                s.core.continuous.tick()
                assert not driver.active and not endpoint.requests
                obj = dict(kind="suggestion", field=field, value=value, scene=scene,
                           reason="两次均有观察。", evidence=[1,2])
                endpoint.responder = lambda *_: json.dumps(obj, ensure_ascii=False)
                gate = endpoint.hold(plan["text"], before_text=True) if stage == "flight" else None
                if stage == "cancel":
                    await call(s, "reflection_cancel", request_key=key)
                    assert driver.idle_key is driver.idle_surface is None
                elif stage == "reboot":
                    driver.recover()
                elif stage == "forget":
                    store.memory.review(s.scope.character_id, selection[0]["memory_id"], new_id(),
                                        dict(action="forget", expected_version=1))
                s.delivery("presence", available=True, cognition_idle=True)
                s.core.continuous.tick()
                if gate:
                    try:
                        await s.wait(lambda: endpoint.requested[plan["text"]], renew=False)
                        await call(s, "reflection_disable")
                        assert driver.idle_key is driver.idle_surface is None
                        assert driver.task.cancelling() or driver.task.cancelled()
                    finally:
                        gate.set()
                if driver.task:
                    if gate:
                        await asyncio.wait_for(asyncio.gather(driver.task, return_exceptions=True), 8)
                        assert driver.task.cancelled() and driver.active is None
                    else:
                        await asyncio.wait_for(driver.task, 8)
                receipt = await call(s, "reflection_receipt", request_key=key)
                items = (await call(s, "reflection_inbox", before=2**63-1))["items"]
                assert len(endpoint.requests) == int(stage in ("ok", "flight")), receipt
                assert store.persona.current(s.scope[:2]) == 1
                if stage == "ok":
                    assert receipt["status"] == "candidate" and items[0]["id"] == receipt["candidate_id"]
                    assert not any(r["evidence_id"] in str(items) for r in selection)
                    assert endpoint.requests[0]["output_config"] == {"effort":"low"}
                    store.memory.review(s.scope.character_id, selection[0]["memory_id"], new_id(),
                                        dict(action="forget", expected_version=1))
                    assert not (await call(s, "reflection_inbox", before=2**63-1))["items"]
                else:
                    assert not items and not receipt["candidate_id"]
                print(stage, receipt["status"], "posts", len(endpoint.requests), flush=True)


async def main(dsh):
    for stage in ("ok", "cancel", "reboot", "forget", "flight"):
        await scenario(dsh, stage)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
