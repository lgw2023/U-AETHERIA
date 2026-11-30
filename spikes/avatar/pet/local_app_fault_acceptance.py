"""Exercise lifecycle and dependency failures on isolated copies of the local app."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
from hashlib import sha256
from contextlib import closing
import subprocess
from types import SimpleNamespace
from uuid import uuid4

from local_app_acceptance import opened, run_pet, until, usage
from m0.tests.integration import gone
from quick_chat import QuickChat
from quick_chat_acceptance import control, inspect, ipc, send_from_field
from character_lifecycle_acceptance import create_source
from m0.tests.provider import provider
from persona_review_acceptance import new_conversation
from service_recovery_acceptance import host
from service_settings_acceptance import apply, settings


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
            # codesign replaces the Mach-O signature and its sealed-resource inventory.
            for member in (copy, *copy.rglob("*")):
                member.chmod(member.stat().st_mode | 0o200)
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
        os.kill(new_status["host_pid"],signal.SIGTERM)
        statuses(c,"Core 不可用")
        assert not c.state()["chat"]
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
    # A saved, private backup recovers the same profile ID after a damaged primary.
    path.write_text("{")
    with opened(app,root) as c:
        assert "备份" in c.state()["status"] and c.state()["core"]==saved["core"]
        c.send("launch",core=str(core),mode="owned")
        c.send("quit")
    assert not (core/"host.sock").exists()
    results["startup_cancelled"] = True
    results["saved"] = profile
    return results


def external_generation(app, output):
    root, core = output/"app", output/"core"
    root.mkdir()
    with opened(app,root) as c:
        run_pet(c,core,"owned")
    saved = json.loads((root/"profile.json").read_bytes())
    assert saved["mode"]=="owned"
    deps = json.loads((app/"Contents/Resources/build.json").read_bytes())["dependencies"]
    args = SimpleNamespace(core_state=core, node=deps["node"]["path"], dsh=deps["dsh"]["path"])
    # Keep separate trace sequences for the two bootstraps.
    (root/"trace.jsonl").rename(output/"first.jsonl")
    with provider() as endpoint, host(args,Path(__file__).resolve().parents[3],"live",endpoint) as proc:
        with opened(app,root) as c:
            launch(c,core)
            statuses(c,"已有 Host")
            assert ipc(core,"status")["host_pid"]==proc.pid
            pet=run_pet(c,core,"attach")
            c.send("chat")
            inspect(pet,lambda r:r["visible"] and not r["busy"])
            card=create_source(pet,core)
            settings(pet,"open")
            apply(pet,endpoint)
            settings(pet,"close")
            scope=new_conversation(pet)
            assert card["character_id"]==scope["character_id"]
            gate=endpoint.hold("退出本机应用后继续回复")
            send_from_field(pet,"退出本机应用后继续回复")
            row=inspect(pet,lambda r:r["operation"] and r["cancel_enabled"] and "回复　" in r["history"])
            op=row["operation"]
            owner=ipc(core,"owner")
            service_scope={k:owner[k] for k in ("owner_id","host_id")}
            applied=ipc(core,"service_status",**service_scope)["applied"]
            assert applied["credential_source"]=="environment" and applied["credential_available"]
            original=ipc(core,"status")
            c.send("credential_preview")
            c.send("credential_stop")
            c.send("credential_save",value=uuid4().hex)
            controls=c.state()
            assert not controls["can_stop"] and not controls["can_edit"] and controls["secret_empty"]
            assert ipc(core,"status")["host_pid"]==original["host_pid"]==proc.pid
            assert ipc(core,"status")["dsh_pid"]==original["dsh_pid"]
        try:
            assert ipc(core,"status")["host_pid"]==proc.pid
            assert ipc(core,"service_status",**service_scope)["applied"]==applied
            pending=ipc(core,"get",**scope,operation=op)
            assert pending["turn_state"]=="running"
        finally:
            gate.set()
        completed=until(lambda:ipc(core,"get",**scope,operation=op),lambda r:r["turn_state"]=="completed")
        assert completed["turn_id"]==pending["turn_id"] and len(endpoint.requests)==1
        return dict(external_host=proc.pid,operation=op,turn=completed["turn_id"],requests=1,
                    credential_source=applied["credential_source"], credential_controls_blocked=True)


def pending_recovery(app, output):
    root, core = output/"app", output/"core"
    root.mkdir()
    with provider() as endpoint:
        endpoint.key = "fixture-" + uuid4().hex
        with opened(app, root, endpoint.key) as c:
            pet = run_pet(c, core, "owned")
            c.send("chat")
            inspect(pet, lambda r: r["visible"] and not r["busy"])
            card = create_source(pet, core)
            settings(pet, "open")
            apply(pet, endpoint)
            settings(pet, "close")
            scope = new_conversation(pet)
            gate = endpoint.hold("保留原回合核对")
            try:
                send_from_field(pet, "保留原回合核对")
                running = inspect(pet, lambda r: r["cancel_enabled"] and "回复　" in r["history"])
                operation = running["operation"]
                read_turn = lambda: ipc(core, "get", **scope, operation=operation)
                before = read_turn()
                dsh = ipc(core, "status")["dsh_pid"]
                os.kill(dsh, signal.SIGKILL)
                wait_gone(dsh)
                until(read_turn, lambda r: r["turn_state"] == "unknown")
            finally:
                gate.set()
            ui = Path(json.loads((root/"profile.json").read_bytes())["ui"])
            # Persist through A15's real prepare call and model a lost native acknowledgment.
            original = QuickChat(SimpleNamespace(core_state=core, state=ui, conversation=None), None)
            target = {k: card[k] for k in ("owner_id", "character_id")}
            receipt = asyncio.run(original.conversation("chat_prepare_create", target))
            file = original.creation_file(target["owner_id"], target["character_id"])
            assert json.loads(file.read_bytes())["request_key"] == receipt["request_key"]
            assert usage(core) == len(endpoint.requests) == 1
        with opened(app, root, endpoint.key) as c:
            pet = run_pet(c, core, "owned")
            c.send("chat")
            inspect(pet, lambda r: r["scope"] == scope and "回复结果未知" in r["history"] and r["create_title"] == "继续新建")
            after = read_turn()
            assert after["turn_state"] == "unknown" and after["response"] is None
            assert all(before[k] == after[k] for k in ("id", "turn_id", "session", "message", "attempt", "turn"))
            control(pet, "create")
            expected = receipt["receipt"]["conversation_id"]
            inspect(pet, lambda r: r["scope"].get("conversation_id") == expected and not r["busy"])
            assert not file.exists() and len(ipc(core, "conversation_list", character_id=scope["character_id"])["items"]) == 2
            assert usage(core) == len(endpoint.requests) == 1
        return dict(operation=operation, turn=after["turn_id"], attempt=after["attempt"],
                    pending_key=receipt["request_key"], recovered_conversation=expected, requests=1, admissions=1)


def imported(app, output, seed):
    root,core=output/"app",output/"core"
    root.mkdir()
    core.mkdir()
    def snapshot(db):
        tables=("characters","character_profiles","conversations","conversation_history","conversation_turns",
                "conversation_receipts","service_operations","live_admissions")
        result={}
        for table in tables:
            rows=list(db.execute(f"select * from {table} order by rowid"))
            result[table]=dict(count=len(rows),sha256=sha256(repr(rows).encode()).hexdigest())
        return result
    with closing(sqlite3.connect(seed.resolve().as_uri()+"?mode=ro",uri=True)) as old:
        assert not old.execute("select count(*) from queue").fetchone()[0]
        before=snapshot(old)
        assert before["conversations"]["count"] and before["conversation_history"]["count"]
        with closing(sqlite3.connect(core/"core.sqlite")) as new:
            old.backup(new)
    with opened(app,root) as c:
        pet=run_pet(c,core,"owned")
        c.send("chat")
        state=inspect(pet,lambda r:r["visible"] and not r["busy"] and r["character"])
        assert not state["scope"] and ipc(core,"status")["runtime"]=="unconfigured"
    with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        assert snapshot(db)==before
    return dict(seed=str(seed),verified_tables=before,selected=state["character"])


def crash_budget(app,output):
    root,core=output/"app",output/"core"
    root.mkdir()
    with opened(app,root) as c:
        pet=run_pet(c,core,"owned")
        status=ipc(core,"status")
        renderer=pet.process.pid
        stopped=[]
        for attempt in range(3):
            cursor=pet.runtime.sequence
            stopped.append(renderer)
            os.kill(renderer,signal.SIGKILL)
            if attempt < 2:
                rows=until(lambda:pet.runtime.recent(cursor),lambda events:any(e["kind"]=="pet_ready" for e in events))
                renderer=next(e["pid"] for e in rows if e["kind"]=="pet_ready")
                assert renderer not in stopped and ipc(core,"status")["host_pid"]==status["host_pid"]
        row=until(c.state,lambda r:r["ready"] and not r["chat"])
        wait_gone(*stopped,status["host_pid"],status["core_pid"])
        return dict(retired=stopped,status=row["status"],host=status["host_pid"])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app",required=True,type=Path)
    p.add_argument("--output",required=True,type=Path)
    p.add_argument("--mode",choices=["repair","lifecycle","external","imported","budget","pending"],required=True)
    p.add_argument("--seed",type=Path,help="clean A15 synthetic core.sqlite for imported mode")
    opts=p.parse_args()
    os.umask(0o077)
    opts.output.mkdir()
    if opts.mode=="imported":
        if not opts.seed:
            p.error("imported needs --seed pointing to an isolated A15 fixture")
        result=imported(opts.app,opts.output,opts.seed)
    else:
        result={"repair":repair_cases, "lifecycle":lifecycle, "external":external_generation,
                "budget":crash_budget, "pending":pending_recovery}[opts.mode](opts.app,opts.output)
    (opts.output/"summary.json").write_text(json.dumps(result,indent=2,ensure_ascii=False))
