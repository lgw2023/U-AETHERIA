"""Native A5 → A24 → local presentation preflight in an isolated loopback profile."""
import json
import sqlite3
from contextlib import closing

from history_window_acceptance import save
from memory_acceptance import act, memory
from persona_review_acceptance import chat_turn
from quick_chat_acceptance import control, open_chat


def social(pet, action="inspect", **fields):
    row = control(pet, "social", social=action, **fields)["social"]
    for _ in range(30):
        if not row.get("busy"):
            return row
        row = control(pet, "social", social="inspect")["social"]
    raise AssertionError(row)


def preflight(pet, endpoint, scope, out):
    chat_scope = dict(character_id=scope.character_id, conversation_id=scope.conversation_id)
    assert open_chat(pet)["scope"] == chat_scope
    sentences = ["我们一起核对了分工，也都完成了约定的任务", "我们核对过分工，也都按约定完成了任务", "我们一起完成了阅读计划"]
    for i, text in enumerate(sentences):
        chat_turn(pet, endpoint, chat_scope, text, out if i == 0 else None)
    first = act(pet, "open")
    for texts in (sentences[:2], sentences[2:]):
        candidates = []
        for text in texts:
            index, = [i for i, entry in enumerate(first["sources"]) if entry.endswith("　" + text)]
            memory(pet, "source", index=index)
            candidates.append(act(pet, "extract")["target"])
        assert candidates[0] and len(set(candidates)) == 1
        assert "已接受" in act(pet, "accept")["notice"]
    memory(pet, "close")
    initial = social(pet, "open")
    assert not any(item["enabled"] for item in initial["state"]["settings"].values())
    reviews = []
    for index, domain in enumerate(("relationship","emotion")):
        row = social(pet, "domain", index=index)
        assert row["count"] == 1, row
        sources = social(pet, "sources")["items"]
        assert len({r["turn_id"] for r in sources}) == 2-index
        assert {r["source_excerpt"] for r in sources} == set(sentences[2:] if index else sentences[:2])
        social(pet, "list", index=0)
        proposed = social(pet, "evaluate")
        assert proposed["count"] == 1 and proposed["items"][0]["status"] == "pending", proposed
        accepted = social(pet, "accept")["state"]
        assert accepted[domain]["version"] == 1
        assert not accepted["settings"][("wording","expression")[index]]["enabled"]
        enabled = social(pet, "use")["state"]
        assert enabled["settings"][("wording","expression")[index]]["enabled"]
        audit = social(pet, "list", index=2)
        assert audit["items"][-1]["action"] == "accept"
        reviews.append(dict(sources=sources, candidate=proposed["items"][0], state=accepted[domain], audit=audit["items"]))
    social(pet,"close")
    control(pet,"close")
    assert len(endpoint.requests) == 3
    save(out/"social-reviews.json",dict(scope=chat_scope,reviews=reviews,explicit_http=3,management_http=0))


def verify_image(core, image):
    with closing(sqlite3.connect(f"file:{core}/core.sqlite?mode=ro",uri=True)) as db:
        row = db.execute("SELECT frozen,visual FROM proactive_social WHERE event_id=?", (image["event_id"],)).fetchone()
    frozen, visual = map(json.loads,row)
    assert visual == image["visual"] and visual["digest"] == image["digest"]
    assert frozen["wording"]["state"] == "shared_coordination" and frozen["expression"]["state"] == "engaged"
    assert image["message"] == "想一起理理思路吗？我在。" and visual["resource"] == "default/认真"
    return frozen


