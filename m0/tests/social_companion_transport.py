"""Exercise the actual A22 loopback body at five A24 invalidation boundaries."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.core import valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.proactive import STAGES
from aetheria_m0.proactive_generation import INSTRUCTION
from m0.tests.proactive_generation_races import SPEAK, scenario
from m0.tests.test_social_companion import approved


async def run(dsh, point):
    async with scenario(dsh) as s:
        store, scope = s.core.store, s.scope
        def apply(domain, action, version, **fields):
            req = dict(owner_id=scope.owner_id,character_id=scope.character_id,domain=domain,permission_version=1,
                       request_key=new_id(),change=dict(action=action,expected_version=version,**fields))
            return store.social_companion.command("social_apply",req,valid_id)
        for domain, texts in (("relationship", ["我们核对过分工，也都按约定完成了任务"]*2),
                              ("emotion",["我们一起完成了阅读计划"])):
            memory = approved(store,scope,texts)
            cid = apply(domain,"evaluate",0,allow=True,memory_version=1,memory_id=memory,
                        **({"dimension":"trust"} if domain == "relationship" else {}))["candidate_id"]
            apply(domain,"accept",0,candidate_id=cid)
            apply(domain,"use",0,enabled=True)
        s.enable()
        assert not s.endpoint.requests and not s.db.execute("SELECT * FROM proactive_attempts").fetchall()
        eid = s.due()
        frozen = s.policy.frozen(s.event(eid))
        assert set(frozen) == {"expression"}
        text = s.driver.current(s.event(eid))[0]
        assert json.loads(text) == dict(trigger="scheduled_check_in",display_name="A22-name",language="zh")
        def stop():
            apply("emotion","stop",1)
        if point == "before_fetch":
            original = DSHAdapter.proactive_prompt
            async def at_fetch(adapter,*args):
                stop()
                return await original(adapter,*args)
            with patch.object(DSHAdapter,"proactive_prompt",at_fetch):
                s.driver.launch()
                await s.join()
        elif point == "half_stream":
            delivered, release = Event(), Event()
            def chunks():
                yield '{"kind":"speak",'
                delivered.set()
                release.wait(12)
                yield '"text":"迟到。"}'
            s.endpoint.streams[text] = chunks
            s.driver.launch()
            try:
                await s.wait(delivered.is_set)
                assert not s.event(eid)["message"]
                stop()
                await s.wait(s.driver.task.done,8,renew=False)
            finally:
                release.set()
        else:
            s.driver.launch()
            await s.join()
            assert s.event(eid)["message"] == json.loads(SPEAK)["text"]
            if point != "terminal":
                assert s.delivery("claim",event_id=eid)["status"] == "claimed"
            if point == "displayed":
                # This boundary exercises the Core after its native receipt.
                visual = dict(resource="base/E07",digest=sha256(b"synthetic-frame").hexdigest(),fallback=False)
                receipt = s.delivery("settle",event_id=eid,action="displayed",stages=STAGES,visual=visual)
                assert receipt["event_id"] == eid and receipt["visual"] == visual
                assert s.delivery("settle",event_id=eid,action="displayed",stages=STAGES,visual=visual) == receipt
                try:
                    s.delivery("settle",event_id=eid,action="displayed",stages=STAGES,visual={**visual,"fallback":True})
                except Rejected as exc:
                    assert str(exc) == "id_conflict"
                else:
                    raise AssertionError("conflicting display receipt")
            stop()
        assert s.event(eid)["status"] == "suppressed"
        assert not s.delivery("validate",event_id=eid) and not s.delivery("claim",event_id=eid)
        assert s.db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0] == 1
        assert len(s.endpoint.requests) == int(point != "before_fetch") and s.endpoint.discovery_requests == 0
        for req in s.endpoint.requests:
            block, = req["messages"]
            assert block == {"role":"user", "content":[{"type":"text","text":text}]}
            assert req["system"] == INSTRUCTION and not req.get("tools") and req["max_tokens"] == 128
            wire = json.dumps(req,ensure_ascii=False)
            for forbidden in (scope.owner_id,scope.character_id,scope.conversation_id,cid,memory,"engaged","shared_coordination","阅读计划","idle_state"):
                assert forbidden not in wire
        return dict(point=point,event=eid,admitted=1,posted=len(s.endpoint.requests),outcome=s.event(eid)["outcome"],
                    requests=s.endpoint.requests)


async def main(opts):
    with opts.output.open("x") as stream:
        for point in ("before_fetch","half_stream","terminal","before_draw","displayed"):
            print(json.dumps(await run(opts.dsh,point),ensure_ascii=False),file=stream,flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh",type=Path,required=True)
    cli.add_argument("--output",type=Path,required=True)
    asyncio.run(main(cli.parse_args()))
