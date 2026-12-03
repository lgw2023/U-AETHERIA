"""Native A25 selection, exact wire/manifest proof and steady-state residency."""
from contextlib import closing, nullcontext
import json
import sqlite3
import subprocess
import time

from aetheria_m0.assisted_claim import INSTRUCTION
from context_preview_acceptance import ask, basis
from history_window_acceptance import save
from memory_acceptance import act, memory, settled
from persona_review_acceptance import chat_turn
from proactive_acceptance import place
from quick_chat_acceptance import choose, control, ipc, open_chat
from workshop_residency import Recording

CASES = (
    ("比起美式，我现在更喜欢不加糖的拿铁。","preference.drink","比起美式，我现在更喜欢不加糖的拿铁",["比起美式","现在","不加糖"]),
    ("我睡前爱读短篇推理小说。","interest.reading","我睡前爱读短篇推理小说",["睡前"]),
    ("说到聊天，我偏爱先给一句简短结论。","preference.communication","说到聊天，我偏爱先给一句简短结论",[]),
)


def reply(text, archive):
    if archive is not None:
        return "synthetic reply"
    for quote, topic, value, qualifiers in CASES:
        if text == quote:
            return json.dumps(dict(kind="fact",topic=topic,quote=quote,value=value,qualifiers=qualifiers),ensure_ascii=False)
    return '{"kind":"no_candidate"}'


def preflight(pet, core, endpoint, scope, out):
    chat_scope = dict(character_id=scope.character_id, conversation_id=scope.conversation_id)
    assert open_chat(pet)["scope"] == chat_scope
    observations = []
    for index,(quote, topic, value, qualifiers) in enumerate(CASES):
        if index == 2:
            chat_scope = choose(pet, "合成陪伴角色")["scope"]
            assert chat_scope["conversation_id"] != scope.conversation_id
        source = "今天聊一件小事。" + quote
        chat_turn(pet,endpoint,chat_scope,source,out if not index else None)
        row = act(pet,"open")
        i, = [i for i,s in enumerate(row["sources"]) if s.endswith(source)]
        act(pet,"source",index=i)
        if not index:
            assert "未产生候选" in act(pet,"extract")["notice"]
        assert act(pet,"assist")["evidence"] == source
        memory(pet,"select_text",text=quote)
        count = len(endpoint.requests)
        row = act(pet,"preview")
        assert row["evidence"] == "固定指令\n"+INSTRUCTION+"\n\n准确选段\n"+quote, row
        if not index:
            act(pet,"authorize")
        assert len(endpoint.requests) == count
        act(pet,"confirm")
        row = settled(pet,lambda r: value in r["summary"] and quote in r["evidence"])
        assert topic in row["evidence"] and len(endpoint.requests)==count+1
        body = endpoint.requests[-1]
        assert body["system"] == INSTRUCTION and body["messages"] == [dict(role="user",content=[dict(type="text",text=quote)])]
        assert set(body)=={"model","stream","system","messages","max_tokens"}
        reviewed = act(pet,"accept")
        assert "接受" in reviewed["notice"], reviewed
        act(pet,"active")
        memory(pet,"keyword",text=value[-2:])
        row = act(pet,"search")
        assert value in row["summary"],row
        if index == 0:
            drink = row["target"]
        observations.append(dict(topic=topic,source=source,quote=quote,value=value,wire=body,memory=row["target"]))
        memory(pet,"close")
    # Same-character conversation B has never contained the drink statement.
    turn, _ = ask(pet,core,chat_scope,"拿铁有什么选择")
    assert not endpoint.archives["拿铁有什么选择"].get("memory")
    act(pet,"open")
    act(pet,"active")
    memory(pet,"keyword",text="拿铁")
    assert act(pet,"search")["target"] == drink
    act(pet,"recall")
    assert "已允许" in act(pet,"recall")["notice"]
    memory(pet,"close")
    question = "拿铁应该怎么点"
    turn, _ = ask(pet,core,chat_scope,question)
    assert endpoint.archives[question]["memory"] == [dict(type="fact",content=CASES[0][2])]
    native = basis(pet,turn,CASES[0][2])
    with closing(sqlite3.connect(core/"core.sqlite")) as db:
        meta = json.loads(db.execute("""SELECT b.metadata FROM context_builds b JOIN conversation_turns q
                                      ON b.session=q.context_session WHERE q.operation=?""",(turn["operation"],)).fetchone()[0])
        refs = meta["cognitive_manifest"]["included_refs"]["memory"]
        assert len(refs)==1 and refs[0]["memory_id"]==drink and refs[0]["recall_receipt"]
    save(out/"assisted-preflight.json",dict(observations=observations,recall=endpoint.requests[-1],
         refs=refs,native=native,source_conversation=scope.conversation_id,recall_conversation=chat_scope["conversation_id"]))


