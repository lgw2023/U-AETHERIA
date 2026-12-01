"""Exercise A25 fences against an actual isolated DSH, with deterministic await boundaries."""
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

from aetheria_m0 import assisted_claim
from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


async def scenario(root, dsh, receiver, stage, action):
    cfg = configure(root, receiver, categories=MEMORY_CATEGORIES)
    env = {cfg["credential_ref"]:receiver.key}
    config = SimpleNamespace(adapter="live",state=root,node=shutil.which("node"),dsh=dsh,
                             fixture_faults=False,provider_port=None)
    with closing(Store(root/"core.sqlite")) as store, patch.dict(os.environ,env):
        _,scope = new_conversation(store)
        core = Core(config,store)
        core.runtime_state = "ready"
        driver = core.assisted
        key, text = new_id(), "我现在常喝冷萃绿茶。"
        sid = source(store,scope,"source",text,reply="我猜用户喜欢茶")
        # Local no-signal, backed by the real history row and evidence.
        assert store.memory.extract(scope.character_id,sid) == {"candidate_id":None}
        def command(method, **fields):
            return driver.command(scope,method,{**scope._asdict(), **fields},valid_id)
        selection = dict(source_event_id=sid,start=0,end=len(text),renderer_pid=os.getpid(),request_key=key)
        review = command("assisted_preview",**selection)["review"]
        command("assisted_authorize",review=review,max_calls=1)
        plan = command("assisted_preview",**selection)
        fields = dict(**selection, preview=plan["preview"])
        count = len(receiver.requests)
        returned = dict(kind="fact",quote=text,value="我现在常喝冷萃绿茶",topic="preference.drink",qualifiers=["现在"])
        if action == "wrong_quote":
            returned["quote"] = "一段不存在的原文"
        if action == "no_candidate":
            returned = dict(kind="no_candidate")
        receiver.responder = lambda *_: json.dumps(returned,ensure_ascii=False)
        started, release = asyncio.Event(), asyncio.Event()
        original = DSHAdapter.open
        gate = receiver.hold(text) if stage == "stream" else None

        @asynccontextmanager
        async def controlled(*args, **kwargs):
            async with original(*args,**kwargs) as adapter:
                if stage == "fetch":
                    send = adapter.bridge.call
                    async def call(method,*values,**options):
                        result = await send(method,*values,**options)
                        if method == "admitExtraction":
                            started.set()
                            await release.wait()
                        return result
                    adapter.bridge.call = call
                yield adapter
            if stage == "commit":
                started.set()
                await release.wait()

        def mutate():
            if action == "cancel":
                command("assisted_cancel",request_key=key)
            elif action == "disable":
                command("assisted_disable")
            elif action == "archive":
                store.conversations.set_state(scope,"archived",store.withdraw_queued)
            elif action == "role":
                store.identity.set_state(scope.character_id,"archived",1,store.withdraw_queued)
            elif action == "permission":
                with store.db:
                    store.db.execute("UPDATE characters SET permission_version=permission_version+1 WHERE id=?",(scope.character_id,))
            elif action == "reset":
                preview = store.conversations.reset_preview(scope)
                store.conversations.write(RESET,dict(scope._asdict(),request_key=new_id(),
                    **{k:v for k,v in preview.items() if k.startswith("expected_")}),store.withdraw_queued)
            elif action == "credential":
                os.environ[cfg["credential_ref"]] += "-changed"
            elif action == "route":
                path = root/"live-route.json"
                path.write_bytes(path.read_bytes()+b" ")
            elif action == "user":
                store.submit("explicit-chat","ordinary synthetic",scope=scope)
            elif action == "forget":
                # Another already approved source on this turn is explicitly forgotten.
                assistant = store.db.execute("""SELECT x.source_event_id FROM experience_sources x
                    JOIN conversation_history h ON x.history_seq=h.seq WHERE h.kind='assistant'""").fetchone()
                assert assistant
                candidate = store.memory.extract(scope.character_id,assistant[0])["candidate_id"]
                assert candidate
                item = store.memory.review(scope.character_id,candidate,new_id(),dict(action="accept",expected_version=1))
                store.memory.review(scope.character_id,item["memory_id"],new_id(),dict(action="forget",expected_version=1))

        with patch.object(DSHAdapter,"open",controlled):
            before = command("assisted_confirm",**fields)
            assert command("assisted_confirm",**fields)==before
            if stage == "admission":
                mutate()
            if stage in ("fetch","commit"):
                await asyncio.wait_for(started.wait(),15)
                mutate()
                release.set()
            if gate:
                async with asyncio.timeout(15):
                    while len(receiver.requests)==count:
                        await asyncio.sleep(.04)
                mutate()
                if action != "timeout":
                    gate.set()
            try:
                await asyncio.wait_for(driver.task,38)
            finally:
                if gate:
                    gate.set()
        receipt = command("assisted_receipt",request_key=key)
        assert command("assisted_confirm",**fields) == receipt
        posts = len(receiver.requests)-count
        assert posts == int(stage not in ("admission","fetch")), (stage,action,receipt,posts)
        expected = {"no_candidate":"no_candidate","wrong_quote":"invalid_output","success":"candidate","timeout":"timeout"}
        if action in expected:
            assert receipt["status"] == expected[action],receipt
        else:
            assert receipt["status"] not in ("candidate","admitted","no_candidate"),receipt
        assert bool(receipt["candidate_id"]) == (action=="success")
        assert store.db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0]==1
        assert not store.db.execute("SELECT 1 FROM live_admissions UNION ALL SELECT 1 FROM proactive_attempts").fetchone()
        assert not list(driver.root.glob("*")) and not receiver.discovery_requests
        if posts:
            body = receiver.requests[-1]
            assert body["system"] == assisted_claim.INSTRUCTION
            assert body["messages"] == [{"role":"user","content":[{"type":"text","text":text}]}]
        if action == "success":
            cid = receipt["candidate_id"]
            mid = store.memory.review(scope.character_id,cid,"accept",dict(action="accept",expected_version=1))["memory_id"]
            r = command("assisted_recall_review",memory_id=mid,memory_version=1)
            command("assisted_recall_set",memory_id=mid,memory_version=1,review=r["review"],allow=True)
            store.memory.review(scope.character_id,mid,"correct",dict(action="correct",content="我现在更喜欢红茶",expected_version=1))
            assert not command("assisted_recall_review",memory_id=mid,memory_version=2)["enabled"]
            store.memory.review(scope.character_id,mid,"forget",dict(action="forget",expected_version=2))
            try:
                command("assisted_source",source_event_id=sid)
            except Rejected:
                pass
            else:
                raise AssertionError("forgotten source available")
        if action in ("success","no_candidate","wrong_quote","cancel"):
            core.assisted.recover()
            second = source(store,scope,"extra","我平时爱喝鲜榨果汁。")
            req = dict(selection,source_event_id=second,end=len("我平时爱喝鲜榨果汁。"),request_key=new_id())
            plan = command("assisted_preview",**req)
            assert plan["used"]==1
            try:
                command("assisted_confirm",**req,preview=plan["preview"])
            except Rejected as exc:
                assert str(exc)=="budget_exhausted"
            else:
                raise AssertionError("budget reset")
        return dict(stage=stage,action=action,posts=posts,receipt=receipt,attempts=1)


async def main(args):
    with args.output.open("x") as stream:
        for stage, actions in (("admission",["cancel","user","disable"]),
                               ("fetch",["reset","permission","archive","role","cancel","credential","route","forget"]),
                               ("stream",["user","cancel","reset","disable","forget","timeout"]),
                               ("commit",["archive","credential","disable","forget"]),
                               ("complete",["success","no_candidate","wrong_quote"])):
            for action in actions:
                with TemporaryDirectory() as folder, provider() as receiver:
                    row = await scenario(Path(folder),args.dsh,receiver,stage,action)
                    print(json.dumps(row),file=stream,flush=True)


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    asyncio.run(main(cli.parse_args()))
