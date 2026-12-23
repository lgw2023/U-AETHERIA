"""Exercise the unmodified Core, SDK, SQLite receipts and a loopback provider."""
import asyncio
from datetime import timedelta
from threading import Event
import json
from pathlib import Path
import sys
from unittest.mock import patch

from aetheria_m0 import care, care_contract as contract
from aetheria_m0.identity import new_id, now_ms
from aetheria_m0.conversation import RESET, RESET_PREVIEW, CONVERSATION_WRITES
from m0.tests.typed_memory_integration import call
from aetheria_m0.proactive import STAGES
from m0.tests import batch_memory_integration as batch
from m0.tests.model_gateway_integration import cognition, submit, completed
from m0.tests.test_memory import scopes_card


async def scenario(s, realtime):
    driver, policy = s.core.continuous, s.policy
    clock = now_ms() + 500
    driver.clock = s.core.store.cognitive.clock = s.core.store.cognition_clock = policy.clock = lambda: clock
    options = dict(limit=600, categories={k: dict(auto=True, chat=True) for k in ("preference", "plan", "people")})
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    preview = cognition(s, "evolution_review", **options)
    cognition(s, "evolution_authorize", **options, review=preview["review"])

    def enable():
        current = policy.status(s.scope)["care"]
        assert current["review"]
        s.change(dict(care=True, review=current["review"]))
        assert policy.status(s.scope)["care"]["enabled"]
    enable()

    def pulse(ready=True):
        return s.delivery("presence", available=True, cognition_idle=True, care_ready=ready)

    async def chat(text):
        s.endpoint.responder = lambda *_: "天文台见。" if realtime == "spoken" and text.startswith("午后") else "先留些空。\n\n让主声出来。"
        await completed(s, await submit(s, text))
        return s.endpoint.archives[text]

    async def step():
        last = driver.batches.task
        driver.tick()
        task = driver.batches.task
        assert task is not last
        await asyncio.wait_for(task, 15)
        row = s.db.execute("SELECT * FROM memory_batches WHERE state<>'review_sent' ORDER BY rowid DESC LIMIT 1").fetchone()
        assert row["state"] in ("done", "care_done", "reflected"), dict(row)
        return row["state"]

    pulse()
    text = "我明天下午三点要去参观天文台。配乐需要一开始就铺满吗？"
    with patch("aetheria_m0.identity.time") as simulated:
        simulated.time_ns.return_value = clock * 1_000_000
        await chat(text)
    clock += 46000
    observed = []
    def respond(text, archive):
        data = json.loads(text)
        observed.append(data)
        if type(data) is list:
            if "claim" in data[0]:
                return json.dumps(dict(schema="memory_fidelity_v2", reviews=[
                    dict(id=r["id"], reason="verified", verdict="pass") for r in data]))
            plan = dict(source=1, stance="event", basis="explicit", content="我明天下午三点要去参观天文台",
                        actor="owner", object="天文台", action="参观", time_quote="明天", phase="planned")
            return json.dumps(dict(schema=batch.SCHEMA, items=[plan]))
        if "assistant" in data and "day" in data:
            return json.dumps(dict(schema="care_mention_v1", quote="天文台" if realtime != "opening" else None))
        if "assistant" in data:
            assert "主声" in data["assistant"]
            return json.dumps(dict(schema="reply_status_v1", addressed=True, topic="配乐需要一开始就铺满吗"))
        assert "主声" not in str(data)
        if "original" in data:
            return json.dumps(dict(schema="care_calendar_v1", state="open", time="15:00", time_quote="下午三点",
                                   remind=None, remind_quote=None, topic="天文台"))
        if "phase" in data and data["phase"] == "today":
            assert data["local_date"] == data["event_date"] and data["spoken_days_ago"] == 1
            assert data["spoken_relation"] == "昨天"
            if "draft" in data:
                assert "required_verbatim" not in data
            else:
                assert data["required_verbatim"] == ["15:00", "天文台"]
        if "draft" in data:
            return '{"schema":"care_audit_v1","pass":true}'
        if "phase" in data:
            return json.dumps(dict(kind="speak", text="提醒一下，15:00 去天文台。"))
        return json.dumps(dict(schema="companionship_v1", summary="误判话题尚未回应", mood="joy", positive=False,
                               proposal=None, corrections=dict(expression_style=False, interaction_preference=False)))

    s.endpoint.responder = respond
    assert await step() == "done"
    plan, = care.plans(s.core.store, s.scope, clock)
    if realtime in ("fence", "malformed"):
        async def fail_once(key, binding, prompt, text, guard):
            assert prompt == contract.CALENDAR
            if realtime == "fence":
                await asyncio.sleep(2.05)
            guard()
            if key.startswith("format2_"):
                assert "顶层结构" in text
                return respond(text.split("\n", 1)[1], None)
            if key.startswith("format1_"):
                assert "JSON 无法解析" in text
                return "{}"
            return "{"
        with patch.object(s.core.gateway, "messages", fail_once):
            driver.tick()
            await driver.batches.task
        rows = s.db.execute("SELECT state,sent_at FROM memory_batches ORDER BY rowid DESC LIMIT 3").fetchall()
        if realtime == "fence":
            assert tuple(rows[0]) == ("care_fence", None)
            assert not care.decision(s.db, s.scope, plan)
            assert await step() == "care_done"
        else:
            assert list(map(tuple, rows)) == [("format_sent", clock)] * 2 + [("care_done", clock)]
        assert care.decision(s.db, s.scope, plan)["state"] == "open"
        assert not policy.care.calendar(s.scope, clock)
        print(realtime, "recovered under a fresh budgeted admission")
        return
    if realtime == "isolation":
        from aetheria_m0.care_worker import calendar_key
        from aetheria_m0.batch_memory import day
        stale = dict(plan, proof="other-plan")
        g = driver.grant(driver.current())
        cutoff = care.latest(s.db, s.scope)
        with s.db:
            s.db.execute("INSERT INTO memory_batches VALUES(?,?,?,?,?,?,?,?)",
                (calendar_key(stale, cutoff), g["id"], g["binding_hash"], care.MODEL, day(clock), clock, clock, "failed"))
        with patch.object(care, "plans", lambda *_: (stale, plan)):
            assert await step() == "care_done"
            assert care.decision(s.db, s.scope, plan)["state"] == "open"
            assert not care.decision(s.db, s.scope, stale)
        print("Failed plan never suppresses next independent review")
        return
    assert await step() == "care_done"
    assert await step() == "reflected"
    assert await step() == "care_done"
    note = json.loads(s.db.execute("SELECT reason FROM evolution_candidates WHERE extractor='experience_v1'").fetchone()[0])
    assert "已回应" in note["summary"] and "尚未" not in note["summary"]
    print("Owner-only calendar and reflection, isolated response status OK", flush=True)
    target = scopes_card(s.core.store, s.scope.character_id)
    cognition(s, "switch", next_conversation_id=target.conversation_id)
    s.delivery("retire")
    s.scope = target
    clock = plan["midnight"] + (14*60+40)*60000
    if realtime in ("opening", "spoken", "owner"):
        with patch("aetheria_m0.identity.time") as simulated:
            simulated.time_ns.return_value = clock * 1_000_000
            doc = await chat("天文台那事我还记得。" if realtime == "owner" else "午后好，来聊几句。")
        assert doc["care"]["topic"] == "天文台" and doc["care"]["phase"] == "today", doc
        assert not care.choose(policy, s.scope, clock)
        token = care.identity(plan)
        assert not care.read(s.db, s.scope, "offer/" + token)
        s.endpoint.responder = respond
        assert await step() == "care_done"
        assert bool(care.read(s.db, s.scope, "offer/" + token)) == (realtime != "opening")
        if realtime == "opening":
            assert await step() == "care_done"
            assert care.choose(policy, s.scope, clock)
        print(realtime, "only a verified mention spends the opening")
        return
    pulse(False)
    assert not policy.care.bubble(s.scope, clock)
    pulse()
    assert policy.care.bubble(s.scope, clock)
    if realtime in ("reset", "forget", "revoke", "update"):
        started, release = Event(), Event()
        def delayed(text, archive):
            started.set()
            release.wait(8)
            return respond(text, archive)
        s.endpoint.responder = delayed
        driver.tick()
        task = driver.batches.task
        try:
            assert await asyncio.to_thread(started.wait, 5)
            if realtime == "reset":
                preview = await call(s, RESET_PREVIEW)
                fields = {k: preview[k] for k in CONVERSATION_WRITES[RESET] - {"request_key"}}
                await s.core.command(dict(method=RESET, request_key=new_id(), **fields))
            elif realtime == "forget":
                await call(s, "memory_review", target_id=plan["mid"], request_key=new_id(),
                           change=dict(action="forget", expected_version=1))
            elif realtime == "update":
                detail = care.typed_memory.closure(driver.memory, s.scope[:2], 1, plan["mid"], 1)[plan["mid"], 1]
                await call(s, "memory_review", target_id=plan["mid"], request_key=new_id(), change=dict(
                    action="correct", expected_version=1, typed=dict(stamp=detail["stamp"], parents=[], people={},
                    payload=dict(detail["payload"], content=detail["payload"]["content"]+"。"))))
            else:
                await call(s, "cognition_revoke", revision=cognition(s, "status")["revision"])
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
            assert task.cancelled() and not policy.open_event()
        finally:
            release.set()
        print(realtime, "aborted before delivery")
        return
    if realtime == "audit":
        def reject(text, archive):
            if "draft" in json.loads(text):
                return '{"schema":"care_audit_v1","pass":false}'
            if "phase" in json.loads(text):
                return '{"kind":"speak","text":"恭喜你 15:00 去天文台一切顺利！"}'
            return respond(text, archive)
        s.endpoint.responder = reject
        await step()
        assert not policy.open_event()
        print("Assumed outcome rejected")
        return
    if realtime == "followup":
        clock += 86400000
        pulse()
    assert await step() == "care_done"
    if realtime == "crash":
        policy.boot()
        assert not policy.open_event() and not care.choose(policy, s.scope, clock, opening=True)
        enable()
        clock += 86400000
        assert not care.choose(policy, s.scope, clock)
        print("Uncertain delivery across restart not retried")
        return
    event = pulse()["event_id"]
    result = s.delivery("claim", event_id=event)
    assert result["care"] and "天文台" in result["message"]
    assert s.delivery("validate", event_id=event)["valid"]
    assert s.delivery("settle", event_id=event, action="displayed", stages=STAGES)["status"] == "displayed"
    if realtime == "pause":
        assert s.delivery("settle", event_id=event, action="care_pause", stages=[])["outcome"] == "care_pause"
        assert policy.status(s.scope)["care"]["paused"]
        assert not care.active(s.db, s.scope, clock)
        print("Global pause OK")
        return
    if realtime == "later":
        assert s.delivery("settle", event_id=event, action="care_later", stages=[])["outcome"] == "care_later"
        assert not care.choose(policy, s.scope, clock)
        clock += 86400000
        follow = care.choose(policy, s.scope, clock)[0]
        assert follow["phase"] == "followup"
        from datetime import date
        assert (date.fromisoformat(follow["event_date"])-date.fromisoformat(follow["spoken_date"])).days == 1
        assert (date.fromisoformat(follow["local_date"])-date.fromisoformat(follow["event_date"])).days == 1
        assert follow["spoken_days_ago"] == 2 and follow["spoken_relation"] == "前天"
        assert follow["event_relation"] == "昨天的计划"
        print("Snooze respects cooldown, no late reminder")
        return
    if realtime == "followup":
        policy.boot()
        clock += 4 * 3600000
        assert not care.choose(policy, s.scope, clock, opening=True)
        print("One next-day check only")
        return
    assert s.delivery("settle", event_id=event, action="care_stop", stages=[])["outcome"] == "care_stop"
    enable()
    policy.boot()
    clock += 86400000
    assert not care.choose(policy, s.scope, clock, opening=True)
    print("Cross-window bubble, quiet while busy, stop, restart and reauthorization OK", flush=True)


if __name__ == "__main__":
    with patch.object(batch, "scenario", scenario):
        for mode in ("fence", "malformed", "opening", "owner", "spoken", "isolation", False, "forget", "reset", "revoke", "update", "audit", "crash", "later", "pause", "followup"):
            asyncio.run(batch.main(Path(sys.argv[1]), mode))
