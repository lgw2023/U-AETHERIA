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


def matrix(pet, endpoint, core, scope, out, visible, interval, model, assets):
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

    if assets:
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
            event = display("missing-work-E07","E01",{"wording","expression"})
            assert cases[-1]["native"]["visual"]["fallback"]
            action(pet,"close")
            received(pet,event,"closed")
        assert len(endpoint.requests)==3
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
        display("both","认真",{"wording","expression"})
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