def matrix(pet, endpoint, core, scope, out, visible, interval, model, assets, idle, before_draw=False):
    from uuid import uuid4
    from unittest.mock import patch
    from base_expressions import ExpressionPackage
    from aetheria_m0.proactive_generation import INSTRUCTION
    from local_app_acceptance import until
    from proactive_acceptance import action, metrics, place, received, settings, wait_display
    from quick_chat_acceptance import ipc

    place(pet, visible, out)
    preflight(pet, endpoint, scope, out)
    settings(pet, "open", lambda row: bool(row["settings"]))
    after = pet.runtime.sequence
    action(pet, "save", enabled=True, frequency=0, model=model, budget=2)
    action(pet, "consent")
    pet.wait(lambda r: r["kind"] == "proactive_settings" and r["settings"].get("enabled"), after)
    if idle:
        after = pet.runtime.sequence
        action(pet,"context_grant")
        action(pet,"consent")
        pet.wait(lambda r:r["kind"]=="proactive_settings" and r["context_enabled"],after)
    action(pet, "hide_settings")
    cases = []

    def display(tag, expression, purposes):
        nonlocal after
        image, ack = wait_display(pet, core, after, interval + 38, expression=expression)
        event = image["event_id"]
        with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            frozen, visual = map(json.loads,db.execute("SELECT frozen,visual FROM proactive_social WHERE event_id=?",
                                                       (event,)).fetchone())
        assert set(frozen) == set(purposes) and ack["result"]["event_id"] == event
        assert visual == ack["result"]["visual"] == image["visual"]
        if "wording" in frozen:
            assert image["message"] == "想一起理理思路吗？我在。"
        after = pet.runtime.sequence
        cases.append(dict(case=tag,native=image,receipt=ack,frozen=frozen))
        save(out/"social-matrix.json",cases)
        return event

    def edit(domain, command):
        open_chat(pet)
        social(pet,"open")
        social(pet,"domain",index=int(domain=="emotion"))
        row = social(pet,command)
        social(pet,"refresh")
        social(pet,"close")
        control(pet,"close")
        return row["state"]

    if idle:
        import os
        import subprocess
        import time
        from proactive_acceptance import ledger

        def activity(name):
            fd = os.open(out/"fixture.fifo",os.O_WRONLY | os.O_NONBLOCK)
            with os.fdopen(fd,"w") as fifo:
                fifo.write(name+"\n")
            return until(lambda:ipc(core,"proactive_status",**scope._asdict())["context"]["state"],
                         lambda state:state==name or name=="active" and state=="resumed")
        helper = until(lambda:ipc(core,"status")["perception_helper_pids"].get("idle_state"),bool)
        observations = []

        def sample_helper(phase):
            status = ipc(core, "status")
            assert status["perception_helper_pids"] == {"idle_state":helper}
            resources = subprocess.check_output(["ps","-p",str(helper),"-o","pcpu=,rss="], text=True).split()
            observations.append(dict(phase=phase, time=time.time(), pid=helper, cpu_pct=float(resources[0]),
                                     rss_kib=int(resources[1]), metrics=status["idle_metrics"]))

        activity("idle")
        sample_helper("idle")
        until(lambda:ledger(core),lambda rows:any(r["outcome"]=="context_idle" for r in rows),interval+20)
        next_due = ipc(core,"proactive_status",**scope._asdict())["settings"]["next_due"]
        time.sleep(max(0,next_due/1000-time.time()-1))
        after = pet.runtime.sequence
        activity("active")
        sample_helper("resumed")
        event = display("resumed-with-emotion","认真",{"expression"})
        assert cases[-1]["native"]["message"]=="欢迎回来，有空的话聊一会儿？"
        activity("idle")
        until(lambda:metrics(pet),lambda r:not r["tip_visible"],10)
        closed, = [r for r in ledger(core) if r["event_id"]==event]
        assert closed["outcome"]=="context_idle"
        sample_helper("withdrawn")
        settings(pet,"open",lambda r:bool(r["settings"]))
        settings(pet,"context_revoke",lambda r:r["context_revoked"])
        assert not ipc(core,"status")["perception_helper_pids"] and len(endpoint.requests)==3
        until(lambda:subprocess.run(["ps","-p",str(helper),"-o","pid="], capture_output=True).returncode,
              lambda code:code==1, 10)
        save(out/"helper.json",dict(helper=helper,retired=True,withdrawal=closed,resources=observations,
                                    explicit_http=3,proactive_http=0))
    elif assets:
        for outfit in ("base","work"):
            pet.send("outfit/apply/"+outfit,lambda r:r["kind"]=="outfit_display" and
                     r["state"]["active"]["ticket"]["outfit_id"]==outfit)
            after = pet.runtime.sequence
            pet.runtime.actions.append("workshop_resume")
            event = display(outfit,"E07",{"wording","expression"})
            assert cases[-1]["native"]["visual"]["resource"] == outfit+"/E07"
            action(pet,"close")
            received(pet,event,"closed")
            after = pet.runtime.sequence
        original = ExpressionPackage.image
        def missing(pack, code):
            if pack.outfit == "work" and code == "E07":
                raise FileNotFoundError("isolated unavailable E07")
            return original(pack, code)
        with patch.object(ExpressionPackage,"image",missing):
            event = display("missing-work-E07","W01",{"wording","expression"})
            assert cases[-1]["native"]["visual"]["fallback"]
            action(pet,"close")
            received(pet,event,"closed")
        assert len(endpoint.requests)==3
    elif before_draw:
        from threading import Event
        from proactive_acceptance import ledger
        from workshop_link import WorkshopLink

        assert model
        entered, release = Event(), Event()
        original = WorkshopLink.companion
        target = []

        def hold_draw(link, method, body):
            if method == "proactive_validate" and not entered.is_set():
                target.append(body["event_id"])
                entered.set()
                assert release.wait(10)
            return original(link, method, body)

        with patch.object(WorkshopLink, "companion", hold_draw):
            try:
                assert entered.wait(interval + 30)
                state = ipc(core, "social_apply", owner_id=scope.owner_id, character_id=scope.character_id,
                            permission_version=1, request_key=uuid4().hex, domain="emotion",
                            change=dict(action="stop", expected_version=1))
                assert state["version"] == 2
            finally:
                release.set()
        event, = target
        rows = until(lambda: ledger(core), lambda items: any(
            r["event_id"] == event and r["status"] == "suppressed" for r in items))
        row = next(r for r in rows if r["event_id"] == event)
        assert row["outcome"] == "social_state_changed" and row["displayed_at"] is None
        assert not metrics(pet)["assignments"] and not metrics(pet)["tip_visible"]
        with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
            frozen, visual = db.execute("SELECT frozen,visual FROM proactive_social WHERE event_id=?", (event,)).fetchone()
            admissions = db.execute("SELECT count(*) FROM proactive_attempts WHERE event_id=?", (event,)).fetchone()[0]
        assert set(json.loads(frozen)) == {"expression"} and visual is None and admissions == 1
        model_requests = [req for req in endpoint.requests if req.get("system") == INSTRUCTION]
        assert len(model_requests) == 1 and len(endpoint.requests) == 4
        save(out/"before-draw.json", dict(event=row, frozen=json.loads(frozen), visual=visual,
            assignments=0, proactive_http=len(model_requests), explicit_http=3, admissions=admissions,
            requests=model_requests))
    elif model:
        event = display("model-with-local-expression","认真",{"expression"})
        result = ipc(core,"social_apply",owner_id=scope.owner_id,character_id=scope.character_id,
                     domain="emotion",permission_version=1,request_key=uuid4().hex,change=dict(action="stop",expected_version=1))
        assert result["version"] == 2
        until(lambda:metrics(pet),lambda row:not row["tip_visible"],10)
        bodies = [r for r in endpoint.requests if r.get("system")==INSTRUCTION]
        assert len(bodies)==1 and len(endpoint.requests)==4
        msg, = bodies[0]["messages"]
        assert json.loads(msg["content"][0]["text"]) == dict(trigger="scheduled_check_in",display_name="合成陪伴角色",language="zh")
        save(out/"native-model-wire.json",dict(event_id=event,requests=bodies,explicit=3,withdrawn=True))
    else:
        from proactive_acceptance import ledger

        priority = {}
        for name in ("manual", "still", "expressions"):
            event = display("before-" + name, "认真", {"wording","expression"})
            if name == "manual":
                pet.select("惊讶", False)
            else:
                pet.window(name, name)
            until(lambda: metrics(pet), lambda row: not row["tip_visible"], 12)
            rows = until(lambda: ledger(core), lambda items: any(
                row["event_id"] == event and row["status"] == "suppressed" for row in items), 12)
            priority[name] = next(row for row in rows if row["event_id"] == event)
            if name == "manual":
                pet.runtime.actions.append("workshop_resume")
            else:
                pet.window(name, name)
            after = pet.runtime.sequence
        assert pet.window("reduce","reduce")["user_reduce_motion"]
        event = display("both-reduced-static","认真",{"wording","expression"})
        assert not pet.window()["workshop"]["playing"]
        priority["reduced_static"] = event
        save(out/"presentation-priority.json", priority)
        pet.window("reduce","reduce")
        assert not edit("relationship","use")["settings"]["wording"]["enabled"]
        display("emotion-only","认真",{"expression"})
        assert not edit("emotion","use")["settings"]["expression"]["enabled"]
        display("neither","自然微笑",set())
        assert edit("relationship","use")["settings"]["wording"]["enabled"]
        display("wording-only","自然微笑",{"wording"})
        assert edit("relationship","correct")["relationship"]["version"]==2
        display("corrected","自然微笑",set())
        assert edit("emotion","use")["settings"]["expression"]["enabled"]
        display("emotion-after-correction","认真",{"expression"})
        assert edit("emotion","stop")["emotion"]["validity"]=="stopped"
        event = display("stopped","自然微笑",set())
        action(pet,"close")
        received(pet,event,"closed")
        assert len(endpoint.requests)==3

        from memory_acceptance import review, seed
        chat_scope=dict(character_id=scope.character_id,conversation_id=scope.conversation_id)
        source=seed(core,chat_scope,"我们一起散完了步")
        candidate=ipc(core,"memory_extract",character_id=scope.character_id,allow=True,source_event_id=source)["candidate_id"]
        updated=review(core,scope.character_id,candidate,"update")
        assert updated["memory_version"]==2
        open_chat(pet)
        social(pet,"open")
        social(pet,"domain",index=1)
        social(pet,"evaluate")
        fresh=social(pet,"accept")["state"]["emotion"]
        assert fresh["state"]=="settled" and fresh["version"]==3
        social(pet,"close")
        control(pet,"close")
        after=pet.runtime.sequence
        event=display("newer-accepted-source","平静",{"expression"})
        change=review(core,scope.character_id,updated["memory_id"],"correct",version=2,content="共同完成：读书计划")
        until(lambda:metrics(pet),lambda r:not r["tip_visible"],10)
        with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            status=db.execute("SELECT status,outcome FROM proactive_events WHERE event_id=?",(event,)).fetchone()
        assert status==("suppressed","social_state_changed")
        review(core,scope.character_id,updated["memory_id"],"forget",version=change["version"])
        open_chat(pet)
        social(pet,"open")
        social(pet,"domain",index=1)
        audit=social(pet,"list",index=2)
        assert all(not item.get("evidence_refs") for item in audit["items"])
        social(pet,"close")
        control(pet,"close")
        assert len(endpoint.requests)==4
        save(out/"source-withdrawal.json",dict(event_id=event,source=source,memory=updated,fresh=fresh,
             withdrawn=status,audit=audit["items"],explicit_http=4,proactive_http=0))