def run(opts, pet, endpoint, core, scope, out, visible, connection):
    frame = place(pet,visible,out)
    preflight(pet,core,endpoint,scope,out)
    row = act(pet,"open")
    for screen in range(frame["screens"]):
        row = act(pet,"measure",screen=screen)
        if subprocess.run([visible,str(frame["window_number"]),str(row["window"])],capture_output=True).returncode == 0:
            break
    else:
        raise AssertionError("No unobscured placement for memory window and pet")
    baseline = len(endpoint.requests)
    def counts():
        with closing(sqlite3.connect(core/"core.sqlite")) as db:
            return [db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in
                    ("extraction_attempts","live_admissions","proactive_attempts")]
    admitted = counts()
    services = pet.wait(lambda r:r["kind"]=="webkit_processes" and len(r["services"])==3)["services"]
    owners = dict(services)
    if connection:
        launch = connection.state()
        owners.update(bootstrap=launch["pid"],launcher=launch["launcher"])

    observer = nullcontext()
    if getattr(opts, "verified_geometry", False):
        from memory_relevance_visibility import VisiblePeriod, reposition
        observer = VisiblePeriod(visible, frame["window_number"], row["window"]).recording(out)
    with observer as period, (out/"resources.jsonl").open("x") as stream:
        rec = Recording(opts,stream)
        rec.started = time.monotonic()
        rec.log("start",renderer=pet.process.pid,window=frame["window_number"],memory=row["window"])
        while True:
            rec.sample(pet,core)
            current = memory(pet)
            assert current["visible"] and current["window"]==row["window"] and current["peak"]<=1
            assert pet.window()["window_number"]==frame["window_number"] and len(endpoint.requests)==baseline
            assert counts()==admitted
            if period:
                if period.read() is None:
                    reposition(pet, visible, frame["window_number"], row["window"], act)
            else:
                subprocess.run([visible,str(frame["window_number"]),str(row["window"])],check=True)
            chat = control(pet,"inspect")
            raw = subprocess.check_output(["ps","-p",",".join(map(str,owners.values())),"-o","pid=,pcpu=,rss="],text=True)
            resources = {int(pid):[float(cpu),int(rss)] for pid,cpu,rss in map(str.split,raw.splitlines())}
            rec.log("services", processes={role:dict(pid=pid,cpu_pct=resources[pid][0],rss_kib=resources[pid][1])
                                           for role,pid in owners.items()})
            rec.log("windows", memory=current["window"], calls=current["calls"], peak=current["peak"],
                    timer=chat["timer"],http=baseline,admissions=admitted)
            elapsed = (period.read() or 0) if period else time.monotonic() - rec.started
            left = opts.seconds - elapsed
            if left<=0:
                break
            time.sleep(min(30,left))
        verified = dict(continuous_s=elapsed, epoch=period.epoch) if period else {}
        rec.log("sealed", http=baseline, admissions=admitted, **verified)
    return rec.pids | set(owners.values())
