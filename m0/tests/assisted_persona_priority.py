"""A26 shared execution, source consumption, edited origins, rollback and A22 wire checks."""
import argparse
import asyncio
import json
import os
from pathlib import Path

from aetheria_m0.core import valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import PERSONA_CATEGORIES
from m0.tests.assisted_persona_integration import CASES
from m0.tests.proactive_generation_races import scenario, SPEAK
from m0.tests.test_memory import source


def rejected(reason, fn, *args, **fields):
    try:
        fn(*args, **fields)
    except Rejected as exc:
        assert str(exc) == reason, (reason, str(exc))
    else:
        raise AssertionError(f"Expected {reason}")


async def run(dsh):
    async with scenario(dsh, PERSONA_CATEGORIES) as s:
        store, scope = s.core.store, s.scope
        char = scope.character_id
        persona = store.persona
        def cmd(name, **fields):
            service = s.core.reflection if name.startswith("reflection_") else s.core.assisted
            return service.command(scope, name, {**scope._asdict(), **fields}, valid_id)
        def review(action, expected, **fields):
            return persona.control(char, new_id(), dict(action=action, expected_persona_version=expected, **fields))
        field, one, two, value, scene = CASES[0]
        more = (("structure","你刚才用列表分段说明了观点。"), ("analogy","你刚才把问题比作一次登山。"))
        for topic, quote in (one, two, *more):
            sid = source(store, scope, new_id(), quote)
            inspected = cmd("observation_source", source_event_id=sid)
            cid = cmd("observation_record", source_event_id=sid, start=0, end=len(quote), confirmed=True,
                      review=inspected["review"], topic="observation."+field+"."+topic)["candidate_id"]
            store.memory.review(char,cid,new_id(),dict(action="accept",expected_version=1))
        refs = [{k:r[k] for k in ("memory_id","memory_version","evidence_id")}
                for r in cmd("reflection_sources",field_id=field,after=0)["items"]]
        assert len(refs)==4
        sel = dict(field_id=field, selection=refs, renderer_pid=os.getpid(),request_key=new_id())
        rejected("duplicate_evidence",cmd,"reflection_preview",**dict(sel,selection=[refs[0],refs[0]]))
        plan = cmd("reflection_preview",**sel)
        rejected("authorization_changed",cmd,"reflection_confirm",**sel,preview=plan["preview"])
        cmd("reflection_authorize",**sel,review=plan["review"],max_calls=1)
        plan = cmd("reflection_preview",**sel)
        text = "我平日爱喝燕麦拿铁。"
        extraction = dict(source_event_id=source(store,scope,new_id(),text),start=0,end=len(text),
                          request_key=new_id(),renderer_pid=os.getpid())
        ext = cmd("assisted_preview",**extraction)
        cmd("assisted_authorize",review=ext["review"],max_calls=2)
        ext = cmd("assisted_preview",**extraction)
        proposal = dict(kind="suggestion",field=field,value=value,scene=scene,reason="前两条提到归纳和解释",evidence=[1,2])
        def reply(prompt,_):
            if "scheduled_check_in" in prompt:
                return SPEAK
            return json.dumps(proposal if prompt==plan["text"] else {"kind":"no_candidate"},ensure_ascii=False)
        s.endpoint.responder = reply
        cmd("assisted_confirm",**extraction,preview=ext["preview"])
        rejected("busy",cmd,"reflection_confirm",**sel,preview=plan["preview"])
        await s.core.assisted.task
        assert cmd("assisted_receipt",request_key=extraction["request_key"])["status"]=="no_candidate"
        # Preempt a due but unsent A22 event. A25's busy check must preserve the A26 admission.
        other_text="我平日做饭喜欢少盐。"
        other = dict(source_event_id=source(store,scope,new_id(),other_text),start=0,end=len(other_text),
                     request_key=new_id(),renderer_pid=os.getpid())
        other_plan=cmd("assisted_preview",**other)
        s.enable([field])
        eid=s.due()
        cmd("reflection_confirm",**sel,preview=plan["preview"])
        rejected("busy",cmd,"assisted_confirm",**other,preview=other_plan["preview"])
        await s.core.reflection.task
        cand=cmd("reflection_receipt",request_key=sel["request_key"])["candidate_id"]
        assert cand and s.event(eid)["status"]=="suppressed" and len(s.endpoint.requests)==2
        selected=persona.inspect(char,cand)["evidence_refs"]
        assert {r["preview_number"]:bool(r["model_cited"]) for r in selected}=={1:True,2:True,3:False,4:False}
        target=dict(candidate_id=cand,expected_candidate_version=1)
        persona.test_policies[field]="auto_with_evidence"
        rejected("automatic_unavailable",review,"auto",1,**target)
        edited=dict(value="先概括再举例",scene="解释时")
        result=review("edit_candidate",1,**target,value=edited)
        target["expected_candidate_version"]=result["candidate_version"]
        version=review("accept",1,**target)["version"]
        assert version==2 and persona.version(scope[:2],2)["candidate_id"]==cand
        def allow():
            auth=cmd("reflection_text_review",field_id=field)
            cmd("reflection_text_set",field_id=field,review=auth["review"],allow=True)
        allow()
        assert cmd("reflection_text_review",field_id=field)["enabled"]
        assert not cmd("reflection_sources",field_id=field,after=0)["items"]
        # The normal A22 scheduler and SDK must still omit the separately approved A26 value.
        s.enable([field])
        eid=s.due()
        s.driver.launch()
        await s.join()
        assert len(s.endpoint.requests)==3
        wire=s.endpoint.requests[-1]
        actual=json.loads(wire["messages"][0]["content"][0]["text"])
        assert actual["trigger"]=="scheduled_check_in" and "persona" not in actual
        review("edit",2,field_id="interaction_preference",value=dict(value="倾听",scene="聊天时"))
        assert cmd("reflection_text_review",field_id=field)["enabled"]
        review("edit",3,field_id=field,value=dict(value="具体",scene="介绍时"))
        review("rollback",4,target_version=2)
        assert persona.values(scope[:2],1,5)[field][1]==2 and not cmd("reflection_text_review",field_id=field)["enabled"]
        allow()
        store.memory.review(char,refs[3]["memory_id"],new_id(),dict(action="forget",expected_version=1))
        assert field not in persona.live_fields(scope,1,5,recipient=s.core.effective_recipient)
        assert not cmd("reflection_sources",field_id=field,after=0)["items"]
        return dict(posts=len(s.endpoint.requests), autonomous_wire=wire, refs_consumed=len(refs), cited=[1,2], forgotten_uncited=4, candidate=cand,
                    edited_origin=2, rolled_back_version=5, stale_projection=False)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    args.output.write_text(json.dumps(asyncio.run(run(args.dsh)),ensure_ascii=False,indent=2))
