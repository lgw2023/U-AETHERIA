"""Native A17 acceptance. Secrets exist only in memory, the private fixture pipe and Keychain."""
import argparse
import asyncio
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import stat
import signal
import subprocess
from uuid import uuid4
from unittest.mock import patch

from m0.tests.provider import Handler
from quick_chat_acceptance import send_from_field

from local_app_acceptance import (Observed, chat_turn, control, create_source, gone, inspect, ipc, manage,
                                  opened, place, provider, REF, resident, run_pet, save, settings, until, usage)


@contextmanager
def count_authentication():
    # Count rejected requests too. Header values never enter the observations.
    matches = Counter()
    post = Handler.do_POST
    def observed(handler):
        matched = handler.headers.get("x-api-key") == handler.server.key
        matches[(handler.server.server_port, matched)] += 1
        return post(handler)
    with patch.object(Handler, "do_POST", observed):
        yield matches


def edit(c, value=None, interrupt=None):
    c.send("credential_preview")
    until(c.state, lambda r: r["can_stop"])
    c.send("credential_stop")
    until(c.state, lambda r: r["can_edit"])
    if interrupt:
        pid = c.state()["pid"]
        c.send("credential_interrupt", stage=interrupt)
    if value is None:
        c.send("credential_remove")
    else:
        c.send("credential_save", value=value)
    if interrupt:
        until(lambda: Observed(pid).poll(), lambda code: code == 0)
        return
    msg = "已保存，尚未连接" if value else "已移除，尚未连接"
    state = until(c.state, lambda r: msg in r["credential"] and r["secret_empty"])
    assert not state["chat"]
    return state


def fields(endpoint):
    return dict(service="本机文字服务", endpoint=f"http://127.0.0.1:{endpoint.server_port}",
                model="deepseek-flash", credential_ref=REF, max_calls=6, max_output_tokens=180)


def review(pet, endpoint):
    settings(pet,"open")
    settings(pet,"fill",fields=fields(endpoint))
    settings(pet,"save")
    r = settings(pet,"review")["checked"]["review"]
    assert r["messages_url"] == fields(endpoint)["endpoint"]+"/v1/messages"
    return r


def scan(roots, keys):
    checked = 0
    for root in roots:
        for path in root.rglob("*"):
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            data = path.read_bytes()
            assert not any(k.encode() in data for k in keys), path
            checked += 1
    return checked


