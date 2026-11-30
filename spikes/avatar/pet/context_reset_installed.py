"""Exercise a normal, signed build through LaunchServices and its actual AppKit controls."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

from aetheria_m0.store import Store
from context_preview_acceptance import save
from credential_signing_acceptance import cold, codesign
from local_app_acceptance import ipc, until, usage
from m0.tests.context_reset_integration import COMBINED_CATEGORIES, seed
from m0.tests.live_integration import configure
from m0.tests.provider import provider


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    home, core = out/"home", out/"core"
    home.mkdir()
    core.mkdir()
    root = home/"Library/Application Support/U-AETHERIA/Local"
    app = opts.app.resolve()
    renderer = app/"Contents/Helpers/AetheriaPet.app"
    helper = out/"chat-control"
    subprocess.run(["xcrun", "clang", "-fobjc-arc", Path(__file__).resolve().parents[1]/"tests/ContextResetControl.m",
                    "-framework", "AppKit", "-framework", "ApplicationServices", "-o", helper], check=True)
    with closing(Store(core/"core.sqlite")) as store:
        scope, _ = seed(store)
    ui = root/"ui"/sha256(os.fsencode(core)).hexdigest()
    ui.mkdir(parents=True)
    (ui/"chat-binding.json").write_text(json.dumps(dict(core=str(core), character_id=scope.character_id,
                                                         conversation_id=scope.conversation_id)))
    with provider() as endpoint:
        route = configure(core, endpoint, categories=COMBINED_CATEGORIES)
        endpoint.responder = lambda text, archive: "本机回信 " + text
        with cold(app, opts.control, home, core, fixture_env={route["credential_ref"]:endpoint.key}) as connection:
            bootstrap = connection.labels()
            assert bootstrap["path"] == str(app)
            connection.press("角色、文字服务与会话…")
            def children(pid):
                result = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True)
                return [int(p) for p in result.stdout.split()]
            def renderer_pid():
                for launcher in children(bootstrap["pid"]):
                    for pid in children(launcher):
                        command = subprocess.run(["ps","-p",str(pid),"-o","comm="], capture_output=True, text=True)
                        if command.stdout.strip() == str(renderer/"Contents/MacOS/AetheriaPet"):
                            return pid
            pid = until(renderer_pid, bool)
            def act(action, *args):
                r = subprocess.run([helper,renderer,str(pid),action,*args], capture_output=True)
                return (json.loads(r.stdout) if r.stdout else True) if r.returncode == 0 else None
            def press(title):
                until(lambda: act("press", title), bool)
            def enter(text):
                until(lambda: act("input", text), bool)
            def chat(text):
                enter(text)
                press("发送")
                return until(lambda: act("inspect"), lambda r: r and "回复　本机回信 "+text in r["history"])
            old = chat("安装前界标记 工作日")
            enter("安装验收草稿")
            press("重新开始上下文…")
            until(lambda: act("inspect"), lambda r: r and r["preview"])
            press("重新开始")
            empty = until(lambda: act("inspect"), lambda r: r and not r["preview"] and r["history"] == "")
            assert empty["draft"] == "安装验收草稿" and len(endpoint.requests) == usage(core) == 1
            current = ipc(core, "conversation_status", **scope._asdict())
            assert current["context_generation"] == 2 and current["conversation_id"] == scope.conversation_id
            final = chat("安装新一轮 工作日")
            assert "安装前界标记" not in final["history"] and endpoint.archives["安装新一轮 工作日"]["turns"] == []
            assert len(endpoint.requests) == usage(core) == 2
            core_status = ipc(core,"status")
        exits = json.loads((root/"connection-exit.json").read_bytes())
        assert exits["renderer_pid"] == pid and exits["renderer_exit"] == exits["owned_host_exit"] == 0
        assert json.loads((root/"launcher-exit.json").read_bytes())["status"] == 0
        for owned in (pid, bootstrap["pid"], core_status["host_pid"], core_status["core_pid"], core_status["dsh_pid"]):
            try:
                os.kill(owned, 0)
            except ProcessLookupError:
                continue
            raise AssertionError(f"owned PID {owned} remained")
        save(out/"summary.json", dict(app=str(app), build=json.loads((app/"Contents/Resources/build.json").read_bytes())["source"],
            cdhash=codesign(app), bootstrap=bootstrap["pid"], renderer=pid, old=old, empty=empty, current=current, final=final,
            received=endpoint.requests, exits=exits, admissions=2, external=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("app", "output", "control"):
        parser.add_argument("--"+name, type=Path, required=True)
    run(parser.parse_args())
