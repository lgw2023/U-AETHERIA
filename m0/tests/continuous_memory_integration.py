"""A27: actual scoped turns, dedicated loopback HTTP and exact-version recall."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile

from aetheria_m0.__main__ import request
from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.identity import new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from m0.tests.cognitive_integration import conversation
from m0.tests.identity_integration import create, expect_rejected, send, state
from m0.tests.integration import eventually, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider


async def scenario(root, dsh, endpoint, tokens, guarded):
    cfg = configure(root,endpoint,categories=MEMORY_CATEGORIES,tokens=tokens)
    text = "工作日里，我更爱喝冰滴咖啡。"
    def respond(message, archive):
        if archive is None:
            return json.dumps(dict(kind="fact", topic="preference.drink", quote=message,
                                   value=message.rstrip("。"), qualifiers=["工作日"]),ensure_ascii=False)
        return "已召回咖啡偏好" if archive.get("memory") else "普通合成回复"
    endpoint.responder = respond
    env = {**os.environ, cfg["credential_ref"]:endpoint.key}
    with host(root,dsh,env):
        await ready(root)
        _,scope = await create(root,"持续认知合成角色")
        binding = dict(owner_id=(await request(root,"owner"))["owner_id"],**scope)
        async def command(method, **fields):
            return await request(root, "cognition_"+method, **binding, **fields)
        async def turn(scope, content):
            op = new_id()
            await send(root,scope,op,content)
            return await state(root,scope,op,"completed")
        off = await command("status")
        await turn(scope,"我喜欢喝红茶。")
        assert off["mode"]=="closed" and not (await command("status"))["items"]
        local = await command("mode",mode="local",revision=off["revision"])
        assert not local["items"]
        await turn(scope,"我喜欢喝绿茶。")
        await turn(scope,"我喜欢喝绿茶，我的病历在桌上。")
        local = await command("status")
        assert len(local["items"])==1 and local["used"]==local["sent"]==0
        await command("ignore",source_event_id=local["items"][0]["source_event_id"])
        for maximum, days in ((0,1),(9,1),(3,0),(3,8)):
            await expect_rejected(root,"invalid_request","cognition_review",**binding,maximum=maximum,days=days)
        grant = await command("review",maximum=3,days=1)
        assert grant["purpose"]=="continuous_memory"
        await command("authorize",maximum=3,days=1,review=grant["review"])
        assert len(endpoint.requests)==3
        await turn(scope,text)
        async def status():
            await request(root,"proactive_presence",**scope,surface_id="native-fixture",available=True)
            return await command("status")
        completed = await eventually(status,lambda r:r["pending"]==1,"background candidate",40)
        assert completed["used"]==completed["sent"]==1
        item = completed["items"][0]
        receipt = await command("receipt",request_key=item["request_key"])
        assert receipt["status"]=="candidate" and receipt["attempt_id"]==item["attempt_id"]
        payload = dict(model=cfg["model"],max_tokens=min(256,cfg["max_output_tokens"]),stream=True,system=INSTRUCTION,
                       messages=[dict(role="user",content=[dict(type="text",text=text)])])
        assert endpoint.requests[-1]==payload and len(endpoint.requests)==5
        await command("mode",mode="paused",revision=completed["revision"])
        char = dict(character_id=scope["character_id"])
        async def review(target,action,**change):
            return await request(root,"memory_review",**char,target_id=target,request_key=new_id(),
                                 change=dict(action=action,expected_version=1,**change))
        guarded_receipt=None
        if guarded:
            from aetheria_m0.memory_review_authority import digest
            change=dict(action="accept",expected_version=1)
            key=new_id()
            target=item["candidate_id"]
            stamp=item["permission_version"]
            capability=await request(root,"owner")
            assert capability["memory_review_receipts"]==capability["continuous_memory"]==1
            await expect_rejected(root,"memory_permission_changed","memory_review_guarded",**binding,
                                  target_id=target,request_key=new_id(),change=change,expected_permission_version=stamp+1)
            fields=dict(**binding,request_key=key,expected_permission_version=stamp)
            accepted=await request(root,"memory_review_guarded",**fields,target_id=target,change=change)
            mid=accepted["memory_id"]
            outcome_fields=dict(**fields,payload_sha256=digest([target,change]))
            guarded_receipt=await request(root,"memory_review_outcome",**outcome_fields)
            assert guarded_receipt==dict(outcome="committed",receipt=dict(action="accept",status="accepted",version=2,memory_version=1))
        else:
            mid = (await review(item["candidate_id"],"accept"))["memory_id"]
        other = await conversation(root,scope)
        async def recall(expected):
            result = await turn(other,"咖啡")
            assert result["response"]==("已召回咖啡偏好" if expected else "普通合成回复"),result
        await recall(False)
        async def allow(version):
            fields=dict(**binding,memory_id=mid,memory_version=version)
            plan=await request(root,"assisted_recall_review",**fields)
            await request(root,"assisted_recall_set",**fields,review=plan["review"],allow=True)
        await allow(1)
        await recall(True)
        await review(mid,"correct",content="我现在喜欢喝热咖啡")
        await recall(False)
        await allow(2)
        await recall(True)
        await request(root,"memory_review",**char,target_id=mid,request_key=new_id(),change=dict(action="forget",expected_version=2))
        await recall(False)
        if guarded:
            assert await request(root,"memory_review_outcome",**outcome_fields)==guarded_receipt
        assert not endpoint.discovery_requests
        assert (await command("receipt", request_key=item["request_key"]))==receipt
    return dict(local_opportunities=1,auto_admissions=1,auto_http=1,actual_auto_payload=payload,
                receipt=receipt,ordinary_http=len(endpoint.requests)-1,persona_reflection_http=0,
                cross_session_recall=[False,True,False,True,False],guarded_receipt=guarded_receipt,real_provider_http=0)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    cli.add_argument("--tokens", type=int, default=128)
    cli.add_argument("--guarded",action="store_true")
    args=cli.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp",prefix="a27-loop-") as folder, provider() as endpoint:
        result=asyncio.run(scenario(Path(folder),args.dsh.resolve(),endpoint,args.tokens,args.guarded))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
