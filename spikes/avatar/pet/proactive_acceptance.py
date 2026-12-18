"""Exercise macOS AppKit companionship and measure one continuous visible session."""
import argparse
import asyncio
from contextlib import ExitStack, closing
from datetime import datetime
from unittest.mock import patch
from uuid import uuid4
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import time
from threading import Event, Thread
from contextlib import contextmanager

from aetheria_m0.proactive_generation import INSTRUCTION
from aetheria_m0.store import Store
from evidence import FULL_RESIDENCY_SECONDS, dist
from history_window_acceptance import cash, save
from local_app_acceptance import opened, run_pet, until
from quick_chat_acceptance import control, inspect, ipc
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art
from workshop_link import WorkshopLink
from m0.tests.integration import gone, ready
from m0.tests.provider import provider
from m0.tests.live_integration import configure as configure_route
from workshop_follow_acceptance import visual


def action(pet, command, **fields):
    pet.runtime.actions.append({"proactive": command, **fields})


def settings(pet, command, verify=lambda row: True, **fields):
    after = pet.runtime.sequence
    action(pet, command, **fields)
    return pet.wait(lambda r: r["kind"] == "proactive_settings" and verify(r), after)


def metrics(pet):
    after = pet.runtime.sequence
    action(pet, "inspect")
    return pet.wait(lambda r: r["kind"] == "proactive_metrics", after)["metrics"]


def ledger(core):
    with closing(sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute("SELECT * FROM proactive_events ORDER BY rowid")]


def received(pet, event, received_action, after=0):
    return pet.wait(lambda r: r["kind"] == "proactive_receipt" and r["action"] == received_action
                    and r["event_id"] == event and r["ok"], after)


def wait_display(pet, core, after, timeout, *, expression="自然微笑"):
    image = pet.wait(lambda r: r["kind"] == "proactive_native", after, timeout)
    event = image["event_id"]
    ack = received(pet, event, "displayed", after)
    durable, = [row for row in ledger(core) if row["event_id"] == event]
    assert durable["displayed_at"] == ack["result"]["displayed_at"]
    assert json.loads(durable["stages"]) == image["stages"]
    assert image["digest"] and not image["became_key"] and durable["message"] == image["message"]
    assert image["expression"] == expression and image["draw_ms"] > 0
    return image, ack


def place(pet, visible, out):
    window = pet.window()
    for index in range(window["screens"]):
        if index:
            window = pet.window("move", "move")
        if subprocess.run([visible, str(window["window_number"])], stderr=subprocess.PIPE).returncode == 0:
            return window
    save(out / "occlusion-preflight.json", window)
    subprocess.run([visible, str(window["window_number"])], check=True)


def functional(pet, endpoint, core, scope, out, visible, interval):
    initial = cash(core), len(endpoint.requests)
    assert initial == ([0, 0, 0], 0)
    frame = place(pet, visible, out)
    requested = settings(pet, "open", lambda row: bool(row["settings"]))
    assert not requested["settings"]["enabled"] and not ledger(core)
    save_start = pet.runtime.sequence
    action(pet, "save", enabled=True, frequency=0)
    action(pet, "consent")
    enabled = pet.wait(lambda r: r["kind"] == "proactive_settings" and r["settings"].get("enabled"), save_start)
    pause = settings(pet, "pause", lambda row: bool(row["settings"].get("paused_until")))
    assert pause["settings"]["paused_until"] > enabled["settings"]["next_due"]
    resumed = settings(pet, "resume", lambda row: row["settings"].get("paused_until", 0) is None)
    assert not resumed["settings"]["paused_until"]
    action(pet, "hide_settings")
    first, ack = wait_display(pet, core, save_start, interval + 18)
    assert first["pet_window"] == frame["window_number"]
    subprocess.run([visible, str(first["pet_window"]), str(first["tip_window"])], check=True)
    after = pet.runtime.sequence
    action(pet, "why")
    why = pet.wait(lambda r: r["kind"] == "proactive_reason" and r["event_id"] == first["event_id"], after)
    action(pet, "continue")
    continued = received(pet, first["event_id"], "continued", after)
    chat = inspect(pet, lambda r: r["visible"] and r["send_enabled"] and not r["busy"])
    assert chat["scope"] == {k:v for k,v in scope._asdict().items() if k != "owner_id"}
    assert chat["history"] == chat["draft"] == "" and (cash(core), len(endpoint.requests)) == initial
    text = "本机验收，我主动发送这条消息。"
    control(pet, "input", text=text)
    control(pet, "send")
    completed = inspect(pet, lambda r: not r["operation"] and "回复　" in r["history"])
    assert text in completed["history"] and first["message"] not in completed["history"]
    assert len(endpoint.requests) == 1 and cash(core)[:2] == [1, 0]
    control(pet, "close")
    state = settings(pet, "open", lambda row: bool(row["settings"]))
    assert first["message"] in state["latest"]
    disabled = settings(pet, "save", lambda row: row["settings"].get("enabled") is False, enabled=False, frequency=0)
    action(pet, "hide_settings")
    assert (cash(core)[0], cash(core)[1], len(endpoint.requests)) == (1, 0, 1)
    save(out / "native-loop.json", dict(before=initial, settings=requested, enabled=enabled, paused=pause,
         resumed=resumed, native=first, receipt=ack, reason=why, continued=continued, chat=completed,
         disabled=disabled, http=1, live_admissions=0, runtime=provenance()))


