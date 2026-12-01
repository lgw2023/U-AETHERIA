"""Run A22 recipient and cancellation interleavings with the installed, pinned DSH SDK."""
import argparse
import asyncio
from contextlib import asynccontextmanager, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.live import BASE_CATEGORIES, COMBINED_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES
from aetheria_m0.proactive import STAGES
from aetheria_m0.proactive_generation import INSTRUCTION
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source

SPEAK = '{"kind":"speak","text":"你好呀。"}'


class Scenario:
    def __init__(self, core, endpoint, scope):
        self.core, self.endpoint, self.scope = core, endpoint, scope
        self.policy, self.driver, self.db = core.proactive, core.generation_driver, core.store.db
        self.basic = dict(enabled=True,frequency="hourly",quiet_start=None,quiet_end=None)
        self.next_tick = time.monotonic() + 5
        self.surface = "a22-primary"

    def change(self, change):
        status = self.policy.status(self.scope)
        return self.policy.configure(self.scope,dict(expected_version=status["settings"]["version"],
            request_key=new_id(),change={**change,"stamp":status["stamp"]}))

    def enable(self, fields=(), **extra):
        review = self.driver.review(self.scope)
        self.change({**self.basic, **extra, "content_mode":"model",
                     "authorization":dict(review=review["review"],max_calls=8,fields=list(fields))})

    def delivery(self, method, **params):
        return self.policy.delivery("proactive_"+method,self.scope,dict(surface_id=self.surface,**params))

    def pulse(self):
        return self.delivery("presence",available=True)

    def due(self):
        self.pulse()
        with self.db:
            self.db.execute("UPDATE proactive_settings SET next_due=?", (now_ms(),))
        self.policy.tick()
        row = self.db.execute("SELECT event_id FROM proactive_events ORDER BY rowid DESC LIMIT 1").fetchone()
        return row["event_id"]

    def event(self, eid):
        return dict(self.db.execute("SELECT * FROM proactive_events WHERE event_id=?", (eid,)).fetchone())

    async def wait(self, condition, seconds=10, *, renew=True):
        async with asyncio.timeout(seconds):
            while not condition():
                if renew:
                    if time.monotonic() >= self.next_tick:
                        self.policy.tick()
                        self.next_tick = time.monotonic() + 5
                    self.pulse()
                await asyncio.sleep(.04)

    async def join(self):
        await self.wait(self.driver.task.done, 42)
        if not self.driver.task.cancelled():
            await self.driver.task

    async def revoke(self, action):
        if action == "pause":
            self.change({"pause_minutes":60})
        elif action == "disable":
            self.change({**self.basic, "enabled":False})
        elif action == "service_disable":
            service = self.core.settings
            await self.core.command(dict(method="service_disable", **service.scope, request_key=new_id(),
                                         expected_revision=service.status()["revision"]))
            await service.transition
            assert not self.core.live.enabled and self.policy.settings(self.scope)["grant_id"] is None
        elif action == "source_forget":
            self.core.store.memory.review(self.scope.character_id,self.memory,new_id(),
                                          dict(action="forget",expected_version=1))
        elif action == "role_archive":
            await self.core.command(dict(method="character_archive",character_id=self.scope.character_id,
                                         expected_version=self.core.store.identity.get(self.scope.character_id)["version"]))
        elif action == "local":
            self.change(self.basic)
        elif action == "dnd":
            now = self.policy.calendar(now_ms())
            minute = now.hour*60 + now.minute
            self.enable(quiet_start=(minute-1)%1440,quiet_end=(minute+2)%1440)
        elif action == "interaction":
            self.delivery("presence",available=False)
        elif action == "scope":
            self.delivery("retire")
        elif action == "lease":
            self.policy.presence.lease_until = self.policy.monotonic()
            self.policy.tick()
        elif action == "ttl":
            with self.db:
                self.db.execute("UPDATE proactive_events SET expires_at=? WHERE status='pending'", (now_ms(),))
            self.policy.tick()
        elif action == "reset":
            preview = self.core.store.conversations.reset_preview(self.scope)
            self.core.store.conversations.write(RESET,dict(self.scope._asdict(),request_key=new_id(),
                **{k:v for k,v in preview.items() if k.startswith("expected_")}),self.core.store.withdraw_queued)
        elif action == "archive":
            self.core.store.conversations.set_state(self.scope,"archived",self.core.store.withdraw_queued)
        elif action == "permission":
            with self.db:
                self.db.execute("UPDATE characters SET permission_version=permission_version+1 WHERE id=?",
                                (self.scope.character_id,))
        elif action == "user":
            self.accepted_at = time.monotonic()
            self.user_op = new_id()
            accepted = await self.core.command(dict(method="submit", operation=self.user_op, text="explicit-turn",
                                                     **self.scope._asdict()))
            assert accepted["turn_state"] == "queued"
            self.accept_ms = round((time.monotonic()-self.accepted_at)*1000, 2)
            assert self.accept_ms < 1000
        elif action == "credential":
            os.environ["AETHERIA_TRIAL_KEY"] += "-rotated"
        elif action == "route":
            path = self.core.config.state/"live-route.json"
            path.write_bytes(path.read_bytes()+b" ")
        else:
            raise AssertionError(action)


