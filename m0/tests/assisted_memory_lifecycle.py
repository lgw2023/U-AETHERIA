"""Eight independently admitted DSH extractions, one selectively authorized exact version."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.cognitive import LiveMemoryContextRequest
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


async def run(root,dsh,endpoint):
    cfg=configure(root,endpoint,categories=MEMORY_CATEGORIES)
    config=SimpleNamespace(adapter="live",state=root,node=shutil.which("node"),dsh=dsh,fixture_faults=False,provider_port=None)
    with closing(Store(root/"core.sqlite")) as store, patch.dict(os.environ,{cfg["credential_ref"]:endpoint.key}):
        _,scope=new_conversation(store)
        other=store.conversations.scope(scope.character_id,store.conversations.create(scope.character_id)["conversation_id"])
        core=Core(config,store)
        core.runtime_state="ready"
        service=core.assisted
        def command(method,**fields):
            return service.command(scope,"assisted_"+method,{**scope._asdict(),**fields},valid_id)
        def review(target,action,expected,**fields):
            return store.memory.review(scope.character_id,target,new_id(),dict(action=action,expected_version=expected,**fields))
        async def extract(text,topic):
            sid=source(store,scope,new_id(),text)
            sel=dict(source_event_id=sid,start=0,end=len(text),request_key=new_id(),renderer_pid=os.getpid())
            plan=command("preview",**sel)
            if not plan["authorized"]:
                command("authorize",review=plan["review"],max_calls=8)
                plan=command("preview",**sel)
            endpoint.responder=lambda *_:json.dumps(dict(kind="fact",quote=text,value=text.rstrip("。"),
                                                          topic=topic,qualifiers=[]),ensure_ascii=False)
            command("confirm",**sel,preview=plan["preview"])
            await service.task
            receipt=command("receipt",request_key=sel["request_key"])
            assert receipt["status"]=="candidate",receipt
            return sid,receipt["candidate_id"]
        def projection(query="我平日爱喝什么？"):
            snapshot=store.cognitive.build_live_memory(LiveMemoryContextRequest(other,query,core.effective_recipient,core.live.snapshot()))
            return snapshot.manifest["included_refs"].get("memory",[])
        cases=[("我平日爱喝燕麦拿铁。","preference.drink"),("我平日做饭喜欢少盐。","preference.food"),
               ("我平日爱读诗集。","interest.reading"),("我平日喜欢用短句聊天。","preference.communication"),
               ("我平日把周一到周四当作工作日。","schedule.workday"),("我平日每晚练习书法。","schedule.routine")]
        targets=[]
        for text,topic in cases:
            _,cid=await extract(text,topic)
            targets.append(review(cid,"accept",1)["memory_id"])
        assert not projection() and len(store.retrieval.search(scope.character_id,{"keyword":"平日"},None,12)["items"])==6
        mid=targets[0]
        def allow(version):
            prep=command("recall_review",memory_id=mid,memory_version=version)
            assert not prep["enabled"]
            command("recall_set",memory_id=mid,memory_version=version,review=prep["review"],allow=True)
        allow(1)
        assert not projection("平日")
        selected=projection()
        assert [(r["memory_id"],r["version"]) for r in selected]==[(mid,1)]
        duplicate,cid=await extract(*cases[0])
        assert store.memory.inspect(scope.character_id,cid)["status"]=="accepted"
        assert len(store.memory.evidence(scope[:2],memory=mid,version=1))==1
        changed,cid=await extract("我平日更喜欢乌龙冷泡茶。","preference.drink")
        info=store.memory.inspect(scope.character_id,cid)
        assert info["current_content"]==cases[0][0].rstrip("。") and info["conflicts"][0]["kind"]=="different_value"
        try:
            review(cid,"accept",1)
        except Rejected as exc:
            assert str(exc)=="memory_conflict"
        else:
            raise AssertionError("implicit update")
        review(cid,"edit",1,content="我平日喜欢冰乌龙茶")
        edited=store.memory.inspect(scope.character_id,cid)
        assert edited["owner_edited"] and edited["proposal"]["proposed_value"] != edited["content"]
        updated=review(cid,"update",2)
        assert updated["memory_id"]==mid and updated["memory_version"]==2 and not projection()
        allow(2)
        assert projection()[0]["version"]==2
        corrected=review(mid,"correct",2,content="我平日喝温热的乌龙茶")
        assert corrected["version"]==3 and not projection()
        review(mid,"forget",3)
        assert store.memory.extract(scope.character_id,source(store,scope,new_id(),"我喜欢茶"))=={"candidate_id":None}
        for sid in (duplicate,changed):
            try: service.source(scope,sid)
            except Rejected: pass
            else: raise AssertionError("suppressed source admitted")
        assert len(endpoint.requests)==8 and not endpoint.discovery_requests
        return dict(loopback_posts=8,local_matches=6,eligible_before_limit=selected,duplicate_source=duplicate,
                    update=updated,correction=corrected,after_forget=projection(),real_provider_http=0)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    with TemporaryDirectory() as folder, provider() as endpoint:
        result=asyncio.run(run(Path(folder),args.dsh,endpoint))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
