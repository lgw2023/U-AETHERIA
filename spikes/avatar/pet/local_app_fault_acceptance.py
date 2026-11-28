"""Exercise lifecycle and dependency failures on isolated copies of the local app."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess

from local_app_acceptance import opened, run_pet, until
from m0.tests.integration import gone
from quick_chat_acceptance import ipc


def wait_gone(*pids):
    for pid in pids:
        if pid:
            asyncio.run(gone(pid))


def statuses(c, text):
    return until(c.state, lambda r: text in r["status"])


def launch(c, core, mode="owned"):
    c.send("launch", core=str(core), mode=mode)


def repair_cases(app, output):
    results = {}
    for name in ("python","node","dsh","mismatch","signature"):
        copy = output/(name+".app")
        shutil.copytree(app, copy)
        manifest = copy/"Contents/Resources/build.json"
        manifest.chmod(0o600)
        data = json.loads(manifest.read_bytes())
        if name in data["dependencies"]:
            data["dependencies"][name]["path"] = str(output/("missing-"+name))
        elif name == "mismatch":
            data["dependencies"]["node"]["version"] = "v0.0.0"
        else:
            data["source"] = "bad"
        manifest.write_text(json.dumps(data))
        if name != "signature":
            # Model a valid build pointing at an expired installation, without moving shared dependencies.
            for p in (copy/"Contents", copy/"Contents/MacOS", copy/"Contents/_CodeSignature"):
                p.chmod(0o700)
            subprocess.run(["/usr/bin/codesign","--force","--sign","-",copy],check=True)
        root = output/(name+"-profile")
        root.mkdir()
        with opened(copy, root) as c:
            row = statuses(c, "重新准备" if name=="mismatch" else "准备")
            assert not row["ready"] and not row["chat"] and not (root/"profile.json").exists()
            results[name] = row["status"]
    return results


def lifecycle(app, output):
    root, core = output/"profile", output/"中文 资料"
    root.mkdir()
    path = root/"profile.json"
    path.write_text("{")
    path.chmod(0o600)
    results = {}
    with opened(app, root) as c:
        assert "损坏" in c.state()["status"] and not c.state()["core"]
        missing = output/"missing"
        launch(c,missing,"attach")
        statuses(c,"不可用")
        assert not missing.exists() and path.read_text()=="{"
        too_long = output/("鲸"*36)
        launch(c,too_long)
        statuses(c,"103")
        assert not too_long.exists()
        loose = output/"permissions"
        loose.mkdir()
        loose.chmod(0o755)
        launch(c,loose)
        statuses(c,"0700")
        assert (loose.stat().st_mode & 0o777)==0o755 and not list(loose.iterdir())
        pet = run_pet(c,core,"owned")
        profile = json.loads(path.read_bytes())
        status = ipc(core,"status")
        bootstrap = c.state()
        c.send("close")
        until(c.state, lambda r:not r["visible"])
        racers = [subprocess.Popen([app/"Contents/MacOS/U-AETHERIA","-fixtureRoot",root],
                                   cwd="/",env={"PATH":"/usr/bin:/bin","HOME":str(Path.home())}) for _ in range(4)]
        assert all(p.wait(timeout=12)==0 for p in racers)
        until(c.state,lambda r:r["visible"] and r["pid"]==bootstrap["pid"])
        assert ipc(core,"status")["host_pid"]==status["host_pid"]
        assert len([r for r in pet.runtime.recent() if r["kind"]=="process_started"])==1
        old_renderer = pet.process.pid
        os.kill(old_renderer,signal.SIGKILL)
        r = until(pet.runtime.recent,lambda rows:any(e["kind"]=="pet_ready" and e["pid"]!=old_renderer for e in rows))
        new_renderer = next(e["pid"] for e in reversed(r) if e["kind"]=="pet_ready")
        assert ipc(core,"status")["host_pid"]==status["host_pid"]
        os.kill(status["core_pid"],signal.SIGKILL)
        new_core = until(lambda:ipc(core,"status"),lambda s:s.get("core_pid") and s["core_pid"]!=status["core_pid"])
        assert new_core["host_pid"]==status["host_pid"]
        os.kill(bootstrap["launcher"],signal.SIGKILL)
        statuses(c,"重新打开")
        wait_gone(status["host_pid"],new_core["core_pid"],new_renderer)
        results["faults"] = dict(bootstrap=bootstrap["pid"],renderer=[old_renderer,new_renderer],
                                 core=[status["core_pid"],new_core["core_pid"]],host=status["host_pid"])
    alias = output/"alias"
    alias.symlink_to(core,target_is_directory=True)
    with opened(app,root) as c:
        assert c.state()["core"]==str(core.resolve())
        c.send("launch",mode="owned",core=str(alias))
        until(c.state, lambda r:r["chat"])
        new_status = ipc(core,"status")
        assert profile==json.loads(path.read_bytes())
        c.send("disconnect")
        wait_gone(new_status["host_pid"],new_status["core_pid"])
    with opened(app,root) as c:
        other = output/"other"
        launch(c,other)
        until(c.state,lambda r:r["chat"])
        saved = json.loads(path.read_bytes())
        assert saved["id"]==profile["id"] and saved["ui"]!=profile["ui"]
    with opened(app,root) as c:
        other.rename(output/"moved")
        launch(c,other)
        statuses(c,"缺失")
        assert not other.exists() and json.loads(path.read_bytes())==saved
    results["saved"] = profile
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--mode",choices=["repair","lifecycle"],required=True)
    opts=p.parse_args()
    os.umask(0o077)
    opts.output.mkdir()
    result=(repair_cases if opts.mode=="repair" else lifecycle)(opts.app, opts.output)
    (opts.output/"summary.json").write_text(json.dumps(result,indent=2,ensure_ascii=False))
