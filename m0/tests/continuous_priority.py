"""Exercise A22 and explicit A26 arbitration against an already admitted A27 job."""
import argparse
import asyncio
import json
import os
from pathlib import Path

from aetheria_m0.core import valid_id
from aetheria_m0.identity import new_id
from aetheria_m0.live import PERSONA_CATEGORIES
from m0.tests.assisted_persona_integration import CASES
from m0.tests.proactive_generation_races import scenario, SPEAK
from m0.tests.test_memory import source


async def run(dsh, foreground):
    async with scenario(dsh,PERSONA_CATEGORIES) as s:
        core,scope=s.core,s.scope
        bg=core.continuous
        def cmd(service,method,**fields):
            return service.command(scope,method,{**scope._asdict(), **fields},valid_id)
        def cognition(name,**fields):
            return cmd(bg,"cognition_"+name,**fields)
        cognition("mode",mode="local",revision=cognition("status")["revision"])
        auth=cognition("review",maximum=1,days=1)
        cognition("authorize",maximum=1,days=1,review=auth["review"])
        field,one,two,*_=CASES[0]
        if foreground!="proactive":
            opposite="你刚才没有先概括重点，而是直接举例说明了结论。"
            for topic,text in (one,(two[0],opposite)):
                sid=source(core.store,scope,new_id(),text)
                row=cmd(core.assisted,"observation_source",source_event_id=sid)
                cid=cmd(core.assisted,"observation_record",source_event_id=sid,topic="observation."+field+"."+topic,
                        start=0,end=len(text),review=row["review"],confirmed=True)["candidate_id"]
                core.store.memory.review(scope.character_id,cid,new_id(),dict(action="accept",expected_version=1))
            group=cognition("growth",field_id=field)["items"]
            assert len(group)==2 and {r["text"] for r in group}=={one[1],opposite}
            for control, attribute in (("lock","locked"),("pause","paused")):
                change=dict(action=control,expected_persona_version=1)
                if control=="lock":
                    change["field_id"]=field
                for enabled in (True,False):
                    core.store.persona.control(scope.character_id,new_id(),dict(change,**{attribute:enabled}))
                    assert bool(cognition("growth",field_id=field)["items"]) == (not enabled)
            refs=[{k:r[k] for k in ("memory_id","memory_version","evidence_id")} for r in group]
            sel=dict(field_id=field,selection=refs,renderer_pid=os.getpid(),request_key=new_id())
            plan=cmd(core.reflection,"reflection_preview",**sel)
            cmd(core.reflection,"reflection_authorize",**sel,review=plan["review"],max_calls=1)
            plan=cmd(core.reflection,"reflection_preview",**sel)
        else:
            s.enable()
        source(core.store,scope,new_id(),"我喜欢喝绿茶。")
        s.pulse()
        bg.tick()
        key=bg.active
        assert key
        replies = {"reflection":'{"kind":"no_candidate"}', "proactive":SPEAK,
                   "reject":json.dumps(dict(kind="suggestion",field=field,value="简明解释",scene="说明问题时",
                                           reason="两次已核对观察的表现有差异。",evidence=[1,2]),ensure_ascii=False)}
        s.endpoint.responder=lambda *_: replies[foreground]
        if foreground!="proactive":
            cmd(core.reflection,"reflection_confirm",**sel,preview=plan["preview"])
            await core.reflection.task
            result=cmd(core.reflection,"reflection_receipt",request_key=sel["request_key"])
            if foreground=="reject":
                assert result["status"]=="candidate",result
                declined=core.store.persona.control(scope.character_id,new_id(),dict(action="reject",candidate_id=result["candidate_id"],
                                                   expected_candidate_version=1,expected_persona_version=1))
                assert declined["status"]=="rejected" and core.store.persona.current(scope[:2])==1
                cmd(core.reflection,"reflection_disable")
            else:
                assert result["status"]=="no_candidate"
            assert not cognition("growth",field_id=field)["items"]
        else:
            event=s.due()
            s.driver.launch()
            await s.join()
            assert s.event(event)["message"]=="你好呀。"
        await bg.task
        receipt=cognition("receipt",request_key=key)
        assert receipt["status"] in ("owner_reflection","proactive_priority") and receipt["sent_at"] is None
        assert len(s.endpoint.requests)==1 and not s.endpoint.discovery_requests
        return dict(foreground=foreground,foreground_posts=1,background_posts=0,background_receipt=receipt)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--dsh",type=Path,required=True)
    args=cli.parse_args()
    results=[asyncio.run(run(args.dsh,kind)) for kind in ("reflection","reject","proactive")]
    args.output.write_text(json.dumps(results,indent=2))