@asynccontextmanager
async def scenario(dsh, categories=BASE_CATEGORIES):
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        config = configure(root,endpoint,calls=8,categories=categories)
        endpoint.responder = lambda text, _: SPEAK if "scheduled_check_in" in text else "ordinary reply"
        with patch.dict(os.environ,{config["credential_ref"]:endpoint.key}), closing(Store(root/"core.sqlite")) as store:
            char = store.identity.create(dict(display_name="A22-name",description="PRIVATE-DESCRIPTION",language="zh"))
            scope = store.conversations.scope(char["character_id"], store.conversations.create(char["character_id"])["conversation_id"])
            core = Core(SimpleNamespace(adapter="live",state=root,node=shutil.which("node"),dsh=dsh,
                         provider_port=None, fixture_faults=False, persona_context=False,social_context=False),store)
            core.settings.boot()
            try:
                await asyncio.wait_for(core.runtime_started.wait(),18)
                assert core.runtime_state == "ready"
                yield Scenario(core,endpoint,scope)
            finally:
                await core.generation_driver.stop()
                core.runtime.cancel()
                await asyncio.gather(core.runtime,return_exceptions=True)


async def race(dsh, point, action):
    async with scenario(dsh, PERSONA_CATEGORIES if action == "source_forget" else BASE_CATEGORIES) as s:
        if action == "source_forget":
            s.memory = seed(s)
            s.enable(["expression_style","interaction_preference"])
        else:
            s.enable()
        eid = s.due()
        text = s.driver.current(s.event(eid))[0]
        if point == "before_fetch":
            prompt = DSHAdapter.proactive_prompt
            async def pause(adapter,*args):
                await s.revoke(action)
                return await prompt(adapter,*args)
            with patch.object(DSHAdapter,"proactive_prompt",pause):
                s.driver.launch()
                await s.join()
        else:
            if point in ("before_text","half_stream"):
                reached, gate = Event(), Event()
                def chunks():
                    if point == "half_stream":
                        yield '{"kind":"speak",'
                    reached.set()
                    gate.wait(12)
                    yield '"text":"迟到。"}' if point == "half_stream" else SPEAK
                s.endpoint.streams[text] = chunks
            s.driver.launch()
            if point in ("before_text","half_stream"):
                try:
                    await s.wait(reached.is_set)
                    assert s.event(eid)["message"] is None and not s.delivery("claim",event_id=eid)
                    # The receiver is held at a known stream boundary, independently of Core event polling.
                    await s.revoke(action)
                    await s.wait(s.driver.task.done,8,renew=False)
                finally:
                    gate.set()
            else:
                await s.join()
                assert s.event(eid)["message"] == "你好呀。"
                if point in ("before_draw","displayed"):
                    assert s.delivery("claim",event_id=eid)["status"] == "claimed"
                if point == "displayed":
                    s.delivery("settle",event_id=eid,action="displayed",stages=STAGES)
                await s.revoke(action)
                s.delivery("validate",event_id=eid)
        if action == "user":
            await s.wait(lambda:s.core.store.get(s.user_op)["turn_state"]=="completed")
            assert s.endpoint.requested["explicit-turn"] == 1
        row = s.event(eid)
        assert row["status"] in ("expired","suppressed"),row
        assert not s.delivery("claim",event_id=eid)
        attempts = s.db.execute("SELECT count(*),count(sent_at) FROM proactive_attempts").fetchone()
        assert attempts[0] == 1 and attempts[1] == s.endpoint.requested[text] == int(point!="before_fetch")
        assert not s.endpoint.discovery_requests
        return dict(point=point,action=action,outcome=row["outcome"],admissions=1,proactive_http=attempts[1],
                    user_accept_ms=getattr(s,"accept_ms",None),ordinary_http=s.endpoint.requested["explicit-turn"])


