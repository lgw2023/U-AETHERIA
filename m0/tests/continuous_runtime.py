"""Measure independent live scheduling or cold reconciliation at the private Host socket."""
import argparse
import asyncio
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
import time

from aetheria_m0.__main__ import request
from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.identity import new_id
from m0.tests.identity_integration import create, send, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider


async def measure(root,dsh,endpoint,mode):
    route=configure(root,endpoint)
    env={**os.environ,route["credential_ref"]:endpoint.key}
    texts=["我喜欢喝绿茶。","我喜欢喝红茶。","我喜欢喝热咖啡。"]
    endpoint.responder=lambda text,archive: "合成回复" if archive is not None else json.dumps(dict(
        kind="fact",topic="preference.drink",quote=text,value=text[:-1],qualifiers=[]),ensure_ascii=False)
    start=time.monotonic()
    wall=datetime.now(timezone.utc).isoformat()
    samples=[]
    owned=set()
    with host(root,dsh,env) as process:
        initial_status=await ready(root)
        owned.update(initial_status[key] for key in ("host_pid","core_pid","dsh_pid"))
        _,scope=await create(root,"后台调度计时")
        fields=dict(**scope,owner_id=(await request(root,"owner"))["owner_id"])
        async def cmd(name,**params):
            return await request(root,"cognition_"+name,**fields,**params)
        async def turn(text):
            op=new_id()
            await send(root,scope,op,text)
            await state(root,scope,op,"completed")
        async def pulse():
            await request(root,"proactive_presence",**scope,surface_id="runtime-probe",available=True)
            return await cmd("status")
        initial=await cmd("status")
        await cmd("mode",mode="local",revision=initial["revision"])
        plan=await cmd("review",maximum=2,days=1)
        await cmd("authorize",maximum=2,days=1,review=plan["review"])
        gate=None
        # Install the hold only after the ordinary turn has committed.
        await turn(texts[0])
        if mode!="enabled":
            gate=endpoint.hold(texts[0],before_text=True)
        try:
            first=await eventually(pulse,lambda s:s["used"]==1 and s["sent"]==1,"first fetch",30)
            item=first["items"][0]
            old=await request(root,"status")
            if old["continuous_dsh_pid"]:
                owned.add(old["continuous_dsh_pid"])
            if mode!="enabled":
                assert old["continuous_dsh_pid"]
                if mode=="core":
                    os.kill(old["core_pid"],signal.SIGKILL)
                    await ready(root,lambda r:r["core_pid"]!=old["core_pid"])
                else:
                    process.kill()
                    process.wait(timeout=8)
                await gone(old["continuous_dsh_pid"])
            else:
                await eventually(pulse,lambda s:s["pending"]==1,"first candidate")
                await turn(texts[1])
                t=time.monotonic()
                await turn("普通聊天响应计时")
                latency=time.monotonic()-t
                while time.monotonic()-start<660:
                    sample=await pulse()
                    s=await request(root,"status")
                    if s["continuous_dsh_pid"]:
                        owned.add(s["continuous_dsh_pid"])
                    samples.append(dict(elapsed=round(time.monotonic()-start,3),admitted=sample["used"],sent=sample["sent"],
                                        queued=s["queued"],http=len(endpoint.requests),worker=s["continuous_dsh_pid"]))
                    if sample["pending"]==2:
                        break
                    await asyncio.sleep(2)
                assert sample["pending"]==2 and sample["used"]==sample["sent"]==2,sample
                await turn(texts[2])
                for _ in range(5):
                    s=await pulse()
                    assert s["used"]==s["sent"]==2
                    await asyncio.sleep(2)
                with closing(sqlite3.connect(root/"core.sqlite")) as db:
                    stamps=db.execute("SELECT admitted_at,sent_at FROM continuous_attempts ORDER BY admitted_at").fetchall()
                    assert stamps[1][1]-stamps[0][1]>=600_000,stamps
                assert [r["messages"][0]["content"][0]["text"] for r in endpoint.requests if r.get("system")==INSTRUCTION]==texts[:2]
        finally:
            if gate:
                gate.set()
    if mode!="enabled":
        with host(root,dsh,env):
            await ready(root)
            for _ in range(6):
                s=await pulse()
                receipt=await cmd("receipt",request_key=item["request_key"])
                terminal = {"unknown"} if mode=="core" else {"unknown","cancelled"}
                assert receipt["attempt_id"]==item["attempt_id"] and receipt["status"] in terminal,receipt
                assert receipt["sent_at"]==item["sent_at"]
                assert s["used"]==s["sent"]==1 and s["pending"]==0
                await asyncio.sleep(2)
        assert len(endpoint.requests)==2 and not list((root/"continuous-runtime").iterdir())
        result=dict(receipt=receipt,replayed_http=0,background_http=1)
    else:
        for pid in owned:
            await gone(pid)
        assert not (root/"host.sock").exists() and not list((root/"continuous-runtime").iterdir())
        result=dict(clean_exit=True,pids_gone=sorted(owned),worker_directories=0,attempts=stamps,fetch_gap_ms=stamps[1][1]-stamps[0][1],chat_seconds=latency,
                    samples=samples,background_http=2)
    return dict(start=wall,end=datetime.now(timezone.utc).isoformat(),elapsed=time.monotonic()-start,
                mode=mode,actual_http=len(endpoint.requests),real_provider_http=0,**result)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode",choices=("core","host","enabled"),required=True)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--dsh",type=Path,required=True)
    args=cli.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="a27-runtime-") as folder, provider() as endpoint:
        result=asyncio.run(measure(Path(folder),args.dsh.resolve(),endpoint,args.mode))
    args.output.write_text(json.dumps(result,indent=2))
