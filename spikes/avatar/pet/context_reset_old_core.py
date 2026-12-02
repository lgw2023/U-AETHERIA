"""Exercise the A20 QuickChat button against an isolated pre-reset Core bundle."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from context_preview_acceptance import save
from local_app_acceptance import opened, run_pet
from m0.tests.integration import eventually
from quick_chat import request
from quick_chat_acceptance import choose, control, inspect, ipc


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    state, ui = out / "core", out / "app"
    ui.mkdir()
    old = opts.old_app / "Contents/Resources/runtime"
    with (out / "host.log").open("w") as log:
        host = subprocess.Popen([sys.executable, "-B", "-m", "aetheria_m0", "--state", state,
                                 "start", "--adapter", "mock"], cwd=old, env=dict(os.environ, PYTHONPATH=str(old)),
                                stdout=log, stderr=log)
        try:
            owner = asyncio.run(eventually(lambda: request(state, "owner"), lambda row: row.get("owner_id"),
                                           "previous Core unavailable"))
            capability = "assisted_memory" if opts.assisted else "social_companion" if opts.social else "context_reset"
            assert owner.get("history_search") == 1 and capability not in owner
            ipc(state, "character_create", profile={"display_name": "旧版合成角色"})
            with opened(opts.app, ui) as connection:
                pet = run_pet(connection, state, "attach")
                connection.send("chat")
                inspect(pet, lambda r: r["visible"] and not r["busy"])
                bound = choose(pet, "旧版合成角色")
                draft = control(pet, "input", text="旧版保留的草稿")["draft"]
                if opts.assisted:
                    from memory_acceptance import act
                    from quick_chat_acceptance import send_from_field
                    send_from_field(pet, "我喜欢茶")
                    inspect(pet, lambda r: not r["operation"] and "回复" in r["history"])
                    control(pet, "input", text=draft)
                    sources = act(pet, "open")["sources"]
                    index, = [i for i,title in enumerate(sources) if title.endswith("　我喜欢茶")]
                    act(pet, "source", index=index)
                    helper = out/"control"
                    subprocess.run(["xcrun","clang","-fobjc-arc",Path(__file__).resolve().parents[1]/"tests/ContextResetControl.m",
                                    "-framework","AppKit","-framework","ApplicationServices","-o",helper],check=True)
                    cap = json.loads(subprocess.check_output([helper,opts.app/"Contents/Helpers/AetheriaPet.app",
                                                              str(pet.process.pid),"memory-capability","角色记忆"]))
                    assert cap == {"assisted":False,"local":True}, cap
                    assert act(pet,"assist")["evidence"] == ""
                    current = control(pet,"inspect")
                    current["notice"] = "A24 capability fallback to local extraction"
                elif opts.social:
                    assert control(pet,"social",social="open")["social"] == {"visible":False}
                    current = control(pet,"inspect")
                    helper = out/"control"
                    subprocess.run(["xcrun","clang","-fobjc-arc",Path(__file__).resolve().parents[1]/"tests/ContextResetControl.m",
                                    "-framework","AppKit","-framework","ApplicationServices","-o",helper],check=True)
                    cap = json.loads(subprocess.check_output([helper,opts.app/"Contents/Helpers/AetheriaPet.app",
                                                              str(pet.process.pid),"social-capability"]))
                    assert not cap["enabled"] and "升级本机 Core" in cap["help"]
                    current["notice"] = cap["help"]
                else:
                    control(pet, "reset")
                    current = inspect(pet, lambda r: "升级本机 Core" in r["notice"])
                assert current["scope"] == bound["scope"] and current["draft"] == draft
                assert (opts.assisted or current["history"] == bound["history"]) and not current["reset_preview"]
            with closing(sqlite3.connect((state/"core.sqlite").as_uri()+"?mode=ro", uri=True)) as db:
                counts = [db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                          for table in ("operations", "live_admissions")]
                assert counts == [int(opts.assisted), 0]
            save(out/"summary.json", dict(status="passed", notice=current["notice"], operations=counts[0], admissions=0,
                 old_build=json.loads((old.parent/"build.json").read_bytes())["source"],
                 app_build=json.loads((opts.app/"Contents/Resources/build.json").read_bytes())["source"]))
        finally:
            if host.poll() is None:
                try:
                    ipc(state, "stop")
                except OSError:
                    host.terminate()
                host.wait(timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assisted", action="store_true")
    parser.add_argument("--social",action="store_true")
    for name in ("app", "old-app", "output"):
        parser.add_argument("--"+name, required=True, type=Path)
    run(parser.parse_args())
