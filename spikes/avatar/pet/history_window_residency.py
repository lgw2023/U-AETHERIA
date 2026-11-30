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

from aetheria_m0.store import Store
from history_window_acceptance import measure, nav, read_while_live, save
from history_window_fixture import fixture
from local_app_acceptance import opened, run_pet
from quick_chat_acceptance import control, inspect, ipc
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
    (ui / "window.plist").write_bytes(plistlib.dumps(dict(top=True, placement=dict(width=186,x=.02,y=.02))))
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
                control(pet, "conversation", id=scope.conversation_id)
                control(pet, "bind")
                inspect(pet, lambda r: r["send_enabled"] and r["scope"]["conversation_id"] == scope.conversation_id)
                nav(pet, "older")
                read_while_live(pet, endpoint, scope, core, out)
                # Place only the two test windows. WindowServer checks bounds without reading pixels.
                frame = pet.window()
                for index in range(frame["screens"]):
                    if index:
                        frame = pet.window("move","move")
                    chat = control(pet, "measureReadingWindow", screen=index)
                    if subprocess.run([out/"visible-windows",str(frame["window_number"]),str(chat["window"])]).returncode == 0:
                        break
                else:
                    raise AssertionError("No unobscured display for the pet and QuickChat")
                # The receipt and native image have been checked. Keep the same two windows open.
                cleanup = measure(pet, endpoint, core, out, None, 1800, connection)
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
    run(cli.parse_args())
