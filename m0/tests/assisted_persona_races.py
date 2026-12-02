"""A26 race probes against the real SDK and one loopback HTTP receiver."""
import argparse
import asyncio
from contextlib import asynccontextmanager, closing
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import PERSONA_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.assisted_persona_integration import CASES
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


async def scenario(root, dsh, receiver, stage, action):
    cfg = configure(root, receiver, categories=PERSONA_CATEGORIES)
    config = SimpleNamespace(adapter="live",state=root,node=shutil.which("node"),dsh=dsh,
                             fixture_faults=False,provider_port=None)
    with closing(Store(root/"core.sqlite")) as store, patch.dict(os.environ,{cfg["credential_ref"]:receiver.key}):
        _,scope = new_conversation(store)
        core = Core(config,store)
        core.runtime_state = "ready"
        service = core.reflection
        field,one,two,value,scene = CASES[0]

        if action=="no_candidate":
            two=("explanation","你这次没有概括重点，直接解释了细节。")
        def command(name, **fields):
            driver = core.assisted if name.startswith("observation_") else service
            return driver.command(scope,name,dict(scope._asdict(),**fields),valid_id)

        for topic,quote in (one,two):
            sid = source(store,scope,new_id(),quote)
            assert store.memory.extract(scope.character_id,sid)=={"candidate_id":None}
            r = command("observation_source",source_event_id=sid)
            cid = command("observation_record",source_event_id=sid,confirmed=True,review=r["review"],
                          start=0,end=len(quote),topic="observation."+field+"."+topic)["candidate_id"]
            store.memory.review(scope.character_id,cid,new_id(),dict(action="accept",expected_version=1))
        rows = command("reflection_sources",field_id=field,after=0)["items"]
        refs = [{k:r[k] for k in ("memory_id","memory_version","evidence_id")} for r in rows]
        key = new_id()
        req = dict(field_id=field,selection=refs,renderer_pid=os.getpid(),request_key=key)
        plan = command("reflection_preview",**req)
        command("reflection_authorize",**req,review=plan["review"],max_calls=1)
        plan = command("reflection_preview",**req)
        obj = dict(kind="suggestion",field=field,value=value,scene=scene,reason="两次均有观察。",evidence=[1,2])
        if action=="false_reference":
            obj["evidence"]=[1,3]
        if action=="no_candidate":
            obj={"kind":"no_candidate"}
        receiver.responder = lambda *_: json.dumps(obj,ensure_ascii=False)
        gate = receiver.hold(plan["text"]) if stage=="stream" else None
        arrived,release = asyncio.Event(),asyncio.Event()
        original=DSHAdapter.open

        @asynccontextmanager
        async def instrument(*args,**kwargs):
            async with original(*args,**kwargs) as adapter:
                if stage=="fetch":
                    call=adapter.bridge.call
                    async def intercept(method,*params,**opts):
                        response=await call(method,*params,**opts)
                        if method=="admitReflection":
                            arrived.set()
                            await release.wait()
                        return response
                    adapter.bridge.call=intercept
                yield adapter
            if stage=="commit":
                arrived.set()
                await release.wait()

        def mutate():
            if action=="cancel":
                command("reflection_cancel",request_key=key)
            elif action=="disable":
                command("reflection_disable")
            elif action in ("lock","unlock_cycle","change_version","pause"):
                change = dict(action="lock",field_id=field,locked=True,expected_persona_version=1)
                if action=="change_version":
                    change=dict(action="edit",field_id=field,value=dict(value="核对",scene="聊天时"),expected_persona_version=1)
                if action=="pause":
                    change=dict(action="pause",paused=True,expected_persona_version=1)
                store.persona.control(scope.character_id,new_id(),change)
                if action=="unlock_cycle":
                    store.persona.control(scope.character_id,new_id(),dict(change,locked=False))
            elif action in ("forget","correct"):
                change = dict(action=action,expected_version=1)
                if action=="correct":
                    change["content"]="你先概括了讨论的重点。"
                store.memory.review(scope.character_id,refs[0]["memory_id"],new_id(),change)
            elif action=="permission":
                with store.db:
                    store.db.execute("UPDATE characters SET permission_version=permission_version+1 WHERE id=?",(scope.character_id,))
            elif action=="archive":
                store.identity.set_state(scope.character_id,"archived",1,store.withdraw_queued)
            elif action=="reset":
                expected = store.conversations.reset_preview(scope)
                store.conversations.write(RESET,dict(scope._asdict(),request_key=new_id(),
                    **{k:v for k,v in expected.items() if k.startswith("expected_")}),store.withdraw_queued)
            elif action=="route":
                path=root/"live-route.json"
                path.write_bytes(path.read_bytes()+b" ")
            elif action=="credential":
                os.environ[cfg["credential_ref"]]+="-changed"
            elif action=="chat":
                store.submit("ordinary","普通对话",scope=scope)
        with patch.object(DSHAdapter,"open",instrument):
            first=command("reflection_confirm",**req,preview=plan["preview"])
            assert command("reflection_confirm",**req,preview=plan["preview"])==first
            if stage=="admission":
                mutate()
            elif stage in ("fetch","commit"):
                await asyncio.wait_for(arrived.wait(),18)
                mutate()
                release.set()
            elif gate:
                async with asyncio.timeout(18):
                    while not receiver.requests:
                        await asyncio.sleep(.03)
                mutate()
                if action!="timeout":
                    gate.set()
            try:
                await asyncio.wait_for(service.task,35)
            finally:
                if gate:
                    gate.set()
        receipt=command("reflection_receipt",request_key=key)
        posts=len(receiver.requests)
        assert posts==int(stage not in ("fetch","admission")), (stage,action,receipt,posts)
        expected={"false_reference":"invalid_output","no_candidate":"no_candidate","timeout":"timeout","reject":"candidate"}
        if action in expected:
            assert receipt["status"]==expected[action],receipt
        else:
            assert receipt["status"] not in ("candidate","no_candidate","admitted"),receipt
        if action=="reject":
            cid=receipt["candidate_id"]
            declined=store.persona.control(scope.character_id,new_id(),dict(action="reject",candidate_id=cid,
                                           expected_candidate_version=1,expected_persona_version=1))
            assert declined["status"]=="rejected"
            command("reflection_disable")
            assert not command("reflection_sources",field_id=field,after=0)["items"]
            try:
                command("reflection_preview",**dict(req,request_key=new_id()))
            except Rejected as exc:
                assert str(exc)=="evidence_unavailable"
            else:
                raise AssertionError("rejected evidence was offered again")
        if action=="no_candidate":
            actual=json.loads(receiver.requests[0]["messages"][0]["content"][0]["text"])
            assert [obs["text"] for obs in actual["observations"]]==[one[1],two[1]]
            fresh={**req,"request_key":new_id()}
            for disable in (False,True):
                if disable:
                    command("reflection_disable")
                    unapproved=command("reflection_preview",**fresh)
                    assert not unapproved["authorized"] and unapproved["used"]==1
                    command("reflection_authorize",**fresh,review=unapproved["review"],max_calls=1)
                checked=command("reflection_preview",**fresh)
                assert checked["authorized"] and checked["used"]==checked["max_calls"]==1
                try:
                    command("reflection_confirm",**fresh,preview=checked["preview"])
                except Rejected as exc:
                    assert str(exc)=="budget_exhausted"
                else:
                    raise AssertionError("exhausted quota admitted another attempt")
        assert store.db.execute("SELECT count(*) FROM reflection_attempts").fetchone()[0]==1
        assert not receiver.discovery_requests and not list(service.root.glob("*"))
        return dict(stage=stage,action=action,receipt=receipt,posts=posts)


async def run(args):
    with args.output.open("x") as stream:
        for stage,actions in (("admission",("cancel","chat","lock")),("fetch",("lock","unlock_cycle","change_version",
                  "disable","permission","forget","route","reset","archive","cancel","credential")),
                  ("stream",("lock","change_version","correct","disable","credential","chat","timeout")),
                  ("commit",("cancel","forget","pause","credential","reset")),("complete",("false_reference","no_candidate","reject"))):
            for action in actions:
                with TemporaryDirectory() as tmp, provider() as receiver:
                    print(json.dumps(await scenario(Path(tmp),args.dsh,receiver,stage,action)),file=stream,flush=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    asyncio.run(run(cli.parse_args()))
