"""A26 AppKit controls, loopback text use and visible steady-state observation."""
import json
import sqlite3
import subprocess
import time
from threading import Event, Lock, Thread

from aetheria_m0.reflection_contract import INSTRUCTION
from m0.tests.assisted_persona_integration import CASES
from context_preview_acceptance import ask
from history_window_acceptance import save
from live_persona_acceptance import persona_basis
from memory_acceptance import act, memory, settled
from persona_review_acceptance import action, chat_turn, item, probe
from proactive_acceptance import place
from quick_chat_acceptance import control, open_chat
from workshop_residency import Recording


def reply(text, archive):
    if archive is not None:
        return "先说说你想讨论的重点吧。"
    field = json.loads(text)["field"]
    case, = [case for case in CASES if case[0]==field]
    return json.dumps(dict(kind="suggestion",field=field,value=case[3],scene=case[4],
                           reason="两条观察记录了相关行为。",evidence=[1,2]),ensure_ascii=False)


def preflight(pet, core, endpoint, scope, out, *, growth=False):
    chat = open_chat(pet)["scope"]
    assert chat == dict(character_id=scope.character_id,conversation_id=scope.conversation_id)
    observations = []
    for index,(field,one,two,value,scene) in enumerate(CASES):
        for offset,(_,quote) in enumerate((one,two)):
            chat_turn(pet,endpoint,chat,quote,out if not observations and not offset else None)
            row = act(pet,"open")
            pos, = [i for i,s in enumerate(row["sources"]) if s.endswith(quote)]
            act(pet,"source",index=pos)
            row = act(pet,"observe")
            assert row["observation_sheet"],row
            if not index and not offset:
                assert row["observation_topic"] == "observation.expression_style.summary", row
                memory(pet,"confirm_observation")
            else:
                if not index:
                    assert not row["observation_topic"], row  # both example and conclusion
                memory(pet,"confirm_observation",index=2*index+offset)
            row = settled(pet,lambda r:r["target"] and quote in r["evidence"] and not r["observation_sheet"])
            assert "已接受" in act(pet,"accept")["notice"]
            memory(pet,"close")
        title = ("表达风格","互动偏好")[index]
        before = len(endpoint.requests)
        action(pet,"open")
        action(pet,"pane",index=0)
        item(pet,title)
        if growth:
            row = action(pet,"growth")
        else:
            action(pet,"reflect")
            action(pet,"addReport")
            row = action(pet,"addReport")
        assert one[1] in row["detail"] and two[1] in row["detail"],row
        action(pet,"previewReports")
        if not index:
            action(pet,"authorizeReports")
        else:
            # First admission spent the initial cumulative quota. Raise it explicitly.
            probe(pet,"quota",index=1)
            action(pet,"authorizeReports")
        assert len(endpoint.requests)==before
        action(pet,"confirmReports")
        deadline = time.monotonic()+28
        while time.monotonic()<deadline:
            row = probe(pet)
            if row["selected"].get("status")=="pending" and not row["busy"]:
                break
            time.sleep(.15)
        assert row["selected"].get("after")==dict(value=value,scene=scene),row
        body = endpoint.requests[-1]
        assert len(endpoint.requests)==before+1 and body["system"]==INSTRUCTION
        assert set(body)=={"model","system","stream","messages","max_tokens"}
        content = json.loads(body["messages"][0]["content"][0]["text"])
        assert content==dict(field=field,current=None,observations=[dict(number=n,text=t[1]) for n,t in enumerate((two,one) if growth else (one,two),1)])
        candidate = row["selected"]
        action(pet,"accept")
        action(pet,"pane",index=0)
        row = item(pet,title)
        assert row["value"]==value
        version = row["version"]
        uses = []
        for stage in ("local","allowed","revoked"):
            if stage!="local":
                action(pet,"textUse")
                action(pet,"textUse")
            prompt = "合成普通聊天 "+field+" "+stage
            turn,_ = ask(pet,core,chat,prompt)
            payload = endpoint.archives[prompt].get("persona",[])
            assert payload==([dict(field=field,value=value,scene=scene)] if stage=="allowed" else [])
            basis = persona_basis(pet,turn,value) if stage=="allowed" else None
            uses.append(dict(stage=stage,wire=endpoint.requests[-1],basis=basis))
        observations.append(dict(field=field,candidate=candidate,body=body,version=version,uses=uses))
    save(out/"reflection-preflight.json",observations)


