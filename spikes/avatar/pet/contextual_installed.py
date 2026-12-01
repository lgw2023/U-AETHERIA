"""Operate the installed normal app's owned Host with a new isolated profile."""
import argparse
import asyncio
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from aetheria_m0.store import Store
from credential_signing_acceptance import cold, codesign
from history_window_acceptance import cash, save
from local_app_acceptance import until
from m0.tests.integration import gone
from proactive_installed import SETTINGS, renderer_controls
from quick_chat_acceptance import ipc


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    app, home, core = opts.app.resolve(), out/"home", out/"core"
    core.mkdir()
    root = home/"Library/Application Support/U-AETHERIA/Local"
    ui = root/"ui"/sha256(os.fsencode(core)).hexdigest()
    ui.mkdir(parents=True)
    with closing(Store(core/"core.sqlite")) as store:
        char = store.identity.create(dict(display_name="A23 安装验收角色"))["character_id"]
        scope = store.conversations.scope(char,store.conversations.create(char)["conversation_id"])
    save(ui/"chat-binding.json",dict(core=str(core),**scope._asdict()))
    helper = out/"pet-control"
    subprocess.run(["xcrun","clang","-fobjc-arc",Path(__file__).resolve().parents[1]/"tests/ContextResetControl.m",
                    "-framework","AppKit","-framework","ApplicationServices","-o",helper],check=True)
    build = json.loads((app/"Contents/Resources/build.json").read_bytes())
    binary = app/"Contents"/build["idle_helper"]["path"]
    assert sha256(binary.read_bytes()).hexdigest() == build["idle_helper"]["sha256"]
    assert codesign(binary) == build["idle_helper"]["cdhash"] and build["renderer"]["mode"] == "web"
    evidence = dict(build=build["source"], cdhash=codesign(app), helper=build["idle_helper"])
    def status():
        return ipc(core,"status")
    def context():
        return ipc(core,"proactive_status",**scope._asdict())["context"]

    with cold(app,opts.control,home,core) as window:
        initial = status()
        assert not initial["perception_helper_pids"] and initial["idle_metrics"]["samples"] == 0
        window.press("角色、文字服务与会话…")
        renderer, act, press = renderer_controls(app,window.labels()["pid"],helper)
        press("inspect")
        press("open-companion")
        press("companion-check",SETTINGS,"1")
        def button(label):
            press("companion-press",SETTINGS,label)
        def labels(text):
            return until(lambda:act("companion-state",SETTINGS),lambda r:r and any(text in v for v in r["labels"]))
        button("保存")
        button("启用")
        labels("已启用")
        button("根据电脑互动状态调整搭话")
        disclosure = labels("Provider")["labels"]
        button("取消")
        assert not context()["enabled"] and not status()["perception_helper_pids"]
        def grant():
            button("根据电脑互动状态调整搭话")
            button("同意采集并授权本机用途")
            row = until(status,lambda s:bool(s["perception_helper_pids"]))
            assert set(row["perception_helper_pids"]) == {"idle_state"}
            pid = row["perception_helper_pids"]["idle_state"]
            assert subprocess.check_output(["ps","-p",str(pid),"-o","comm="],text=True).strip() == str(binary)
            return pid
        first = grant()
        until(status,lambda s:s["idle_metrics"]["samples"] > 0)
        # An actual system observation is represented here only by successful sampling.
        labels("有效至")
        assert context()["state"] in ("active","idle","resumed")
        button("暂停感知")
        labels("已暂停")
        assert not status()["perception_helper_pids"] and not status()["idle_metrics"]["cached"]
        asyncio.run(gone(first))
        second = grant()
        button("撤销用途授权")
        labels("已撤销")
        assert context()["state"] == "revoked" and not status()["perception_helper_pids"]
        asyncio.run(gone(second))
        button("撤销空闲采集")
        button("撤销采集")
        def capture_status():
            with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro", uri=True)) as reader:
                return reader.execute("SELECT status FROM perception_grants WHERE data_category='idle_state'").fetchone()[0]
        until(capture_status, lambda state:state == "revoked")
        button("关闭情境模式")
        labels("未开启")
        assert context()["state"] == "off" and cash(core) == [0,0,0]
        evidence.update(disclosure=disclosure,system_api_sample=True,paused_pid=first,revoked_pid=second,
                        final_metrics=status()["idle_metrics"],host=initial["host_pid"],core=initial["core_pid"],renderer=renderer)
    for pid in (evidence["host"], evidence["core"], evidence["renderer"]):
        asyncio.run(gone(pid))
    save(out/"summary.json",dict(evidence,normal_exit=True,model_requests=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("app","control","output"):
        cli.add_argument("--"+name,type=Path,required=True)
    run(cli.parse_args())
