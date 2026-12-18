"""Cold recovery of admitted greetings across real Core and Host process loss."""
import argparse
import asyncio
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile

from aetheria_m0.__main__ import request
from aetheria_m0.identity import new_id, now_ms
from aetheria_m0.proactive import STAGES
from aetheria_m0.proactive_generation import INSTRUCTION
from m0.tests.identity_integration import create
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider


async def run(root,dsh,endpoint):
    cfg = configure(root,endpoint)
    env = dict(os.environ, **{cfg["credential_ref"]:endpoint.key})
    surface = new_id()

    def force_due():
        # Schedule only between boots. A second writer during live service is drift.
        with (root/"core.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with closing(sqlite3.connect(root/"core.sqlite")) as db, db:
                due = now_ms() + 3500
                if due % 60000 >= 57000:
                    due += 3500
                assert db.execute("UPDATE proactive_settings SET next_due=?", (due,)).rowcount == 1

    async def worker_gone(pid):
        if env.get("AETHERIA_UNIFIED_GATEWAY") == "1":
            assert pid is None
        else:
            await gone(pid)

    def ledger():
        with closing(sqlite3.connect((root/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM proactive_attempts ORDER BY rowid")]

    async def pulse():
        return await request(root,"proactive_presence",**scope,surface_id=surface,available=True)

    async def wait(predicate, timeout=18):
        async with asyncio.timeout(timeout):
            while True:
                value = await pulse()
                if predicate(value):
                    return value
                await asyncio.sleep(.12)

    def respond(text,_):
        return '{"kind":"speak","text":"想聊聊吗？"}'
    endpoint.responder = respond
    (root/"proactive-runtime").mkdir(mode=0o700)
    with host(root,dsh,env):
        setup = await ready(root)
        card, scope = await create(root,"cold-role")
        owner = await request(root,"owner")
        target = dict(**scope,owner_id=owner["owner_id"])
        settings = await request(root,"proactive_status",**target)
        key = new_id()
        change = dict(enabled=True,frequency="hourly",quiet_start=None,quiet_end=None,content_mode="model",
                      authorization=dict(review=settings["model"]["review"],fields=[],max_calls=3),stamp=settings["stamp"])
        result = await request(root,"proactive_configure",**target,expected_version=1,request_key=key,change=change)
        await pulse()
        assert not endpoint.requests
        from aetheria_m0.service_settings import encode
        prompt = encode(dict(trigger="scheduled_check_in",display_name=card["display_name"],language="zh")).decode()
    await gone(setup["core_pid"])
    force_due()
    with host(root,dsh,env) as process:
        initial = await ready(root)
        gate = endpoint.hold(prompt,before_text=True)
        await wait(lambda _:len(endpoint.requests)==1)
        first = await request(root,"status")
        os.kill(first["core_pid"],signal.SIGKILL)
        recovered = await ready(root,lambda r:r["core_pid"] != first["core_pid"])
        await worker_gone(first["proactive_dsh_pid"])
        gate.set()
        assert process.pid == recovered["host_pid"] == initial["host_pid"]
        assert await request(root,"proactive_receipt",**target,request_key=key) == result
        assert ledger()[0]["generation"] == "unknown"
        assert not list((root/"proactive-runtime").iterdir())
    await gone(recovered["core_pid"])
    force_due()
    with host(root,dsh,env) as process:
        await ready(root)
        surface = new_id()
        await pulse()
        gate = endpoint.hold(prompt,before_text=True)
        await wait(lambda _:len(endpoint.requests)==2)
        second = await request(root,"status")
        process.kill()
        process.wait(timeout=8)
        await gone(second["core_pid"])
        await worker_gone(second["proactive_dsh_pid"])
        gate.set()
    force_due()
    with host(root,dsh,env) as next_host:
        recovered = await ready(root)
        assert recovered["host_pid"] == next_host.pid != first["host_pid"]
        status = await request(root,"proactive_status",**target)
        assert status["model"]["used"] == 2 and status["settings"]["grant_id"] == result["grant_id"]
        assert len(endpoint.requests)==2 and len(ledger())==2
        assert all(r["generation"] == "unknown" and r["sent_at"] is not None for r in ledger())
        surface = new_id()
        await pulse()
        current = await wait(lambda r:r.get("status") == "pending")
        eid = current["event_id"]
        competing = dict(**scope,surface_id="competitor")
        assert await request(root,"proactive_presence",**competing,available=True) == {}
        assert await request(root,"proactive_claim",**competing,event_id=eid) == {}
        claim = dict(**scope,surface_id=surface,event_id=eid)
        assert (await request(root,"proactive_claim",**claim))["message"] == "想聊聊吗？"
        assert await request(root,"proactive_claim",**claim) == {}
        ack = await request(root,"proactive_settle",**claim,action="displayed",stages=STAGES)
        assert (await request(root,"proactive_event",**claim))["displayed_at"] == ack["displayed_at"]
        await request(root,"proactive_retire",**scope,surface_id=surface)
        surface = new_id()
        assert not await pulse()
    await gone(recovered["core_pid"])
    force_due()
    with host(root,dsh,env):
        await ready(root)
        status = await request(root,"proactive_status",**target)
        assert status["model"]["used"] == 3
        await wait(lambda _: (now_ms() >= status["now"]+6500))
        assert len(endpoint.requests)==3 and len(ledger())==3
        assert [r["generation"] for r in ledger()] == ["unknown", "unknown", "speak"]
        assert all(r["sent_at"] is not None for r in ledger())
        assert len({r["event_id"] for r in ledger()})==len({r["attempt_id"] for r in ledger()})==3
        assert all(body["system"]==INSTRUCTION for body in endpoint.requests)
        return dict(attempts=ledger(),core_before=first["core_pid"],host_after=next_host.pid,
                    closed_sdks=[first["proactive_dsh_pid"],second["proactive_dsh_pid"]],ack=ack,
                    loopback_http=3,real_provider_http=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        report = asyncio.run(run(Path(tmp).resolve(),args.dsh.resolve(),endpoint))
        args.output.write_text(json.dumps(report,indent=2))
