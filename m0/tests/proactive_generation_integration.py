"""Deterministic scheduled opportunities against the pinned SDK and an isolated Messages receiver."""
import argparse
import asyncio
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.identity import now_ms
from aetheria_m0.live import read_route
from aetheria_m0.proactive_generation import INSTRUCTION
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import provider


async def run(root, dsh, endpoint):
    config = SimpleNamespace(state=root, node=shutil.which("node"), dsh=dsh.resolve(), adapter="live",
                             provider_port=None, fixture_faults=False, persona_context=False, social_context=False)
    with closing(Store(root / "core.sqlite")) as store:
        char = store.identity.create({"display_name":"A22-name", "description":"NEVER-profile"})
        cid = char["character_id"]
        scope = store.conversations.scope(cid, store.conversations.create(cid)["conversation_id"])
        core = Core(config, store)
        core.settings.boot()
        try:
            await asyncio.wait_for(core.runtime_started.wait(), 20)
            assert core.runtime_state == "ready"
            policy = core.proactive
            # Drive exactly one A21 opportunity at a time without sleeping through an hour.
            policy.frequencies = {"hourly":1}
            basic = dict(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
            status = policy.status(scope)
            change = {**basic, "stamp":status["stamp"], "content_mode":"model",
                      "authorization":{"review":status["model"]["review"], "fields":[], "max_calls":4}}
            saved = policy.configure(scope, {"request_key":"enable","expected_version":1,"change":change})
            assert saved["content_mode"] == "model" and not endpoint.requests
            endpoint.responder = lambda text, _: responses[len(endpoint.requests)-1]
            responses = ['{"kind":"speak","text":"想聊一会儿吗？"}', '{"kind":"silent"}', 'invalid', json.dumps({'kind':'speak','text':'x'*121})]
            due = []
            for i in range(5):
                def presence():
                    return policy.delivery("proactive_presence", scope, {"surface_id":"pet","available":True})
                presence()
                # The controllable clock changes the cooling interval only; leases use real monotonic time.
                with store.db:
                    store.db.execute("UPDATE proactive_settings SET next_due=?", (now_ms(),))
                policy.tick()
                core.generation_driver.launch()
                task = core.generation_driver.task
                if task:
                    while not task.done():
                        await asyncio.sleep(.1)
                        presence()
                    await task
                row = store.db.execute("SELECT * FROM proactive_events ORDER BY rowid DESC LIMIT 1").fetchone()
                due.append(dict(row))
                if i == 0:
                    assert row["message"] == "想聊一会儿吗？", (dict(row),len(endpoint.requests))
                    with store.db:
                        policy.end(row, now_ms(), "closed", "user")
            assert [row["outcome"] for row in due] == [None,"silent","invalid_output","invalid_output","budget_exhausted"]
            attempts = [dict(r) for r in store.db.execute("SELECT * FROM proactive_attempts")]
            assert len(endpoint.requests) == len(attempts) == 4 and not endpoint.discovery_requests
            for attempt, body in zip(attempts, endpoint.requests):
                assert set(body) == {"model","stream","system","messages","max_tokens"}
                message, = body["messages"]
                block, = message["content"]
                assert body["system"] == INSTRUCTION and body["max_tokens"] == min(128,core.live.public["max_output_tokens"])
                assert json.loads(block["text"]) == {"trigger":"scheduled_check_in","display_name":"A22-name","language":"zh"}
                assert sha256((body["system"]+"\0"+block["text"]).encode()).hexdigest() == attempt["input_hash"]
            assert not store.db.execute("SELECT 1 FROM operations UNION ALL SELECT 1 FROM live_admissions").fetchone()
            return dict(events=due, attempts=attempts, bodies=endpoint.requests, ordinary=0, real_provider_http=0)
        finally:
            await core.generation_driver.stop()
            core.runtime.cancel()
            await asyncio.gather(core.runtime, return_exceptions=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--service-output-limit",type=int,choices=range(1,2049),metavar="TOKENS",default=128)
    args = parser.parse_args()
    with TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp)
        cfg = configure(root, endpoint, calls=1)
        path = root / "live-route.json"
        cfg["max_output_tokens"] = args.service_output_limit
        path.write_text(json.dumps(cfg))
        cfg["approved_scope"] = read_route(root).grant
        path.write_text(json.dumps(cfg))
        with patch.dict(os.environ, {cfg["credential_ref"]:endpoint.key}):
            report = asyncio.run(run(root, args.dsh, endpoint))
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2))