@contextmanager
def sdk_samples(core_pid, out):
    """Observe all direct SDK children, including short-lived proactive Sessions."""
    stop = Event()
    def sample():
        with (out/"sdk-resources.jsonl").open("x", buffering=1) as stream:
            while not stop.is_set():
                rows = subprocess.check_output(["ps","-axo","pid=,ppid=,pcpu=,rss="],text=True)
                children = {pid: [float(cpu),int(rss)] for pid,parent,cpu,rss in map(str.split,rows.splitlines())
                            if int(parent) == core_pid}
                print(json.dumps(dict(at=time.time(),children=children)),file=stream)
                stop.wait(.25)
    worker = Thread(target=sample)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join()


def generation_preflight(pet, endpoint, core, scope, out, frame, visible, interval, contextual=False):
    initial = settings(pet, "open", lambda r: bool(r["settings"]))
    assert not initial["settings"]["enabled"] and initial["settings"]["content_mode"] == "local"
    if contextual:
        assert not ipc(core, "status")["perception_helper_pids"]
        after = pet.runtime.sequence
        action(pet, "save", enabled=True, frequency=0)
        action(pet, "consent")
        pet.wait(lambda r:r["kind"] == "proactive_settings" and r["settings"].get("enabled"), after)
        after = pet.runtime.sequence
        action(pet, "context_grant")
        action(pet, "consent")
        pet.wait(lambda r:r["kind"] == "proactive_settings" and r["context_enabled"], after)
        action(pet, "hide_settings")
        # A transition has a short source lifetime. A normal intervening greeting is valid.
        limit = time.monotonic() + 260
        while True:
            image, ack = wait_display(pet, core, after, max(1, limit - time.monotonic()))
            row, = [r for r in ledger(core) if r["event_id"] == image["event_id"]]
            if row["reason"] == "resumed_interaction":
                break
            action(pet, "close")
            received(pet, image["event_id"], "closed", after)
            after = pet.runtime.sequence
            assert time.monotonic() < limit
        assert not endpoint.requests
        assert any(r["outcome"] == "context_idle" for r in ledger(core))
        subprocess.run([visible, str(image["pet_window"]), str(image["tip_window"])], check=True)
        action(pet, "close")
        closed = received(pet, image["event_id"], "closed", after)
        save(out/"local-preflight.json", dict(native=image, receipt=ack, closed=closed, reason=row["reason"]))
        settings(pet, "open", lambda r: bool(r["settings"]))
    after = pet.runtime.sequence
    action(pet, "save", enabled=True, frequency=0, model=True, budget=4)
    action(pet, "consent")
    pet.wait(lambda r:r["kind"] == "proactive_settings" and r["settings"].get("content_mode") == "model", after)
    assert cash(core) == [0,0,0] and not endpoint.requests
    action(pet, "hide_settings")
    image, ack = wait_display(pet, core, after, interval + 22)
    assert image["pet_window"] == frame["window_number"] and len(endpoint.requests) == 1
    subprocess.run([visible,str(image["pet_window"]),str(image["tip_window"])],check=True)
    action(pet,"why")
    why = pet.wait(lambda r:r["kind"] == "proactive_reason" and r["event_id"] == image["event_id"])
    assert "模型生成短句" in why["reason"]
    action(pet,"continue")
    received(pet,image["event_id"],"continued")
    chat = inspect(pet,lambda r:r["visible"] and r["send_enabled"])
    assert chat["scope"] == dict(character_id=scope.character_id,conversation_id=scope.conversation_id)
    assert chat["draft"] == chat["history"] == "" and cash(core) == [0,0,0]
    text = "A22 explicit chat"
    before_text = endpoint.hold(text, before_text=True)
    try:
        control(pet,"input",text=text)
        control(pet,"send")
        op = inspect(pet,lambda r:bool(r["operation"]))["operation"]
        stage, receipt = visual(pet,op,"thinking")
    finally:
        before_text.set()
    reply = inspect(pet,lambda r:not r["operation"] and "回复　" in r["history"])
    assert image["message"] not in reply["history"] and cash(core)[:2] == [1,1]
    control(pet,"close")
    save(out/"preflight.json",dict(window=frame,native=image,receipt=ack,reason=why,chat=reply,
                                   chat_image=stage,chat_receipt=receipt,requests=endpoint.requests))
    return image


