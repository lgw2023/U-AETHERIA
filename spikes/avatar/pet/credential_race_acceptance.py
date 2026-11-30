"""Drive stale confirmation, a contested Host lock and duplicate native writes on a disposable Core."""
import argparse
import fcntl
import json
import os
from pathlib import Path
from uuid import uuid4

from credential_acceptance import count_authentication, edit, fields, review, scan
from local_app_acceptance import (chat_turn, create_source, inspect, ipc, manage, opened, provider,
                                  run_pet, settings, until, usage)


def start(c, core):
    pet = run_pet(c,core,"owned")
    c.send("chat")
    inspect(pet,lambda r:r["visible"] and not r["busy"])
    return pet


def stop(c):
    c.send("credential_preview")
    until(c.state,lambda r:r["can_stop"])
    c.send("credential_stop")
    return until(c.state,lambda r:r["can_edit"])


def run(opts):
    os.umask(0o077)
    opts.output.mkdir()
    root,core=opts.output/"app",opts.output/"db"
    root.mkdir()
    k1,k2=uuid4().hex,uuid4().hex
    with provider() as endpoint, count_authentication() as matches:
        endpoint.key=k1
        with opened(opts.app,root) as c:
            pet=start(c,core)
            card=create_source(pet,core)
            manage(pet,"open")
            convo=manage(pet,"create")["selected"]
            scope=dict(character_id=card["character_id"],conversation_id=convo["conversation_id"])
            manage(pet,"bind")
            review(pet,endpoint)
            r=settings(pet)
            c.send("credential_preview")
            until(c.state,lambda row:row["can_stop"])
            host=ipc(core,"status")["host_pid"]
            # A second Core client changes the revision after the Bootstrap confirmation was prepared.
            target={k:r["status"][k] for k in ("owner_id","host_id")}
            key=uuid4().hex
            ipc(core,"service_apply",**target,expected_revision=r["status"]["revision"],draft=r["draft"],
                review_key=r["checked"]["request_key"],request_key=key)
            until(lambda:ipc(core,"service_receipt",**target,request_key=key),lambda row:row["state"]=="failed")
            c.send("credential_stop")
            stale=until(c.state,lambda row:"重新" in row["credential"])
            assert stale["chat"] and not stale["can_edit"] and ipc(core,"status")["host_pid"]==host
            assert settings(pet,"refresh")["draft"]["endpoint"]==fields(endpoint)["endpoint"]
            review(pet,endpoint)
            assert "缺少凭据" in stop(c)["credential"]
            # Fault injection takes the same lock as a Host while the editor is open.
            with (core/"host.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                c.send("credential_save",value=k2)
                rejected=until(c.state,lambda row:"Host 正在运行" in row["credential"])
                assert rejected["secret_empty"] and not rejected["can_edit"]
            assert not usage(core) and not matches
        with opened(opts.app,root) as c:
            pet=start(c,core)
            assert not review(pet,endpoint)["credential_available"]
            stop(c)
            c.send("credential_save",value=k1)
            c.send("credential_save",value=k2)
            c.send("credential_remove")
            until(c.state,lambda row:"已保存，尚未连接" in row["credential"] and row["secret_empty"])
            assert not usage(core) and not matches
        with opened(opts.app,root) as c:
            pet=start(c,core)
            r=review(pet,endpoint)
            assert r["credential_available"] and r["used_calls"]==0
            assert settings(pet,"apply")["status"]["state"]=="ready"
            settings(pet,"close")
            chat_turn(pet,endpoint,scope,"双击仍使用第一个值")
            assert matches=={(endpoint.server_port,True):1} and usage(core)==1
            review(pet,endpoint)
            edit(c)
        report=dict(stale_confirmation_blocked=True,host_preserved=True,contested_lock_blocked=True,
                    duplicate_write_blocked=True,late_remove_blocked=True,management_requests=0,
                    management_admissions=0,chat_requests=1,chat_admissions=1,auth_match=True,
                    files_scanned=scan([opts.output,opts.app],[k1,k2]))
        (opts.output/"summary.json").write_text(json.dumps(report,indent=2))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("app","output"):
        p.add_argument("--"+arg,type=Path,required=True)
    run(p.parse_args())
