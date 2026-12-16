"""A23 starts from real A22 loopback DSH and exercises the volatile eligibility fence."""
import argparse
import asyncio
import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.proactive import STAGES
from aetheria_m0.proactive_generation import INSTRUCTION
from m0.tests.proactive_generation_races import scenario
from m0.tests.test_contextual_companion import Collector, authorize


async def run(dsh, point):
    async with scenario(dsh) as s:
        s.enable()
        s.pulse()
        s.policy.context.supported = True
        authorize(s.policy, s.scope)
        c = Collector(s.policy)
        c.frame("idle")
        eid = s.due()
        assert s.event(eid)["outcome"] == "context_idle"
        assert not s.db.execute("SELECT 1 FROM proactive_attempts").fetchone() and not s.endpoint.requests
        await asyncio.sleep(.01)
        c.frame("active")
        eid = s.due()
        text = s.driver.current(s.event(eid))[0]
        if point == "before_fetch":
            send = DSHAdapter.proactive_prompt
            async def invalidate(adapter, *args):
                assert c.frame("idle")["accepted"]
                return await send(adapter,*args)
            with patch.object(DSHAdapter,"proactive_prompt",invalidate):
                s.driver.launch()
                await s.join()
        elif point == "half_stream":
            reached, release = Event(), Event()
            def chunks():
                yield '{"kind":"speak",'
                reached.set()
                release.wait(12)
                yield '"text":"late"}'
            s.endpoint.streams[text] = chunks
            try:
                s.driver.launch()
                await s.wait(reached.is_set)
                c.end()
                await s.revoke("user")
                await s.wait(s.driver.task.done)
            finally:
                release.set()
            await s.wait(lambda:s.core.store.get(s.user_op)["turn_state"] == "completed")
        else:
            s.driver.launch()
            await s.join()
            event = s.event(eid)
            assert event["message"], (point, event["status"], event["outcome"],
                                      s.endpoint.requested[text], len(s.endpoint.requests))
            if point in ("before_draw","displayed"):
                assert s.delivery("claim",event_id=eid)["status"] == "claimed"
            if point == "displayed":
                s.delivery("settle",event_id=eid,action="displayed",stages=STAGES)
            authorize(s.policy,s.scope,"revoke")
        assert not s.delivery("validate",event_id=eid).get("valid")
        assert not s.delivery("claim",event_id=eid)
        assert s.event(eid)["status"] == "suppressed"
        admissions, posts = s.db.execute("SELECT count(*),count(sent_at) FROM proactive_attempts").fetchone()
        assert admissions == 1 and posts == s.endpoint.requested[text] == int(point != "before_fetch")
        assert not s.endpoint.discovery_requests
        outgoing = None
        if posts:
            outgoing = s.endpoint.requests[0]
            assert outgoing["system"] == INSTRUCTION
            msg, = outgoing["messages"]
            block, = msg["content"]
            assert msg["role"] == "user" and block["type"] == "text"
            assert json.loads(block["text"]) == dict(trigger="scheduled_check_in",display_name="A22-name",language="zh")
        return dict(point=point, suppressed_admissions=0, suppressed_http=0, admissions=admissions,
                    posted=posts, body=outgoing, outcome=s.event(eid)["outcome"],
                    ordinary_http=s.endpoint.requested["explicit-turn"], accept_ms=getattr(s,"accept_ms",None))


async def main(args):
    with args.output.open("x") as stream:
        for point in ("before_fetch","half_stream","terminal","before_draw","displayed"):
            print(json.dumps(await run(args.dsh,point),ensure_ascii=False),file=stream,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    asyncio.run(main(parser.parse_args()))
