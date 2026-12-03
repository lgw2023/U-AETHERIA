"""Exercise A27 under real DSH across admission, fetch, stream and commit."""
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
from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source

TEXT = "我喜欢喝热咖啡。"


async def scenario(root,dsh,receiver,stage,action):
    route = configure(root,receiver,categories=MEMORY_CATEGORIES)
    config = SimpleNamespace(adapter="live", state=root, node=shutil.which("node"), dsh=dsh,
                             fixture_faults=False,provider_port=None)
    with closing(Store(root/"core.sqlite")) as store, patch.dict(os.environ,{route["credential_ref"]:receiver.key}):
        core=Core(config,store)
        core.runtime_state="ready"
        _,scope=new_conversation(store)
        bg=core.continuous
        def cmd(method,**fields):
            return bg.command(scope,"cognition_"+method,dict(scope._asdict(),**fields),valid_id)
        def pulse():
            core.proactive.command("proactive_presence",dict(character_id=scope.character_id,conversation_id=scope.conversation_id,
                                       surface_id="native",available=True),scope,valid_id)
        local=cmd("mode",mode="local",revision=cmd("status")["revision"])
        auth=cmd("review",days=1,maximum=1)
        cmd("authorize",days=1,maximum=1,review=auth["review"])
        sid=source(store,scope,"source",TEXT,reply="我猜用户喜欢茶")
        pulse()
        actual=dict(kind="fact",topic="preference.drink",value=TEXT[:-1],quote=TEXT,qualifiers=[])
        if action=="no_candidate":
            actual=dict(kind="no_candidate")
        receiver.responder=lambda *_:json.dumps(actual,ensure_ascii=False)
        reached,release=asyncio.Event(),asyncio.Event()
        opened=DSHAdapter.open
        gate=receiver.hold(TEXT,before_text=True) if stage=="stream" else None
        @asynccontextmanager
        async def fenced(*args,**kwargs):
            async with opened(*args,**kwargs) as adapter:
                if stage=="fetch" and "continuous" in kwargs:
                    call=adapter.bridge.call
                    async def intercept(method,*args,**kwargs):
                        result=await call(method,*args,**kwargs)
                        if method=="admitContinuous":
                            reached.set()
                            await release.wait()
                        return result
                    adapter.bridge.call=intercept
                yield adapter
            if stage=="commit":
                reached.set()
                await release.wait()

        def mutate():
            if action=="pause":
                cmd("mode",mode="paused",revision=cmd("status")["revision"])
            elif action=="disable":
                cmd("revoke",revision=cmd("status")["revision"])
            elif action in ("clock_forward","clock_back","expiry"):
                base=bg.clock()
                delta=-86_400_000 if action=="clock_back" else 86_400_001
                bg.clock=lambda:base+delta
                if action!="expiry":
                    bg.clock_changed()
            elif action=="ignore":
                cmd("ignore",source_event_id=sid)
            elif action=="role":
                store.identity.set_state(scope.character_id,"archived",1,store.withdraw_queued)
            elif action=="archive":
                store.conversations.set_state(scope,"archived",store.withdraw_queued)
            elif action=="reset":
                params=store.conversations.reset_preview(scope)
                store.conversations.write(RESET,dict(scope._asdict(),request_key=new_id(),
                    **{k:v for k,v in params.items() if k.startswith("expected_")}),store.withdraw_queued)
            elif action=="permission":
                with store.db:
                    store.db.execute("UPDATE characters SET permission_version=permission_version+1 WHERE id=?",(scope.character_id,))
            elif action=="route":
                path=root/"live-route.json"
                path.write_bytes(path.read_bytes()+b" ")
            elif action=="credential":
                os.environ[route["credential_ref"]]+="-rotated"
            elif action=="chat":
                store.submit("foreground","普通合成回合",scope=scope)
            elif action=="forget":
                assistant=store.db.execute("""SELECT x.source_event_id FROM experience_sources x JOIN conversation_history h
                                            ON h.seq=x.history_seq WHERE h.kind='assistant' AND x.operation='source'""").fetchone()[0]
                cid=store.memory.extract(scope.character_id,assistant)["candidate_id"]
                item=store.memory.review(scope.character_id,cid,new_id(),dict(action="accept",expected_version=1))
                store.memory.review(scope.character_id,item["memory_id"],new_id(),dict(action="forget",expected_version=1))
            elif action=="manual":
                sel=dict(scope._asdict(),source_event_id=sid,start=0,end=len(TEXT),renderer_pid=os.getpid(),request_key=new_id())
                manual=core.assisted
                review=manual.command(scope,"assisted_preview",sel,valid_id)
                manual.command(scope,"assisted_authorize",dict(scope._asdict(),review=review["review"],max_calls=1),valid_id)
                preview=manual.command(scope,"assisted_preview",sel,valid_id)
                manual.command(scope,"assisted_confirm",dict(sel,preview=preview["preview"]),valid_id)

        async def renew():
            while True:
                pulse()
                await asyncio.sleep(2)
        heartbeat=asyncio.create_task(renew())
        try:
            with patch.object(DSHAdapter,"open",fenced):
                bg.tick()
                key=bg.active
                assert key
                bg.tick()
                if stage in ("fetch","commit"):
                    await asyncio.wait_for(reached.wait(),18)
                if gate:
                    async with asyncio.timeout(18):
                        while not receiver.requests:
                            await asyncio.sleep(.04)
                mutate()
                release.set()
                if gate and action!="timeout":
                    gate.set()
                await asyncio.wait_for(bg.task,36)
                if action=="manual":
                    await asyncio.wait_for(core.assisted.task,28)
        finally:
            release.set()
            if gate:
                gate.set()
            heartbeat.cancel()
            await asyncio.gather(heartbeat,return_exceptions=True)
        data=store.db.execute("SELECT * FROM continuous_attempts WHERE request_key=?",(key,)).fetchone()
        posts=int(data["sent_at"] is not None)
        assert posts==int(stage not in ("admission","fetch")),(stage,action,dict(data))
        assert len(receiver.requests)==posts+int(action=="manual") and not receiver.discovery_requests
        if action in ("success","timeout","no_candidate"):
            assert data["status"]=={"success":"candidate","timeout":"timeout","no_candidate":"no_candidate"}[action],dict(data)
        else:
            assert data["status"] not in ("admitted","candidate","no_candidate"),dict(data)
        count=store.db.execute("SELECT count(*) FROM continuous_results WHERE candidate_id IS NOT NULL").fetchone()[0]
        assert count==int(action=="success")
        if receiver.requests:
            assert receiver.requests[-1]==dict(model=route["model"],stream=True,max_tokens=route["max_output_tokens"],
                  system=INSTRUCTION,messages=[dict(role="user",content=[dict(type="text",text=TEXT)])])
        assert not list(bg.root.glob("*"))
        bg.recover()
        bg.tick()
        assert store.db.execute("SELECT count(*) FROM continuous_attempts").fetchone()[0]==1
        return dict(stage=stage,action=action,status=data["status"],background_http=posts,actual_http=len(receiver.requests),
                    candidates=count,admissions=1)


async def run(dsh,out):
    matrix={"admission":["pause","chat","manual"],"fetch":["ignore","role","archive","permission","reset","route","credential","forget","disable","clock_forward","clock_back","expiry"],
            "stream":["chat","pause","forget","timeout"],"commit":["disable","permission","route","credential","reset"],
            "complete":["success","no_candidate"]}
    with out.open("x") as stream:
        for stage,actions in matrix.items():
            for action in actions:
                with TemporaryDirectory(dir="/tmp") as folder, provider() as endpoint:
                    row=await scenario(Path(folder),dsh,endpoint,stage,action)
                    print(json.dumps(row),file=stream,flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    asyncio.run(run(args.dsh,args.output))