def residency(pet, endpoint, core, scope, out, visible, interval, seconds, connection=None, model=False, contextual=False, social=False):
    frame = place(pet, visible, out)
    if social:
        from social_acceptance import preflight, verify_image
        preflight(pet, endpoint, scope, out)
        (out / "preflight.json").rename(out / "chat-preflight.json")
    if model:
        image = generation_preflight(pet,endpoint,core,scope,out,frame,visible,interval,contextual)
        tip = image["tip_window"]
        next_image = None
    else:
        settings(pet, "open", lambda row: bool(row["settings"]))
        after = pet.runtime.sequence
        action(pet, "save", enabled=True, frequency=0)
        action(pet, "consent")
        pet.wait(lambda r: r["kind"] == "proactive_settings" and r["settings"].get("enabled"), after)
        action(pet, "hide_settings")
        image, ack = wait_display(pet, core, after, interval + 18, expression="认真" if social else "自然微笑")
        if social:
            save(out/"social-frozen.json",verify_image(core, image))
        tip = image["tip_window"]
        assert image["pet_window"] == frame["window_number"]
        subprocess.run([visible, str(frame["window_number"]), str(tip)], check=True)
        save(out / "preflight.json", dict(window=frame, native=image, receipt=ack))
        action(pet, "close")
        received(pet, image["event_id"], "closed")
        if seconds > 0:
            # Keep a real later prompt visible past its deadline, then close subsequent prompts.
            next_image, _ = wait_display(pet, core, pet.runtime.sequence, interval + 18, expression="认真" if social else "自然微笑")
        else:
            next_image = None
    status = ipc(core, "status")
    services = pet.wait(lambda r: r["kind"] == "webkit_processes" and len(r["services"]) == 3)["services"]
    pids = dict(launcher=os.getpid(), renderer=pet.process.pid, **services,
                **{name:status[name + "_pid"] for name in ("host", "core", "dsh")})
    if contextual:
        pids["idle_helper"] = status["perception_helper_pids"]["idle_state"]
    if connection:
        supervisor = connection.state()
        pids.update(launcher=supervisor["launcher"], bootstrap=supervisor["pid"])
    baseline = cash(core), len(endpoint.requests)
    if model:
        assert baseline[0][:2] == [1,1] and baseline[1] == 2
    elif social:
        assert baseline[0][:2] == [3,0] and baseline[1] == 3
    else:
        assert baseline == ([0, 0, 0], 0)
    samples, closed = [], set()
    paused_for_suppression = False
    suppression_observed = False

    def pause(minutes):
        target = scope._asdict()
        status = ipc(core, "proactive_status", **target)
        saved = ipc(core, "proactive_configure", **target, request_key=uuid4().hex,
                    expected_version=status["settings"]["version"],
                    change={"pause_minutes":minutes, "stamp":status["stamp"]})
        assert bool(saved["paused_until"]) == bool(minutes)
    start = None
    with (out / "samples.jsonl").open("x", buffering=1) as stream:
        while True:
            window = pet.window()
            trace, current = pet.trace(), metrics(pet)
            assert window["window_number"] == frame["window_number"] and window["renderer_pid"] == pids["renderer"]
            assert window["on_space"] and window["visible"] and window["inside_work_area"] and not window["occluded"]
            windows = [str(frame["window_number"])]
            if current["tip_visible"]:
                assert int(current["tip_window"]) > 0
                windows.append(str(current["tip_window"]))
            subprocess.run([visible, *windows], check=True)
            if model:
                assert cash(core) == baseline[0] and 2 <= len(endpoint.requests) <= 5
            else:
                assert (cash(core),len(endpoint.requests)) == baseline
            status = ipc(core, "status")
            if contextual:
                assert status["perception_helper_pids"] == {"idle_state":pids["idle_helper"]}
                assert status["idle_metrics"]["peak"] <= 32
            assert all(status[k + "_pid"] == pids[k] for k in ("host", "core"))
            if model:
                pids["dsh"] = status["dsh_pid"]
            assert status["dsh_pid"] == pids["dsh"]
            assert trace["poll"]["peak_in_flight"] == current["peak_in_flight"] == 1 and not trace["dropped"]
            assert not samples or trace["poll"]["reads"] > samples[-1]["follow"]["reads"]
            latest_services = next(r["services"] for r in reversed(pet.runtime.recent()) if r["kind"] == "webkit_processes")
            assert latest_services == services
            rows = ledger(core)
            if seconds >= FULL_RESIDENCY_SECONDS and next_image:
                expired = any(row["event_id"] == next_image["event_id"] and row["status"] == "expired" for row in rows)
                if expired and not paused_for_suppression:
                    pause(60)
                    paused_for_suppression = True
                elif paused_for_suppression and not suppression_observed and status["proactive"]["counts"].get("paused"):
                    pause(0)
                    suppression_observed = True
            if current["event_displayed"] and current["event_id"] not in closed:
                if not next_image or current["event_id"] != next_image["event_id"]:
                    action(pet, "close")
                    received(pet, current["event_id"], "closed")
                    closed.add(current["event_id"])
            raw = subprocess.check_output(["ps","-o","pid=,pcpu=,rss=","-p",",".join(map(str,pids.values()))], text=True)
            costs = {int(pid): [float(cpu), int(rss)] for pid,cpu,rss in map(str.split, raw.splitlines())}
            checked = time.monotonic()
            if start is None:
                start = checked
            elapsed = checked - start
            sample = dict(at=datetime.now().astimezone().isoformat(), elapsed=elapsed, renderer=pids["renderer"],
                          pet=frame["window_number"], tip=tip, pids=pids, follow=trace["poll"], proactive=current,
                          idle_metrics=status.get("idle_metrics"), scheduler=status["proactive"], ledger=len(rows), loopback_http=len(endpoint.requests),
                          ordinary_admissions=cash(core)[1], proactive_dsh=status.get("proactive_dsh_pid"), trace={k:trace[k] for k in
                              ("capacity", "dropped", "cached_images", "expression_images")},
                          resources={k:costs[v] for k,v in pids.items()},
                          cpu_total=sum(row[0] for row in costs.values()), rss_total=sum(row[1] for row in costs.values()))
            samples.append(sample)
            print(json.dumps(sample), file=stream)
            if elapsed >= seconds:
                break
            time.sleep(min(8, seconds-elapsed))
    events = ledger(core)
    counts = {state:sum(row["status"] == state for row in events)
              for state in ("expired", "closed", "suppressed", "displayed", "pending", "claimed")}
    timing = dict(first=samples[0], last=samples[-1], samples=len(samples), events=counts,
                  displayed=sum(bool(row["displayed_at"]) for row in events),
                  sha256=sha256((out / "samples.jsonl").read_bytes()).hexdigest(),
                  cpu={k:dist([r["resources"][k][0] for r in samples]) for k in pids},
                  rss_kib={k:dist([r["resources"][k][1] for r in samples]) for k in pids},
                  real_provider_http=0, loopback_http=len(endpoint.requests), ordinary_admissions=cash(core)[1])
    if model:
        with closing(sqlite3.connect(core/"core.sqlite")) as db:
            db.row_factory = sqlite3.Row
            attempts = [dict(r) for r in db.execute("SELECT * FROM proactive_attempts")]
        if seconds >= FULL_RESIDENCY_SECONDS:
            assert len(attempts) == 4
            if contextual:
                posted = [r for r in attempts if r["sent_at"] is not None]
                assert len(posted) == len(endpoint.requests) - 1
                assert all(r["delivery"] == "suppressed" and r["outcome"].startswith("context_")
                           for r in attempts if r["sent_at"] is None)
                for body in (r for r in endpoint.requests if r.get("system") == INSTRUCTION):
                    msg, = body["messages"]
                    block, = msg["content"]
                    assert json.loads(block["text"]) == dict(trigger="scheduled_check_in", display_name="合成陪伴角色", language="zh")
                assert sum(r.get("system") == INSTRUCTION for r in endpoint.requests) == len(posted)
            else:
                assert all(r["sent_at"] for r in attempts)
        save(out/"generation.json",dict(attempts=attempts,requests=endpoint.requests))
        timing.update(admissions=len(attempts), explicit_http=1)
    else:
        timing["admissions"] = 0
    if social:
        with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            rows = [dict(event_id=e,at=t,frozen=json.loads(f),visual=json.loads(v))
                    for e,t,f,v in db.execute("""SELECT e.event_id,e.displayed_at,s.frozen,s.visual
                        FROM proactive_events e JOIN proactive_social s USING(event_id)
                        WHERE e.displayed_at IS NOT NULL ORDER BY e.displayed_at""")]
        deadline = rows[0]["frozen"]["expression"]["valid_until"]
        assert all("expression" not in row["frozen"] for row in rows if row["at"]>=deadline)
        # A short residency need not outlast the product emotion TTL.
        observed_until = datetime.fromisoformat(samples[-1]["at"]).timestamp() * 1000
        if observed_until >= deadline + 2 * interval * 1000:
            assert any(row["at"]>=deadline and row["visual"]["resource"]=="default/自然微笑" for row in rows)
        save(out/"social-residency.json",dict(presentations=rows,deadline=deadline,synthetic_clock=False,
                                              expiry_observed=any(row["at"] >= deadline for row in rows),
                                              explicit_http=3,proactive_http=0,model_admissions=0))
    save(out / "ledger.json", events)
    save(out / "measurement-sealed.json", timing)
    if seconds >= FULL_RESIDENCY_SECONDS:
        if model:
            assert counts["closed"] >= 1 and any(r["outcome"] == "budget_exhausted" for r in events)
            if not contextual:
                assert len(endpoint.requests) == 5 and any(r["outcome"] == "silent" for r in events)
        else:
            assert counts["expired"] and counts["closed"] >= 2 and timing["displayed"] >= 3 and len(events) <= 256
            assert suppression_observed and counts["suppressed"]
    return set(pids.values()) - {os.getpid(), pet.process.pid}


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out / "core"
    core.mkdir()
    with closing(Store(core / "core.sqlite")) as store:
        character = store.identity.create({"display_name": "合成陪伴角色"})["character_id"]
        scope = store.conversations.scope(character, store.conversations.create(character)["conversation_id"])

    args = parser().parse_args(["--state",str(out),"--core-state",str(core),"--start-host","dsh"])
    if opts.contextual:
        assert opts.app and opts.model
        args.idle_helper = opts.app.resolve() / "Contents/Helpers/IdleState"
        args.synthetic_idle = True
    if opts.social_idle:
        assert opts.social_matrix and not opts.model and not opts.app
        fixture = Path(__file__).resolve().parents[3]/"m0/tests/contextual_collector_fixture.py"
        args.idle_helper = out/"helper"
        shutil.copyfile(fixture,args.idle_helper)
        args.idle_helper.chmod(0o700)
        os.mkfifo(out/"fixture.fifo",0o600)
    if opts.social_assets:
        assert opts.social_matrix and not opts.app and not opts.model
        for name in ("static-packages","expression-packages"):
            shutil.copytree(opts.social_assets/name, out/name)
    args.probe = True
    args.character, args.conversation = scope[1:]
    args.node, args.dsh = opts.node, opts.dsh
    args.proactive_test_interval = opts.interval
    placement = dict(top=True, placement=dict(width=186, x=.83, y=.64))
    if display_uuid := os.environ.get("AETHERIA_VISIBLE_DISPLAY_UUID"):
        placement["placement"]["screen"] = display_uuid
    (out / "window.plist").write_bytes(plistlib.dumps(placement))
    visible = out / "visible-windows"
    subprocess.run(["xcrun","clang","-fobjc-arc",Path(__file__).resolve().parents[1] / "tests/VisibleWindows.m",
                    "-framework","Foundation","-framework","CoreGraphics","-o",visible], check=True)
    lost = []
    with ExitStack() as stack:
        if opts.drop_receipt:
            assert not opts.app and not opts.residency
            original = WorkshopLink.companion

            def drop(link, method, body):
                result = original(link, method, body)
                if method == "proactive_settle" and body["action"] == "displayed" and result.get("displayed_at") and not lost:
                    lost.append(body["event_id"])
                    return {"error":"unavailable"}
                return result

            stack.enter_context(patch.object(WorkshopLink, "companion", drop))
        endpoint = stack.enter_context(provider())
        if opts.reflection or opts.continuous:
            from aetheria_m0.live import PERSONA_CATEGORIES
            from assisted_persona_acceptance import reply
            args.start_host, args.provider_port = "live", None
            route = configure_route(core, endpoint, calls=32,categories=PERSONA_CATEGORIES)
            stack.enter_context(patch.dict(os.environ,{route["credential_ref"]:endpoint.key}))
            if opts.continuous:
                from continuous_acceptance import reply as continuous_reply
                endpoint.responder = continuous_reply
            else:
                endpoint.responder = reply
        elif opts.assisted:
            from aetheria_m0.live import MEMORY_CATEGORIES
            from assisted_memory_acceptance import reply
            args.start_host, args.provider_port = "live", None
            route = configure_route(core, endpoint, calls=16,categories=MEMORY_CATEGORIES)
            stack.enter_context(patch.dict(os.environ,{route["credential_ref"]:endpoint.key}))
            endpoint.responder = reply
        elif opts.model:
            args.start_host, args.provider_port = "live", None
            route = configure_route(core, endpoint, calls=4 if opts.social_matrix else 2)
            stack.enter_context(patch.dict(os.environ,{route["credential_ref"]:endpoint.key}))
            replies = iter(['{"kind":"speak","text":"想聊一会儿吗？"}', '{"kind":"silent"}',
                            '{"kind":"speak","text":"我在这里，想说说话吗？"}', '{"kind":"silent"}'])
            endpoint.responder = lambda text, _: next(replies) if "scheduled_check_in" in text else "synthetic reply"
        else:
            args.provider_port = endpoint.server_port
        binary = None if opts.app else (opts.binary or build(args, out / "build"))
        host_stack = stack.enter_context(ExitStack())
        host = host_stack.enter_context(owned_host(args))
        asyncio.run(ready(core))
        if opts.app:
            root = out / "app"
            ui = root / "ui" / sha256(os.fsencode(core)).hexdigest()
            ui.mkdir(parents=True)
            (ui / "window.plist").write_bytes(plistlib.dumps(placement))
            (ui / "chat-binding.json").write_text(json.dumps(dict(core=str(core), **scope._asdict())))
            connection = stack.enter_context(opened(opts.app, root))
            pet = run_pet(connection, core, "attach")
        else:
            synthetic_art(stack)
            connection = None
            clients = stack.enter_context(ExitStack())
            pet = clients.enter_context(session(args, binary, Catalog(out/"assets"), out/"trace.jsonl"))
        if opts.reflection or opts.continuous:
            from assisted_persona_acceptance import run as reflection_run
            pids = reflection_run(opts,pet,endpoint,core,scope,out,visible,connection)
        elif opts.assisted:
            from assisted_memory_acceptance import run as assisted_run
            pids = assisted_run(opts,pet,endpoint,core,scope,out,visible,connection)
        elif opts.social_review_faults:
            assert not connection
            from social_acceptance import recovered_review, review_faults
            pending = review_faults(pet, endpoint, core, scope, out)
            previous = ipc(core,"status")
            pids = {pet.process.pid,host.pid,previous["core_pid"],previous["dsh_pid"]}
            pet.quit()
            clients.close()
            ipc(core,"stop")
            assert host.wait(timeout=20)==0
            host_stack.close()
            host = host_stack.enter_context(owned_host(args))
            asyncio.run(ready(core))
            pet = clients.enter_context(session(args,binary,Catalog(out/"assets"),out/"restart.jsonl"))
            recovered_review(pet,core,scope,pending,out)
            assert len(endpoint.requests)==10
        elif opts.social_matrix:
            from social_acceptance import matrix
            matrix(pet, endpoint, core, scope, out, visible, opts.interval, opts.model, opts.social_assets, opts.social_idle,
                   opts.social_before_draw)
            pids = set()
        elif opts.residency or opts.model:
            with ExitStack() as observers:
                if opts.model:
                    observers.enter_context(sdk_samples(ipc(core,"status")["core_pid"],out))
                pids = residency(pet, endpoint, core, scope, out, visible, opts.interval, opts.seconds, connection, opts.model, opts.contextual, opts.social)
            if opts.model:
                settings(pet,"open",lambda r:bool(r["settings"]))
                if opts.contextual:
                    settings(pet,"context_revoke",lambda r:r["context_revoked"])
                    assert not ipc(core, "status")["perception_helper_pids"]
                    assert not ipc(core, "status")["idle_metrics"]["cached"]
                settings(pet,"save",lambda r:r["settings"].get("enabled") is False,enabled=False,model=True)
                action(pet,"hide_settings")
        else:
            functional(pet, endpoint, core, scope, out, visible, opts.interval)
            pids = set()
        if not connection:
            pet.quit()
        else:
            connection.send("quit")
            until(lambda: (root / "launcher-exit.json").exists(), bool)
        ipc(core, "stop")
        assert host.wait(timeout=20) == 0
    if opts.drop_receipt:
        event, = lost
        assert json.loads((out/"native-loop.json").read_bytes())["native"]["event_id"] == event
        save(out/"dropped-receipt.json", {"event_id":event, "recovered":"original Core display receipt"})
    trace_path = (root if opts.app else out) / "trace.jsonl"
    shutdown, = (row for row in map(json.loads, trace_path.read_text().splitlines()) if row["kind"] == "workshop_shutdown")
    assert not shutdown["timer_count"] and not shutdown["snapshot"]["active_timers"]
    assert not shutdown["proactive"]["expression"]["timer"] and not shutdown["proactive"]["tip_visible"]
    for pid in pids | {pet.process.pid, host.pid}:
        asyncio.run(gone(pid))
    save(out / "exit-cleanup.json", dict(pids_gone=sorted(pids | {pet.process.pid, host.pid}), host=host.returncode,
                                         timers=shutdown["timer_count"], proactive=shutdown["proactive"]))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--node", type=Path, default=shutil.which("node"))
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--app", type=Path)
    cli.add_argument("--binary", type=Path)
    cli.add_argument("--drop-receipt", action="store_true")
    cli.add_argument("--social", action="store_true")
    cli.add_argument("--social-before-draw", action="store_true")
    cli.add_argument("--social-matrix", action="store_true")
    cli.add_argument("--social-review-faults", action="store_true")
    cli.add_argument("--social-assets", type=Path)
    cli.add_argument("--social-idle", action="store_true")
    cli.add_argument("--model", action="store_true")
    cli.add_argument("--contextual", action="store_true")
    cli.add_argument("--continuous", action="store_true")
    cli.add_argument("--reflection", action="store_true")
    cli.add_argument("--assisted", action="store_true")
    cli.add_argument("--verified-geometry", action="store_true", help="restart assisted residency timing on occlusion or display changes")
    cli.add_argument("--residency", action="store_true")
    cli.add_argument("--interval", type=int, default=20)
    cli.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    run(cli.parse_args())
