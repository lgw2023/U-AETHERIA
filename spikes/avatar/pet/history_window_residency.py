"""Measure the signed A18 QA application and an isolated, attached loopback Host."""
import argparse
import asyncio
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess

from evidence import FULL_RESIDENCY_SECONDS
from aetheria_m0.store import Store
from history_window_acceptance import cash, measure, nav, read_while_live, save
from history_window_fixture import fixture
from history_search_acceptance import first_search, open_search, search_control
from local_app_acceptance import opened, run_pet
from quick_chat_acceptance import control, held_turn, inspect, ipc
from workshop_follow_acceptance import visual
from workshop_acceptance import owned_host, parser
from m0.tests.integration import gone, ready
from m0.tests.provider import provider


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out / "core"
    core.mkdir()
    with closing(Store(core / "core.sqlite")) as store:
        (scope, _), = fixture(store, (10000,))
    manifest = json.loads((opts.app / "Contents/Resources/build.json").read_bytes())
    assert manifest["renderer"]["mode"] == "instrumentation"
    deps = manifest["dependencies"]
    args = parser().parse_args(["--state",str(out),"--core-state",str(core),"--start-host","dsh"])
    args.node, args.dsh = [Path(deps[k]["path"]) for k in ("node","dsh")]
    root = out / "app"
    ui = root / "ui" / hashlib.sha256(os.fsencode(core)).hexdigest()
    ui.mkdir(parents=True)
    # The pet reapplies its saved anchor when AppKit updates the display work area.
    # Keep the A19 idle placement inside the four-window layout after that update.
    placement = dict(width=186, x=.38, y=.32) if opts.search else dict(width=186, x=.02, y=.02)
    if opts.context_reset:
        placement = dict(width=186, x=.83, y=.64)
    (ui / "window.plist").write_bytes(plistlib.dumps(dict(top=True, placement=placement)))
    src = Path(__file__).resolve().parents[1] / "tests/VisibleWindows.m"
    subprocess.run(["xcrun","clang","-fobjc-arc",src,"-framework","Foundation","-framework","CoreGraphics",
                    "-o",out/"visible-windows"],check=True)
    cleanup = set()
    with provider() as endpoint:
        args.provider_port = endpoint.server_port
        with owned_host(args) as host:
            asyncio.run(ready(core))
            with opened(opts.app, root) as connection:
                pet = run_pet(connection, core, "attach")
                connection.send("chat")
                inspect(pet, lambda r: r["visible"] and not r["busy"])
                control(pet, "character", id=scope.character_id)
                inspect(pet, lambda r: not r["busy"] and r["character_id"] == scope.character_id)
                if opts.search:
                    first_search(pet, core, endpoint, out)
                control(pet, "conversation", id=scope.conversation_id)
                control(pet, "bind")
                inspect(pet, lambda r: r["send_enabled"] and r["scope"]["conversation_id"] == scope.conversation_id)
                if not opts.context_reset:
                    nav(pet, "older")
                    read_while_live(pet, endpoint, scope, core, out)
                if opts.context_reset:
                    previous, old_gate = held_turn(pet, endpoint, "旧上下文流式赋图")
                    try:
                        old_image, old_receipt = visual(pet, previous, "speaking")
                        assert old_image["command_id"] == old_receipt["command_id"]
                        prior = cash(core)[:2], len(endpoint.requests)
                        control(pet, "input", text="常驻合成草稿")
                        control(pet, "reset")
                        inspect(pet, lambda r: "旧回复" in r["reset_preview"])
                        control(pet, "confirmReset")
                        empty = inspect(pet, lambda r: r["context_generation"] == 2 and "新上下文" in r["page_status"])
                    finally:
                        old_gate.set()
                    assert empty["draft"] == "常驻合成草稿" and empty["history"] == ""
                    assert prior == (cash(core)[:2], len(endpoint.requests))
                    operation, gate = held_turn(pet, endpoint, "新上下文的赋图核对")
                    try:
                        image, receipt = visual(pet, operation, "speaking")
                        assert image["digest"] == pet.window()["image_digest"]
                        assert image["command_id"] == receipt["command_id"] and receipt["stages"][-1] == "completed"
                    finally:
                        gate.set()
                    inspect(pet, lambda r: not r["operation"] and "回复　" in r["history"])
                    ended = ipc(core, "get", operation=previous, **scope._asdict())
                    assert ended["turn_state"] == "cancelled" and not ended["response"]
                    save(out / "reset-preflight.json", dict(empty=empty, operation=operation, image=image, receipt=receipt,
                         previous=ended, old_image=old_image, old_receipt=old_receipt))
                search_state = None
                if opts.search:
                    open_search(pet)
                    search_control(pet, "input", text="我的工作日")
                    result = search_control(pet, "search")
                    while not result["items"] and result["more"]:
                        result = search_control(pet, "more")
                    search_state = search_control(pet, "view")
                    assert search_state["highlight"] == "我的工作日", search_state
                # Place only the windows owned by the test Renderer. WindowServer checks bounds without reading pixels.
                frame = pet.window()
                for index in range(frame["screens"]):
                    if index:
                        frame = pet.window("move","move")
                    if search_state and frame["screens"] > 1 and index == 0:
                        continue
                    chat = control(pet, "measureReadingWindow", screen=index)
                    windows = [frame["window_number"], chat["window"]]
                    if search_state:
                        windows += search_control(pet, "place", screen=index, pet_window=windows[0],
                                                  chat_window=windows[1])["windows"]
                    if subprocess.run([out/"visible-windows", *map(str, windows)]).returncode == 0:
                        break
                else:
                    raise AssertionError("No unobscured display for the pet and QuickChat")
                # The receipt and native image have been checked. Keep the measured windows open.
                def sample_search():
                    current = search_control(pet)
                    assert current["visible"] and current["preview"] and current["highlight"] == "我的工作日"
                    for key in ("windows", "searches", "locates", "items", "target", "page_bytes", "result_bytes"):
                        assert current[key] == search_state[key], key
                    assert max(current["page_bytes"], current["result_bytes"]) <= 120 * 1024
                    subprocess.run([out/"visible-windows", *map(str, windows)], check=True)
                    return {k:current[k] for k in ("windows", "searches", "locates", "page_bytes", "result_bytes")}
                cleanup = measure(pet, endpoint, core, out, None, FULL_RESIDENCY_SECONDS, connection,
                                  sample_search if opts.search else None)
            assert ipc(core, "status")["host_pid"] == host.pid
            ipc(core, "stop")
            assert host.wait(timeout=15) == 0
    for pid in cleanup:
        asyncio.run(gone(pid))
    trace = (json.loads(line) for line in (root / "trace.jsonl").read_text().splitlines())
    shutdown, = [r for r in trace if r["kind"] == "workshop_shutdown"]
    assert shutdown["timer_count"] == 0 and not shutdown["snapshot"]["active_timers"]
    exits = {name:json.loads((root / (name+"-exit.json")).read_bytes()) for name in ("launcher","connection")}
    assert exits["launcher"]["status"] == exits["connection"]["renderer_exit"] == 0
    save(out / "exit-cleanup.json", dict(status="passed", source=manifest["source"], pids_gone=sorted(cleanup),
         timers=0, host_exit=host.returncode, exits=exits))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--app", type=Path, required=True)
    cli.add_argument("--search", action="store_true", help="exercise A19 and retain the search and original windows")
    cli.add_argument("--context-reset", action="store_true", help="reset via AppKit and verify the new turn before measuring")
    run(cli.parse_args())