def run(opts,pet,endpoint,core,scope,out,visible,connection):
    frame = place(pet,visible,out) if opts.residency else pet.window()
    if opts.continuous:
        from continuous_acceptance import automatic, pause
        automatic(pet,core,endpoint,scope,out)
        preflight(pet,core,endpoint,scope,out,growth=True)
        pause(pet,core,endpoint,scope,out)
    else:
        preflight(pet,core,endpoint,scope,out)
    if not opts.residency:
        return {pet.process.pid}
    # Screen membership can change during the chat preflight. Read the current
    # topology, then require both actual windows to pass the same geometry check.
    with (out/"placement.jsonl").open("x",buffering=1) as placements:
        while True:
            frame = pet.window()
            for offset in range(frame["screens"]):
                if offset:
                    frame = pet.window("move","move")
                if subprocess.run([visible,str(frame["window_number"])],capture_output=True).returncode:
                    continue
                for screen in range(frame["screens"]):
                    row = probe(pet,"measure",screen=screen)
                    test = subprocess.run([visible,str(frame["window_number"]),str(row["window"])],
                                          capture_output=True,text=True)
                    print(json.dumps(dict(time=time.time(),screen=screen,code=test.returncode,
                                          geometry=test.stderr)),file=placements)
                    if not test.returncode:
                        break
                else:
                    continue
                break
            else:
                time.sleep(5)
                continue
            break
    baseline = len(endpoint.requests)
    def counts():
        with sqlite3.connect(core/"core.sqlite") as db:
            return [db.execute("SELECT count(*) FROM "+t).fetchone()[0] for t in
                    ("reflection_attempts","extraction_attempts","live_admissions","proactive_attempts","continuous_attempts")]
    admissions = counts()
    owners = dict(pet.wait(lambda r:r["kind"]=="webkit_processes" and len(r["services"])==3)["services"])
    if connection:
        launch = connection.state()
        owners.update(bootstrap=launch["pid"],launcher=launch["launcher"])
    # Poll WindowServer between the slower full-chain resource samples. Each
    # interruption ends a segment. Start the next one from zero on the same surfaces.
    stop, lock = Event(), Lock()
    clock = {"since":None, "last_verified":None, "epoch":0, "failure":None}
    def monitor():
        try:
            with (out/"geometry.jsonl").open("x",buffering=1) as log:
                while not stop.is_set():
                    sample=subprocess.run([visible,str(frame["window_number"]),str(row["window"])],capture_output=True,text=True)
                    now=time.monotonic()
                    with lock:
                        if sample.returncode:
                            if clock["since"] is not None:
                                save(out/f"interrupted-{clock['epoch']:03}.json",dict(start_monotonic=clock["since"],
                                     failed_monotonic=now,geometry=sample.stderr,renderer=pet.process.pid))
                            clock["since"]=None
                        elif clock["since"] is None:
                            clock.update(since=now,epoch=clock["epoch"]+1)
                        if not sample.returncode:
                            clock["last_verified"]=now
                        print(json.dumps(dict(time=time.time(),monotonic=now,epoch=clock["epoch"],
                             code=sample.returncode,geometry=sample.stderr)),file=log)
                    stop.wait(1)
        except Exception as exc:
            with lock:
                clock["failure"]=repr(exc)
    watcher=Thread(target=monitor,name="persona-window-geometry")
    watcher.start()
    try:
        with (out/"resources.jsonl").open("x") as stream:
            rec = Recording(opts,stream)
            rec.started = time.monotonic()
            rec.log("start",renderer=pet.process.pid,window=frame["window_number"],persona=row["window"])
            while True:
                rec.sample(pet,core)
                current = probe(pet)
                assert current["visible"] and current["window"]==row["window"] and pet.window()["window_number"]==frame["window_number"]
                assert len(endpoint.requests)==baseline and counts()==admissions
                chat = control(pet,"inspect")
                raw = subprocess.check_output(["ps","-p",",".join(map(str,owners.values())),"-o","pid=,pcpu=,rss="],text=True)
                rec.log("services",processes=[line.split() for line in raw.splitlines()],owners=owners)
                rec.log("windows",persona=current["window"],timer=chat["timer"],http=baseline,admissions=admissions)
                with lock:
                    assert not clock["failure"],clock["failure"]
                    since=clock["since"]
                    elapsed=clock["last_verified"]-since if since is not None else 0
                    if elapsed>=opts.seconds:
                        rec.log("sealed",epoch=clock["epoch"],start_monotonic=since,continuous_s=elapsed,
                                http=baseline,admissions=admissions)
                        break
                time.sleep(min(30,opts.seconds-elapsed))
    finally:
        stop.set()
        watcher.join()
    return rec.pids | set(owners.values())