def seed(s):
    store, char = s.core.store, s.scope.character_id
    _, peer = new_conversation(store,"OTHER-ROLE")
    source(store,peer,"cross","OTHER-HISTORY",reply="OTHER-REPLY")
    source(store,s.scope,"private","PRIVATE-CHAT",reply="PRIVATE-REPLY")
    for i in range(2):
        event = source(store,scopes_card(store,char),f"observation-{i}","我观察到你先给短结论再解释")
        candidate = store.memory.extract(char,event)["candidate_id"]
    memory = store.memory.review(char,candidate,"accept",dict(action="accept",expected_version=1))["memory_id"]
    candidate = store.persona.evaluate(char,memory,1,1,1)["candidate_id"]
    store.persona.control(char,"growth",dict(action="accept",candidate_id=candidate,
                          expected_candidate_version=1,expected_persona_version=1))
    store.persona.control(char,"manual",dict(action="edit",field_id="interaction_preference",
                          expected_persona_version=2,value=dict(value="A22-style",scene="A22-scene")))
    return memory


async def persona(dsh, categories, optional, mutation):
    async with scenario(dsh,categories) as s:
        memory = seed(s)
        fields = ["expression_style","interaction_preference"]
        if optional and not s.core.live.persona_enabled:
            try:
                s.enable(fields)
            except Rejected:
                pass
            else:
                raise AssertionError("base route accepted personality fields")
        s.enable(fields if optional and s.core.live.persona_enabled else [])
        assert not s.endpoint.requests
        eid = s.due()
        s.driver.launch()
        await s.join()
        payload, = s.endpoint.requests
        message, = payload["messages"]
        block, = message["content"]
        doc = json.loads(block["text"])
        assert set(doc) == ({"trigger","display_name","language","persona"} if optional and s.core.live.persona_enabled
                            else {"trigger","display_name","language"})
        assert doc["trigger"] == "scheduled_check_in" and doc["display_name"] == "A22-name" and doc["language"] == "zh"
        assert payload["system"] == INSTRUCTION and payload["max_tokens"] == 128 and not payload.get("tools")
        evidence = s.db.execute("SELECT input_hash FROM proactive_attempts WHERE event_id=?",(eid,)).fetchone()[0]
        assert sha256((payload["system"]+"\0"+block["text"]).encode()).hexdigest() == evidence
        if "persona" in doc:
            assert {item["field"]:item["value"] for item in doc["persona"]} == {
                "expression_style":"先给短结论","interaction_preference":"A22-style"}
            assert all(item.keys() == {"field","value","scene"} for item in doc["persona"])
            change = dict(action=mutation,expected_version=1)
            if mutation == "correct":
                change["content"] = "我观察到你先给短结论再解释"
            s.core.store.memory.review(s.scope.character_id,memory,"invalidate",change)
            assert not s.delivery("claim",event_id=eid)
            assert s.event(eid)["outcome"] == "input_changed"
            s.due()
            s.driver.launch()
            await s.join()
            later = json.loads(s.endpoint.requests[-1]["messages"][0]["content"][0]["text"])
            assert [i["field"] for i in later["persona"]] == ["interaction_preference"]
        return dict(route=categories,optional=optional,mutation=mutation,http=len(s.endpoint.requests),
                    input_hash=evidence,body=payload)


async def failure(dsh, reason):
    async with scenario(dsh) as s:
        s.enable()
        eid = s.due()
        text = s.driver.current(s.event(eid))[0]
        if reason in ("service","authentication"):
            s.endpoint.failures[text] = (503 if reason == "service" else 401,"private-fixture-error")
        else:
            s.endpoint.hold(text,before_text=True)
        start = time.monotonic()
        s.driver.launch()
        await s.join()
        elapsed = time.monotonic()-start
        row = s.event(eid)
        assert row["message"] is None and row["status"] == "suppressed" and row["outcome"] in ("generation_failed","timeout"), row
        assert s.driver.review(s.scope)["used"] == 1 and len(s.endpoint.requests) == 1
        assert not s.delivery("claim",event_id=eid)
        return dict(failure=reason,settlement=row["outcome"],elapsed=elapsed,admissions=1,proactive_http=1)


async def main(dsh, output):
    cases = [("before_fetch",s) for s in ("pause","user","reset","credential","route","service_disable")]
    cases += [("before_text",s) for s in ("disable","archive","role_archive","permission","user","lease")]
    cases += [("half_stream",s) for s in ("interaction","dnd","scope","reset","ttl","user","source_forget","service_disable")]
    cases += [("terminal","local"),("before_draw","pause"),("displayed","user")]
    with output.open("x", buffering=1) as stream:
        for failure_mode in ("service", "authentication", "timeout"):
            print(json.dumps(await failure(dsh,failure_mode)),file=stream)
        for point,action in cases:
            report = await race(dsh,point,action)
            print(json.dumps(report),file=stream)
        for categories in (BASE_CATEGORIES,MEMORY_CATEGORIES,PERSONA_CATEGORIES,COMBINED_CATEGORIES):
            for optional in (False,True):
                report = await persona(dsh,categories,optional,"forget" if categories==PERSONA_CATEGORIES else "correct")
                print(json.dumps(report,ensure_ascii=False),file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    asyncio.run(main(args.dsh.resolve(),args.output))
