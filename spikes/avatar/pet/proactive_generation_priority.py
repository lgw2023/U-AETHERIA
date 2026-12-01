"""Real AppKit interleavings before draw, during streaming, after display and at Renderer loss."""
import argparse
import asyncio
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
from threading import Condition, Event
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.identity import now_ms
from aetheria_m0.store import Store
from history_window_acceptance import cash, save
from local_app_acceptance import until
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from proactive_acceptance import action, ledger, metrics, place, settings, wait_display
from quick_chat_acceptance import ipc
from workshop_acceptance import Catalog, owned_host, parser, session
from workshop_follow_acceptance import synthetic_art
from workshop_link import WorkshopLink


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    core = out/"core"
    core.mkdir(parents=True)
    with closing(Store(core/"core.sqlite")) as store:
        char = store.identity.create({"display_name":"A22-priority"})["character_id"]
        scope = store.conversations.scope(char,store.conversations.create(char)["conversation_id"])
    args = parser().parse_args(["--state",str(out),"--core-state",str(core),"--start-host","live"])
    args.probe, args.node, args.dsh = True, opts.node, opts.dsh
    args.character, args.conversation = scope[1:]
    args.provider_port = None
    if opts.contextual:
        fixture = Path(__file__).resolve().parents[3]/"m0/tests/contextual_collector_fixture.py"
        args.idle_helper = out/"fixture-helper"
        shutil.copyfile(fixture, args.idle_helper)
        args.idle_helper.chmod(0o700)
        os.mkfifo(out/"fixture.fifo", 0o600)
    placement = dict(width=186,x=.83,y=.64)
    if display := os.environ.get("AETHERIA_VISIBLE_DISPLAY_UUID"):
        placement["screen"] = display
    (out/"window.plist").write_bytes(plistlib.dumps(dict(top=True,placement=placement)))
    presence = Condition()
    available, sequence = False, 0
    before_draw, release_draw = Event(), Event()
    half, release_stream = Event(), Event()
    original = WorkshopLink.companion
    dropped, surfaces = [], set()
    lost_grant_receipts = []
    def hook(link,method,body):
        nonlocal available, sequence
        if method == "proactive_validate" and not before_draw.is_set():
            before_draw.set()
            assert release_draw.wait(8)
        result = original(link,method,body)
        if method == "proactive_presence":
            with presence:
                surfaces.add(link.companion_surface)
                sequence += 1
                available = body["available"]
                presence.notify_all()
        if (opts.contextual and method == "proactive_configure" and body["change"].get("context_action") == "grant"
                and result.get("version") and not lost_grant_receipts):
            lost_grant_receipts.append(result["version"])
            return {"error":"unavailable"}
        if method=="proactive_settle" and body["action"]=="displayed" and result.get("displayed_at") and not dropped:
            dropped.append((body["event_id"],result["displayed_at"]))
            return {"error":"unavailable"}
        return result

    def wait_available():
        with presence:
            after = sequence
            assert presence.wait_for(lambda: sequence > after and available, timeout=10)

    def due():
        wait_available()
        with closing(sqlite3.connect(core/"core.sqlite")) as db, db:
            db.execute("UPDATE proactive_settings SET next_due=?", (now_ms(),))

    def pause(minutes):
        status = ipc(core,"proactive_status",**scope._asdict())
        ipc(core,"proactive_configure",**scope._asdict(),request_key=uuid4().hex,
            expected_version=status["settings"]["version"],change={"stamp":status["stamp"],"pause_minutes":minutes})

    def input_state(state):
        fd = os.open(out/"fixture.fifo", os.O_WRONLY | os.O_NONBLOCK)
        with os.fdopen(fd, "w") as control:
            control.write(state+"\n")
        until(lambda:ipc(core,"proactive_status",**scope._asdict())["context"]["state"],
              lambda s:s == state or state == "active" and s == "resumed")

    def settled(n):
        return until(lambda:ledger(core),lambda rows:len(rows)==n and rows[-1]["status"]=="suppressed",16)[-1]

    with ExitStack() as stack:
        endpoint = stack.enter_context(provider())
        cfg = configure(core,endpoint)
        key = uuid4().hex
        endpoint.key = key
        with patch.dict(os.environ,{cfg["credential_ref"]:key}):
            host = stack.enter_context(owned_host(args))
        asyncio.run(ready(core))
        synthetic_art(stack)
        stack.enter_context(patch.object(WorkshopLink,"companion",hook))
        endpoint.responder = lambda text, _: '{"kind":"speak","text":"在这里。"}'
        catalog = Catalog(out/"assets")
        with session(args,opts.binary,catalog,out/"first.jsonl") as pet:
            frame = place(pet,opts.visible,out)
            settings(pet,"open",lambda r:bool(r["settings"]))
            after = pet.runtime.sequence
            action(pet,"save",enabled=True,model=True,budget=4,frequency=0)
            action(pet,"consent")
            pet.wait(lambda r:r["kind"]=="proactive_settings" and r["settings"].get("content_mode")=="model",after)
            if opts.contextual:
                after = pet.runtime.sequence
                action(pet, "context_grant")
                action(pet, "consent")
                pending = pet.wait(lambda r:r["kind"] == "proactive_settings" and r["context_enabled"], after)
                assert "待核对" in pending["notice"]
                recovered = settings(pet, "refresh", lambda r:"已恢复原操作结果" in r["notice"])
                assert lost_grant_receipts == [recovered["settings"]["version"]]
                until(lambda:ipc(core,"status")["idle_metrics"]["samples"], bool)
            action(pet,"hide_settings")
            due()
            assert before_draw.wait(16)
            try:
                if opts.contextual:
                    input_state("idle")
                else:
                    pause(60)
            finally:
                release_draw.set()
            first = settled(1)
            assert first["message"] and not first["displayed_at"] and metrics(pet)["assignments"]==0
            if opts.contextual:
                assert first["outcome"] == "context_idle"
                input_state("active")
            else:
                pause(0)
            text = endpoint.requests[0]["messages"][0]["content"][0]["text"]
            def chunks():
                yield '{"kind":"speak",'
                half.set()
                release_stream.wait(16)
                yield '"text":"迟到。"}'
            endpoint.streams[text] = chunks
            due()
            assert half.wait(14)
            try:
                assert pet.window("still","still")["paused"]
                stopped = settled(2)
                assert not stopped["message"] and not metrics(pet)["tip_visible"]
            finally:
                release_stream.set()
            del endpoint.streams[text]
            pet.window("still","still")
            after = pet.runtime.sequence
            due()
            image, ack = wait_display(pet,core,after,18)
            assert dropped == [(image["event_id"],ack["result"]["displayed_at"])]
            assert image["pet_window"] == frame["window_number"]
            if opts.contextual:
                input_state("idle")
                until(lambda:metrics(pet)["tip_visible"], lambda visible:not visible)
            else:
                pet.select("惊讶",False)
            manual = settled(3)
            assert manual["displayed_at"] and not metrics(pet)["tip_visible"]
            if opts.contextual:
                input_state("active")
                assert not metrics(pet)["tip_visible"]
            else:
                pet.runtime.actions.append("workshop_resume")
            half.clear()
            release_stream.clear()
            endpoint.streams[text] = chunks
            due()
            assert half.wait(14)
            lost_pid = pet.process.pid
            pet.process.kill()
            pet.process.wait(timeout=8)
        try:
            lost = settled(4)
        finally:
            release_stream.set()
        with session(args,opts.binary,catalog,out/"restarted.jsonl") as replacement:
            assert replacement.process.pid != lost_pid
            wait_available()
            assert metrics(replacement)["assignments"] == 0
            assert ipc(core,"proactive_status",**scope._asdict())["model"]["used"]==4
            assert len(endpoint.requests)==4 and cash(core)==[0,0,0]
            assert len(surfaces)==2 and not lost["displayed_at"]
            replacement.quit()
        ipc(core,"stop")
        assert host.wait(timeout=16)==0
        asyncio.run(gone(lost_pid))
        save(out/"summary.json",dict(before_draw=first,stopped=stopped,native=image,recovered=ack,manual=manual,
             grant_receipt_versions=lost_grant_receipts,renderer_lost=lost,surfaces=sorted(surfaces),proactive_http=4,ordinary_http=0,real_provider_http=0))


if __name__=="__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("output","binary","visible","dsh"):
        cli.add_argument("--"+name,type=Path,required=True)
    cli.add_argument("--contextual", action="store_true")
    cli.add_argument("--node",type=Path,default=shutil.which("node"))
    run(cli.parse_args())
