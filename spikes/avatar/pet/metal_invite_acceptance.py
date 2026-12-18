"""Private paired AppKit + Metal acceptance with the ten-second mock schedule."""
from contextlib import ExitStack
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from unittest.mock import patch
import uuid

from workshop_acceptance import Catalog, parser, session
from workshop_follow_acceptance import synthetic_art
from workshop_link import WorkshopLink
from proactive_acceptance import action, received, ledger, metrics
from quick_chat_acceptance import ipc, control, inspect
from aetheria_m0.proactive import STAGES


def run(out, config, binary, mode):
    assert mode in ("paired", "fault", "drag", "disconnect")
    os.umask(0o077)
    out.mkdir()
    core = out/"core"
    core.mkdir()
    original = WorkshopLink.companion
    claims, writes, reads, windows = [], [], [], {}
    dropped = []

    def trace(link, method, body):
        result = original(link, method, body)
        if "desktop" in result:
            windows[result["event_id"]] = result["desktop"]
        if method == "proactive_claim":
            assert link.companion_surface.startswith("metal-")
            claims.append(body["event_id"])
        if method == "proactive_event":
            reads.append(body["event_id"])
        if method == "proactive_settle" and body["action"] == "displayed":
            writes.append(body["event_id"])
            if not dropped and result.get("displayed_at"):
                dropped.append(result)
                return {"error": "unavailable"}
        return result

    def verify_draw(command):
        start = pet.runtime.sequence
        row = pet.wait(lambda r: r["kind"] == "proactive_native", start, 25)
        event = row["event_id"]
        ack = received(pet, event, "displayed", start)
        assert claims.count(event) == writes.count(event) == 1
        assert row["stages"] == STAGES and row["digest"] and not row["became_key"]
        assert row["visual"] == ack["result"]["visual"] == windows[event]["visual"]
        assert row["expression"] in ("invite-presented", "invite-redraw")
        assert row["pet_window"] == windows[event]["window"]
        assert ledger(core)[-1]["displayed_at"] == ack["result"]["displayed_at"]
        if len(writes) == 1:
            assert reads == [event] and ack["result"]["displayed_at"] == dropped[0]["displayed_at"]
        x, y, width, height, screen = row["anchor"]
        tx, ty = row["tip_origin"]
        assert screen and abs(ty - (y+height-230)) < 2
        assert min(abs(tx-(x-380)), abs(tx-(x+width+10))) < 2
        print("verified", command, row["expression"], x, y, tx, ty, flush=True)
        if command == "close":
            action(pet, "why")
            pet.wait(lambda r: r["kind"] == "proactive_reason", start)
        if command == "disconnect":
            os.kill(windows[event]["pid"], signal.SIGKILL)
            pet.wait(lambda r: r["kind"] == "metal_tip_retired", start, 2)
            assert not metrics(pet)["tip_visible"]
            return
        action(pet, command)
        received(pet, event, {"close":"closed", "continue":"continued", "pause_hour":"pause_hour"}[command], start)
        if command == "continue":
            chat = inspect(pet, lambda r: r["visible"] and r["send_enabled"])
            assert chat["scope"]["conversation_id"] == convo and not chat["draft"]
            control(pet, "close")
        return windows[event]["pid"]

    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, AETHERIA_DEV_METAL_DESKTOP=uuid.uuid4().hex))
        stack.enter_context(patch.object(WorkshopLink, "companion", trace))
        synthetic_art(stack)
        host = subprocess.Popen([sys.executable, "-B", "-m", "aetheria_m0.dev", "--state", core, "start",
                                 "--adapter", "mock", "--fixture-faults", "--proactive-test-interval", "10",
                                 "--metal-preview", config], stdout=stack.enter_context((out/"host.log").open("w")),
                                stderr=subprocess.STDOUT)
        stack.callback(host.wait, 15)
        stack.callback(host.terminate)
        for _ in range(100):
            if (core/"host.sock").exists():
                break
            assert host.poll() is None
            time.sleep(.1)
        owner = ipc(core, "owner")["owner_id"]
        char = ipc(core, "character_create", profile={"display_name":"栖光"})["character_id"]
        convo = ipc(core, "conversation_create", character_id=char)["conversation_id"]
        scope = dict(owner_id=owner, character_id=char, conversation_id=convo)
        args = parser().parse_args(["--state", str(out), "--core-state", str(core),
                                    "--character", char, "--conversation", convo])
        args.probe = True
        pet = stack.enter_context(session(args, binary, Catalog(out/"assets"), out/"trace.jsonl"))
        pet.wait(lambda r: r.get("event") == "metal_paired")
        cfg = ipc(core, "proactive_status", **scope)
        ipc(core, "proactive_configure", **scope, request_key="enable", expected_version=cfg["settings"]["version"],
            change=dict(stamp=cfg["stamp"], enabled=True, frequency="hourly", quiet_start=None, quiet_end=None))
        if mode == "paired":
            verify_draw("continue")
            action(pet, "skip_draw")
            pet.wait(lambda r: r["kind"] == "metal_tip_retired" and r["event_id"] not in writes,
                     pet.runtime.sequence, 25)
            assert not metrics(pet)["tip_visible"]
            assert ledger(core)[-1]["displayed_at"] is None
            verify_draw("close")
            pid = verify_draw("pause_hour")
            paused = ledger(core)[-1]
            assert paused["outcome"] == "paused_hour"
            assert ipc(core, "proactive_status", **scope)["settings"]["paused_until"] == paused["settled_at"] + 3600000
            assert len(set(claims)) == len(claims) == 4 and len(writes) == 3
            start = pet.runtime.sequence
            os.kill(pid, signal.SIGSTOP)
            try:
                pet.wait(lambda r: r.get("event") == "metal_fallback" and r["visible"], start, 10)
            finally:
                os.kill(pid, signal.SIGCONT)
            pet.wait(lambda r: r.get("event") == "metal_paired" and not r["visible"], start, 8)
            assert len(claims) == 4 and len(writes) == 3
        elif mode == "drag":
            verify_draw("close")
        else:
            if mode == "disconnect":
                verify_draw(mode)
            pet.wait(lambda r: r.get("event") == "metal_fallback" and r["visible"], timeout=30)
            assert not metrics(pet)["tip_visible"]
            if mode == "fault":
                assert len(claims) == 1 and not writes and not ledger(core)[0]["displayed_at"]
                assert "metal_preview_unavailable" in (out/"host.log").read_text()
        pet.quit()
    print(mode, "pass", len(claims), len(writes), len(reads))


if __name__ == "__main__":
    run(*(Path(arg).resolve() for arg in sys.argv[1:4]), sys.argv[4])