def run(opts):
    os.umask(0o077)
    opts.output.mkdir()
    root = opts.output/"app"
    root.mkdir()
    ui = root/"ui"/sha256(os.fsencode(opts.core.resolve())).hexdigest()
    ui.mkdir(parents=True)
    (ui/"window.plist").write_bytes(plistlib.dumps(dict(top=True, placement=dict(width=186,x=.04,y=.02))))
    if opts.seconds:
        src = Path(__file__).resolve().parents[1]/"tests/VisibleWindows.m"
        subprocess.run(["xcrun","clang","-fobjc-arc",src,"-framework","Foundation","-framework","CoreGraphics",
                        "-o",opts.output/"visible-windows"],check=True)
    keys = [uuid4().hex for _ in range(3)]
    results = {}
    @contextmanager
    def connect(shadow=None):
        with opened(opts.app, root, shadow) as c:
            pet = run_pet(c, opts.core, "owned")
            c.send("chat")
            inspect(pet, lambda r:r["visible"] and not r["busy"])
            status = ipc(opts.core, "status")
            pids = [c.state()["pid"], c.state()["launcher"], pet.process.pid,
                    *(status[k] for k in ("host_pid","core_pid","dsh_pid") if status[k])]
            argv = subprocess.check_output(["ps","-p",",".join(map(str,pids)),"-o","command="])
            renderer_env = subprocess.check_output(["ps","eww","-p",str(pet.process.pid),"-o","command="])
            assert not any(k.encode() in argv+renderer_env for k in keys)
            yield c, pet
        for pid in pids:
            asyncio.run(gone(pid))
        assert json.loads((root/"launcher-exit.json").read_bytes())["status"] == 0
    with provider() as a, provider() as b, count_authentication() as matches:
        a.key,b.key=keys[0],keys[2]
        for ep in (a,b):
            ep.responder=lambda text,archive:"本机凭据合成回复"
        with connect() as (c,pet):
            assert not (opts.core/"live-route.json").exists()
            card = create_source(pet, opts.core)
            manage(pet,"open")
            conversation = manage(pet,"create")["selected"]
            scope = dict(character_id=card["character_id"], conversation_id=conversation["conversation_id"])
            manage(pet,"bind")
            inspect(pet,lambda r:r["scope"]==scope)
            assert not review(pet,a)["credential_available"]
            edit(c,keys[0])
            assert not (opts.core/"live-route.json").exists()
            assert not a.requests and not b.requests and not usage(opts.core)
        # A second empty Core uses the same ref and recipient while A's item still exists.
        other = opts.core.with_name(opts.core.name+"-other")
        with opened(opts.app, root) as c:
            pet = run_pet(c, other, "owned")
            c.send("chat")
            inspect(pet, lambda r:r["visible"] and not r["busy"])
            # Service settings are available independent of a bound character.
            create_source(pet,other)
            cross = review(pet,a)
            assert not cross["credential_available"]
            c.send("credential_preview")
            until(c.state,lambda r:r["can_stop"])
            c.send("credential_stop")
            row=until(c.state,lambda r:r["can_edit"])
            assert "缺少凭据" in row["credential"] and not usage(other)
        with connect() as (c,pet):
            r = settings(pet,"open")
            assert r["draft"]["endpoint"] == fields(a)["endpoint"] and r["status"]["state"] == "unconfigured"
            status=settings(pet,"review")["checked"]["review"]
            assert status["credential_source"] == "keychain" and status["credential_available"]
            grant=status["grant"]
            assert settings(pet,"apply")["status"]["state"] == "ready"
            settings(pet,"close")
            inspect(pet,lambda r:r["scope"]==scope)
            pet.window("restore","restored")
            placement = place(opts,c,pet) if opts.seconds else None
            for i in range(2):
                out=opts.output/f"turn-{i+1}"
                out.mkdir()
                chat_turn(pet,a,scope,f"合成凭据第{i+1}轮",out,
                          verify_paint=(lambda:subprocess.run(placement[2],check=True)) if placement else None)
            assert usage(opts.core) == len(a.requests) == 2
            results.update(scope=scope,grant=grant,management_requests=0,management_admissions=0,first_chat=2)
            save(opts.output/"first.json",results)
            if placement:
                before=c.state()["credential_reads"]
                results["residency"]=resident(opts,c,pet,a,placement)
                assert c.state()["credential_reads"]==before and c.state()["secret_empty"]
                save(opts.output/"residency.json",results)
        if opts.seconds:
            samples=json.loads((opts.output/"samples.json").read_bytes())
            for pid in {m["pid"] for sample in samples for m in sample["resources"].values()}:
                asyncio.run(gone(pid))
            trace=[json.loads(line) for line in (root/"trace.jsonl").read_bytes().splitlines()]
            last=next(r for r in reversed(trace) if r["kind"]=="workshop_shutdown")
            assert last["timer_count"]==0 and not last["snapshot"]["active_timers"]
            results["residency"].update(timers_after_exit=0, observed_processes_remaining=0,
                                        keychain_idle_reads=0, credential_input_empty=True)
            save(opts.output/"residency.json",results)
        with connect() as (c,pet):
            history=inspect(pet,lambda r:"合成凭据第2轮" in r["history"])
            assert history["scope"] == scope
            r=review(pet,a)
            assert r["grant"]==grant and r["used_calls"]==2
            edit(c,keys[1],interrupt="before")
        with connect() as (c,pet):
            assert "部分完成" in c.state()["credential"]
            assert review(pet,a)["used_calls"]==2
            edit(c,keys[1],interrupt="after")
            a.key=keys[1]
        with connect() as (c,pet):
            assert "上次操作已完成" in c.state()["credential"]
            assert review(pet,a)["used_calls"]==2
            settings(pet,"close")
            chat_turn(pet,a,scope,"替换后的凭据")
            assert not review(pet,b)["credential_available"]
            assert settings(pet,"apply")["status"]["applied"]["grant"]==grant
            review(pet,b)
            c.send("credential_preview")
            until(c.state,lambda r:"停用当前接收方" in r["credential"])
            assert settings(pet,"disable")["status"]["state"]=="disabled"
            assert not review(pet,b)["credential_available"]
            edit(c,keys[2])
            assert len(a.requests)==usage(opts.core)==3 and not b.requests
        with connect() as (c,pet):
            r=review(pet,b)
            assert r["credential_available"] and r["used_calls"]==0
            assert settings(pet,"apply")["status"]["state"]=="ready"
            settings(pet,"close")
            chat_turn(pet,b,scope,"接收方 B")
            review(pet,b)
            edit(c)
        with connect(keys[2]) as (c,pet):
            assert ipc(opts.core,"status")["runtime"]=="credential_missing"
            assert not review(pet,b)["credential_available"]
            assert settings(pet,"disable")["status"]["state"]=="disabled"
            assert not review(pet,a)["credential_available"]
            # Select the already existing A item by stopping, then leave it untouched.
            c.send("credential_preview")
            until(c.state,lambda r:r["can_stop"])
            c.send("credential_stop")
            until(c.state,lambda r:r["can_edit"] and "可读取" in r["credential"])
        with connect() as (c,pet):
            r=review(pet,a)
            assert r["credential_available"] and r["grant"]==grant and r["used_calls"]==3
            assert settings(pet,"apply")["status"]["state"]=="ready"
            settings(pet,"close")
            chat_turn(pet,a,scope,"回到接收方 A")
            if opts.fault_turn:
                text = "移除钥匙串后只读核对原回合"
                gate = a.hold(text)
                try:
                    send_from_field(pet,text)
                    row = inspect(pet,lambda r:r["operation"] and r["cancel_enabled"])
                    operation = row["operation"]
                    read_turn = lambda: ipc(opts.core,"get",operation=operation,**scope)
                    before = until(read_turn,lambda r:r.get("attempt") and r.get("turn"))
                    until(lambda:len(a.requests),lambda count:count==5)
                    dsh = ipc(opts.core,"status")["dsh_pid"]
                    os.kill(dsh,signal.SIGKILL)
                    asyncio.run(gone(dsh))
                    until(read_turn,lambda r:r["turn_state"]=="unknown")
                finally:
                    gate.set()
            review(pet,a)
            edit(c)
        with connect(keys[1]) as (c,pet):
            assert ipc(opts.core,"status")["runtime"]=="credential_missing"
            assert not review(pet,a)["credential_available"]
            settings(pet,"close")
            if opts.fault_turn:
                after=read_turn()
                assert after["turn_state"]=="unknown" and after["response"] is None
                assert all(after[k]==before[k] for k in ("id","session","message","turn_id","attempt","turn"))
                inspect(pet,lambda r:"回复结果未知" in r["history"])
                results["unknown"]={k:after[k] for k in ("id","turn_id","attempt")}
            control(pet,"input",text="移除后保留的草稿")
            control(pet,"send")
            inspect(pet,lambda r:not r["busy"] and "草稿已保留" in r["notice"])
        count_a=4+int(opts.fault_turn)
        assert [len(a.requests),len(b.requests),usage(opts.core)]==[count_a,1,count_a+1]
        assert matches == {(a.server_port, True):count_a, (b.server_port, True):1}
        assert not a.discovery_requests and not b.discovery_requests
        results.update(requests_A=count_a, requests_B=1, admissions=count_a+1, external_requests=0,
                       auth_matches=count_a+1, auth_mismatches=0, cross_domain_missing=True,
                       files_scanned=scan([opts.core,other,opts.output,opts.app],keys))
        save(opts.output/"summary.json",results)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("app","core","output"):
        parser.add_argument("--"+arg,type=Path,required=True)
    parser.add_argument("--fault-turn",action="store_true")
    parser.add_argument("--seconds",type=int,default=0)
    run(parser.parse_args())
