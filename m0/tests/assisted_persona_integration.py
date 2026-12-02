"""A26 full Host/Core/DSH loopback regression with exact HTTP and manifest assertions."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from aetheria_m0.__main__ import request
from aetheria_m0.identity import new_id
from aetheria_m0.live import PERSONA_CATEGORIES
from aetheria_m0.reflection_contract import INSTRUCTION
from m0.tests.integration import eventually, ready
from m0.tests.live_integration import configure, create, host, send, state
from m0.tests.provider import provider

CASES = (
    ("expression_style", ("summary","这次你先概括了重点。"), ("explanation","你刚才用例子解释了结论。"), "简明解释","说明问题时"),
    ("interaction_preference", ("ask","我注意到你刚才先问我想听建议还是想倾诉，再继续回答。"),
     ("respond","你刚听完我的描述，再回应我的问题。"), "先倾听再回应","讨论困难时"),
)


async def run(root, dsh, receiver):
    cfg = configure(root,receiver,categories=PERSONA_CATEGORIES,calls=32)
    def reply(text, archive):
        if archive is not None:
            return "先说说你想讨论的重点吧。"
        data = json.loads(text)
        case, = [c for c in CASES if c[0]==data["field"]]
        return json.dumps(dict(kind="suggestion",field=data["field"],value=case[3],scene=case[4],
                               reason="两条观察均记录了相关行为。",evidence=[1,2]),ensure_ascii=False)
    receiver.responder = reply
    evidence = []
    with host(root,dsh,{**os.environ,cfg["credential_ref"]:receiver.key}):
        await ready(root)
        _,scope = await create(root,"合成反思角色")
        owner = (await request(root,"owner"))["owner_id"]
        async def cmd(method,**fields):
            return await request(root,method,**scope,owner_id=owner,**fields)
        async def chat(text):
            op = new_id()
            await send(root,scope,op,text)
            turn = await state(root,scope,op,"completed")
            return op,turn
        dependency = {}
        for field,one,two,value,scene in CASES:
            refs = []
            for topic,quote in (one,two):
                op,_ = await chat(quote)
                with sqlite3.connect(root/"core.sqlite") as db:
                    sid, = db.execute("""SELECT x.source_event_id FROM experience_sources x JOIN conversation_history h
                        ON h.seq=x.history_seq WHERE x.operation=? AND h.kind='user'""",(op,)).fetchone()
                count = len(receiver.requests)
                review = await cmd("observation_source",source_event_id=sid)
                assert review["text"]==quote and review["reply"]
                local = await cmd("observation_record",source_event_id=sid,review=review["review"],confirmed=True,
                                  start=0,end=len(quote),topic="observation."+field+"."+topic)
                accepted = await request(root,"memory_review",character_id=scope["character_id"],target_id=local["candidate_id"],
                    request_key=new_id(),change=dict(action="accept",expected_version=1))
                assert accepted["status"]=="accepted" and len(receiver.requests)==count
            rows = (await cmd("reflection_sources",field_id=field,after=0))["items"]
            assert len(rows)==2
            for r in rows:
                refs.append({k:r[k] for k in ("memory_id","memory_version","evidence_id")})
            selection = dict(field_id=field,selection=refs,renderer_pid=os.getpid(),request_key=new_id())
            plan = await cmd("reflection_preview",**selection)
            await cmd("reflection_authorize",**selection,review=plan["review"],max_calls=4)
            plan = await cmd("reflection_preview",**selection)
            assert len(receiver.requests)==count
            receipt = await cmd("reflection_confirm",**selection,preview=plan["preview"])
            receipt = await eventually(lambda:cmd("reflection_receipt",request_key=selection["request_key"]),
                                       lambda r:r["status"]!="admitted","reflection result")
            assert receipt["status"]=="candidate",receipt
            body = receiver.requests[-1]
            assert body==dict(model=cfg["model"],stream=True,max_tokens=128,system=INSTRUCTION,
                              messages=[dict(role="user",content=[dict(type="text",text=plan["text"])])])
            assert len(receiver.requests)==count+1
            cid = receipt["candidate_id"]
            card = await request(root,"persona_inspect",character_id=scope["character_id"],candidate_id=cid)
            assert len(card["evidence_refs"])==2 and card["status"]=="pending"
            control = dict(action="accept",candidate_id=cid,expected_persona_version=card["base_persona_version"],
                           expected_candidate_version=card["version"])
            accepted = await request(root,"persona_control",character_id=scope["character_id"],request_key=new_id(),change=control)
            assert not (await cmd("reflection_sources",field_id=field,after=0))["items"]
            uses = []
            for stage in ("local","allowed","revoked"):
                if stage!="local":
                    review = await cmd("reflection_text_review",field_id=field)
                    await cmd("reflection_text_set",field_id=field,review=review["review"],allow=stage=="allowed")
                text = "合成普通对话 "+field+" "+stage
                op,_ = await chat(text)
                payload = receiver.archives[text].get("persona",[])
                assert payload==([dict(field=field,value=value,scene=scene)] if stage=="allowed" else []),payload
                with sqlite3.connect(root/"core.sqlite") as db:
                    manifest = json.loads(db.execute("""SELECT metadata FROM context_builds b JOIN conversation_turns t
                              ON t.context_session=b.session WHERE t.operation=?""",(op,)).fetchone()[0])["cognitive_manifest"]
                uses.append(dict(stage=stage,payload=payload,refs=manifest["included_refs"].get("persona",[])))
            evidence.append(dict(field=field,reflection=body,attempt=receipt,version=accepted["version"],uses=uses))
            dependency[field] = refs[0]
        version = evidence[-1]["version"]
        for report in evidence:
            field = report["field"]
            async def allow():
                reviewed = await cmd("reflection_text_review",field_id=field)
                await cmd("reflection_text_set",field_id=field,review=reviewed["review"],allow=True)
            async def projected(stage):
                text = "字段验证 "+field+" "+stage
                op,_ = await chat(text)
                payload = receiver.archives[text].get("persona",[])
                with sqlite3.connect(root/"core.sqlite") as db:
                    manifest = json.loads(db.execute("""SELECT metadata FROM context_builds b JOIN conversation_turns t
                               ON t.context_session=b.session WHERE t.operation=?""",(op,)).fetchone()[0])["cognitive_manifest"]
                entry = dict(stage=stage,payload=payload,refs=manifest["included_refs"].get("persona",[]))
                report["uses"].append(entry)
                return [item for item in payload if item["field"]==field]
            async def update(action,base,**change):
                result=await request(root,"persona_control",character_id=scope["character_id"],request_key=new_id(),
                                     change=dict(action=action,expected_persona_version=base,**change))
                return result["version"]
            await allow()
            base=version
            manual=dict(value="优先澄清",scene="讨论时")
            version=await update("edit",version,field_id=field,value=manual)
            assert await projected("manual")==[dict(field=field,**manual)]
            version=await update("rollback",version,target_version=base)
            assert not await projected("restored_requires_consent")
            await allow()
            assert await projected("restored_allowed")==report["uses"][1]["payload"]
            ref=dependency[field]
            await request(root,"memory_review",character_id=scope["character_id"],target_id=ref["memory_id"],
                          request_key=new_id(),change=dict(action="forget",expected_version=ref["memory_version"]))
            assert not await projected("forgotten")
            assert not (await cmd("reflection_sources",field_id=field,after=0))["items"]
    assert not receiver.discovery_requests
    return evidence


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    args=cli.parse_args()
    with TemporaryDirectory() as tmp, provider() as receiver:
        result=asyncio.run(run(Path(tmp),args.dsh,receiver))
        args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
