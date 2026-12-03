"""Cold reconciliation of A25 admissions and ordinary A9 turns at the private Host socket."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.__main__ import request
from aetheria_m0.identity import new_id
from aetheria_m0.live import MEMORY_CATEGORIES, read_route
from m0.tests.cognitive_integration import cold_forget, conversation, discarded
from m0.tests.identity_integration import create, history, seeing_delta, send, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider
from m0.tests.social_integration import review_fault_environment


async def scenario(root, dsh, endpoint):
    route = configure(root,endpoint,categories=MEMORY_CATEGORIES)
    env = review_fault_environment(root/"fault","memory_review","cold-stop")
    env[route["credential_ref"]]=endpoint.key
    marked = "此前获准版本的派生回复"
    def respond(text, archive):
        if archive is None:
            return json.dumps(dict(kind="fact",topic="preference.drink",quote=text,value=text.rstrip("。"),qualifiers=[]),
                              ensure_ascii=False)
        return marked if archive.get("memory") else "普通合成回复"
    endpoint.responder = respond

    async def selection(label):
        text = f"我喝红茶时喜欢{label}。"
        operation = new_id()
        await send(root,scope,operation,text)
        await state(root,scope,operation,"completed")
        row, = [r for r in await history(root,scope) if r["kind"]=="user" and r["operation"]==operation]
        return text,dict(source_event_id=row["source_event_id"],start=0,end=len(text),request_key=new_id(),
                         renderer_pid=os.getpid())

    async def extract(method, **fields):
        return await request(root,"assisted_"+method,**binding,**fields)

    async def start(sel):
        review = await extract("preview",**sel)
        if not review["authorized"]:
            await extract("authorize",review=review["review"],max_calls=5)
            review = await extract("preview",**sel)
        cmd = dict(sel, preview=review["preview"])
        receipt = await extract("confirm",**cmd)
        return cmd,receipt

    async def wait_sent(key):
        return await eventually(lambda:extract("receipt",request_key=key),lambda r:r["sent_at"],"no POST")

    attempts = []
    with host(root,dsh,env) as process:
        await ready(root)
        _,scope = await create(root,"合成冷恢复")
        binding = dict(owner_id=(await request(root,"owner"))["owner_id"],**scope)
        for stage,label in (("core","coldA"),("host","coldB")):
            text,sel = await selection(label)
            gate = endpoint.hold(text,before_text=True)
            cmd,before = await start(sel)
            await wait_sent(sel["request_key"])
            old = await request(root,"status")
            assert old["extraction_dsh_pid"]
            if stage=="core":
                os.kill(old["core_pid"],signal.SIGKILL)
                await ready(root,lambda r:r["core_pid"]!=old["core_pid"])
            else:
                process.kill()
                process.wait(timeout=10)
                await gone(old["core_pid"])
            await gone(old["extraction_dsh_pid"])
            gate.set()
            if stage=="core":
                receipt = await extract("confirm",**cmd)
                assert receipt["status"]=="unknown" and receipt["attempt_id"]==before["attempt_id"]
                attempts.append(receipt)
    with host(root,dsh,env):
        await ready(root)
        receipt = await extract("confirm",**cmd)
        assert receipt["status"] in ("unknown","cancelled") and receipt["attempt_id"]==before["attempt_id"]
        attempts.append(receipt)
        assert not list((root/"extraction-runtime").iterdir())
        # A synthetic renderer process exits after sending. Keep the independently owned Host alive.
        process = await asyncio.create_subprocess_exec("/bin/sleep","90")
        try:
            text,sel = await selection("renderer")
            sel["renderer_pid"]=process.pid
            gate = endpoint.hold(text,before_text=True)
            cmd,_ = await start(sel)
            await wait_sent(sel["request_key"])
            process.kill()
            await process.wait()
            receipt = await eventually(lambda:extract("receipt",request_key=sel["request_key"]),
                                      lambda r:r["status"]!="admitted","renderer retirement")
            assert receipt["status"]=="surface_lost" and not receipt["candidate_id"]
            attempts.append(receipt)
            gate.set()
        finally:
            if process.returncode is None:
                process.terminate()
                await process.wait()
        text,sel = await selection("桂花")
        cmd,before = await start(sel)
        done = await eventually(lambda:extract("receipt",request_key=sel["request_key"]),lambda r:r["status"]=="candidate","candidate")
        assert (await extract("confirm",**cmd))==done
        attempts.append(done)
        cid = done["candidate_id"]
        char = dict(character_id=scope["character_id"])
        item = await request(root,"memory_review",**char,target_id=cid,request_key=new_id(),
                             change=dict(action="accept",expected_version=1))
        mid = item["memory_id"]
        async def consent(allow):
            review = await extract("recall_review",memory_id=mid,memory_version=1)
            return await extract("recall_set",memory_id=mid,memory_version=1,review=review["review"],allow=allow)
        await consent(True)
        other = await conversation(root,scope)
        await send(root,other,"recall1","红茶的口味")
        assert (await state(root,other,"recall1","completed"))["response"]==marked
        # First prove that a general brewing question omits the private preference.
        await send(root,other,"brewing","红茶怎么泡")
        await state(root,other,"brewing","completed")
        assert not endpoint.archives["红茶怎么泡"].get("memory")
        question = "我平时喜欢喝哪种红茶？"
        gate = endpoint.hold(question)
        await send(root,other,"held",question)
        await seeing_delta(root,other,"held")
        assert endpoint.archives[question]["memory"] == [dict(type="fact",content=text.rstrip("。"))]
        op = await request(root,"get",operation="held",**other)
        keys = dict(operation="held",turn_id=op["turn_id"])
        assert (await request(root,"stream_prefix",**keys,**other))["prefix"]
        await consent(False)
        assert (await request(root,"stream_prefix",**keys,**other))["prefix"] is None
        gate.set()
        await discarded(root,other,"held","memory_use_revoked")
        await ready(root)
        await send(root,other,"negative","再说说红茶")
        await state(root,other,"negative","completed")
        negative = endpoint.archives["再说说红茶"]
        assert not negative.get("memory") and marked not in json.dumps(negative,ensure_ascii=False)
        await consent(True)
        # A grant for the same version cannot legitimize a previously revoked reply.
        await send(root,other,"new-grant","换一种红茶")
        await state(root,other,"new-grant","completed")
        assert marked not in json.dumps(endpoint.archives["换一种红茶"]["turns"],ensure_ascii=False)
        async def forget():
            return await request(root,"memory_review",**char,target_id=mid,request_key="cold-stop",
                                 change=dict(action="forget",expected_version=1))
        with patch.dict(os.environ,{route["credential_ref"]:endpoint.key}):
            runtime = SimpleNamespace(dsh=dsh,node=Path(shutil.which("node")),live=read_route(root))
            cold = await cold_forget(root,endpoint,runtime,other,forget,expected_reply=marked,
                                     invalidation="memory_forgotten")
        assert not list((root/"extraction-runtime").iterdir())
        with closing(sqlite3.connect(root/"core.sqlite")) as db:
            count = db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0]
            ordinary = db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]
            assert count == 4 and len(endpoint.requests)==count+ordinary and not endpoint.discovery_requests
        return dict(attempts=attempts,cold=cold,negative=negative,extraction_posts=count,ordinary_posts=ordinary,
                    actual_http=len(endpoint.requests),real_provider_http=0)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args=cli.parse_args()
    with TemporaryDirectory(dir="/tmp",prefix="a25-cold-") as folder, provider() as endpoint:
        result=asyncio.run(scenario(Path(folder),args.dsh.resolve(),endpoint))
    args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False))