def review_faults(pet, endpoint, core, scope, out):
    from threading import Event
    from unittest.mock import patch
    from memory_acceptance import seed, review
    from quick_chat import QuickChat
    from quick_chat_acceptance import ipc, inspect

    char = scope.character_id
    native_scope = dict(character_id=char,conversation_id=scope.conversation_id)
    peer = ipc(core,"character_create",profile=dict(display_name="合成陪伴角色"))["character_id"]
    other = ipc(core,"conversation_create",character_id=peer)["conversation_id"]
    for i in range(10):
        event = seed(core,native_scope,"我们一起核对了分工，也都完成了约定的任务")
        cid = ipc(core,"memory_extract",character_id=char,source_event_id=event,allow=True)["candidate_id"]
    review(core,char,cid,"accept")
    assert open_chat(pet)["scope"]==native_scope
    social(pet,"open")
    first = social(pet,"sources")
    second = social(pet,"next")
    ids = [i["turn_id"] for r in (first,second) for i in r["items"]]
    assert [first["count"],second["count"]]==[8,2] and len(set(ids))==10
    social(pet,"list",index=0)
    proposed = social(pet,"evaluate")["items"][0]
    original = QuickChat.handle
    lost = []
    async def drop(bridge,key,item):
        result = await original(bridge,key,item)
        if key=="social_apply" and not lost:
            lost.append(dict(key=item["request_key"],receipt=result))
            return {"error":"unavailable"}
        return result
    with patch.object(QuickChat,"handle",drop):
        row = social(pet,"reject")
    assert row["notice"]=="已核对原操作回执。" and row["state"]["relationship"]["version"]==0
    audit = social(pet,"list",index=2)
    assert len(audit["items"])==1 and audit["items"][0]["candidate_id"]==proposed["id"]
    social(pet,"list",index=0)
    social(pet,"use")
    social(pet,"close")
    control(pet,"character",id=peer)
    inspect(pet,lambda r:r["character_id"]==peer and not r["busy"])
    isolated=social(pet,"open")
    assert isolated["count"]==0 and not isolated["state"]["settings"]["wording"]["enabled"]
    social(pet,"close")
    control(pet,"character",id=char)
    inspect(pet,lambda r:r["character_id"]==char and not r["busy"])
    social(pet,"open")
    assert social(pet,"inspect")["state"]["settings"]["wording"]["enabled"]
    entered, release = Event(), Event()
    async def delayed(bridge,key,item):
        result = await original(bridge,key,item)
        if key=="social_page" and item["character_id"]==char and not entered.is_set():
            entered.set()
            release.wait(5)
        return result
    with patch.object(QuickChat,"handle",delayed):
        control(pet,"social",social="refresh")
        try:
            assert entered.wait(4)
            control(pet,"character",id=peer)
        finally:
            release.set()
    inspect(pet,lambda r:r["character_id"]==peer and not r["busy"])
    assert social(pet,"open")["state"]["character_id"]==peer
    social(pet,"close")
    control(pet,"close")
    v=ipc(core,"character_get",character_id=char)["version"]
    archived=ipc(core,"character_archive",character_id=char,expected_version=v)
    ipc(core,"character_restore",character_id=char,expected_version=archived["version"])
    restored = ipc(core,"social_status",character_id=char,owner_id=scope.owner_id)
    assert not restored["settings"]["wording"]["enabled"] and len(endpoint.requests)==10
    save(out/"review-faults.json",dict(pages=[first["count"],second["count"]],turns=ids,lost=lost,
         rejected=audit["items"],other=peer,other_conversation=other,restored=restored,explicit_http=10,management_http=0))
    open_chat(pet)
    control(pet,"character",id=char)
    inspect(pet,lambda r:r["character_id"]==char and not r["busy"])
    social(pet,"open")
    pending = []
    async def ambiguous(bridge,key,item):
        reply = await original(bridge,key,item)
        if key=="social_apply":
            pending.append(dict(key=item["request_key"],result=reply))
            return {"error":"unavailable"}
        if key=="social_receipt":
            return {"error":"unavailable"}
        return reply
    with patch.object(QuickChat,"handle",ambiguous):
        row=social(pet,"use")
        assert "待核对" in row["notice"] and row["state"]["settings"]["wording"]["enabled"]
    assert len(pending)==1
    return pending[0]


def recovered_review(pet, core, scope, original, out):
    from quick_chat_acceptance import ipc, inspect
    from pathlib import Path

    open_chat(pet)
    control(pet,"character",id=scope.character_id)
    inspect(pet,lambda r:r["character_id"]==scope.character_id and not r["busy"])
    row=social(pet,"open")
    assert row["notice"]=="已核对原操作回执。" and row["state"]["settings"]["wording"]["enabled"]
    result=ipc(core,"social_receipt",owner_id=scope.owner_id,character_id=scope.character_id,request_key=original["key"])
    assert result==original["result"] and row["state"]["settings"]["wording"]["version"]==result["version"]
    assert not list(Path(out).glob("social-*.plist"))
    save(out/"cold-receipt.json",dict(original=original,result=result,state=row["state"],notice=row["notice"]))
    social(pet,"close")
    control(pet,"close")
