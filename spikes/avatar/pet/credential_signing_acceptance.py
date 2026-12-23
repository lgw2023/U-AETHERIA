"""LaunchServices and AX checks of normal signed bundles in an isolated Foundation home."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sqlite3
from contextlib import closing
from uuid import uuid4

from local_app_acceptance import ipc, until, usage
from credential_acceptance import scan
from aetheria_m0.live import BASE_CATEGORIES


def codesign(app):
    subprocess.run(["codesign","--verify","--deep","--strict",app],check=True)
    info = subprocess.run(["codesign","-dvvv",app],check=True,capture_output=True,text=True)
    return next(s.split("=")[1] for s in info.stderr.splitlines() if s.startswith("CDHash="))


class InstalledWindow:
    def __init__(self, app, control):
        self.app, self.control = app, control

    def act(self, action, *args, value=None):
        result = subprocess.run([self.control,self.app,action,*args],input=value,capture_output=True,timeout=8)
        if result.returncode:
            raise RuntimeError(f"native control {action} returned {result.returncode}")
        return result.stdout

    def labels(self):
        try:
            return json.loads(self.act("status"))
        except RuntimeError:
            return {}

    def wait(self, text):
        return until(self.labels,lambda s:any(text in label for label in s.get("labels",[])),40)

    def press(self, title):
        self.act("press",title)

    def manage(self):
        self.press("管理已核对目标的凭据…")
        self.wait("确认停止当前自有连接")
        self.press("停止本应用的连接并管理")
        self.wait("尚未连接")


@contextmanager
def cold(app, control, home, core, *, fixture_env=None, adapter="live", attach=False):
    extra = [arg for name, value in (fixture_env or {}).items() for arg in ("--env", f"{name}={value}")]
    launch = subprocess.Popen(["open","-n","-W","--env",f"CFFIXED_USER_HOME={home}",*extra,app],
                              env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin"},cwd="/")
    window = InstalledWindow(app,control)
    try:
        running = until(window.labels,lambda s:s.get("path")==str(app))
        lock = home/"Library/Application Support/U-AETHERIA/Local/instance.lock"
        # Verify the live Bootstrap owns the isolated directory before touching any control.
        def owns_lock():
            return subprocess.run(["/usr/sbin/lsof","-a","-p",str(running["pid"]),str(lock)],
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode == 0
        until(owns_lock, bool, 12)
        until(window.labels, lambda s:any("连接方式后" in label or "核对目录后连接" in label
                                         for label in s.get("labels",[])))
        window.act("core",str(core))
        if attach:
            window.act("select", "连接已有 Host")
        window.press("保存并连接")
        window.wait(f"已连接 · {adapter} Host")
        yield window
    finally:
        if launch.poll() is None:
            window.act("quit")
        assert launch.wait(timeout=35)==0
    root=home/"Library/Application Support/U-AETHERIA/Local"
    profile=json.loads((root/"profile.json").read_bytes())
    assert profile["core"]==str(core)
    assert json.loads((root/"launcher-exit.json").read_bytes())["status"]==0


def seed_review(home,core):
    # This signing-only fixture supplies the same non-secret draft as ServiceWindow.
    # The packaged UI matrix independently drives the actual A14 text fields.
    profile=json.loads((home/"Library/Application Support/U-AETHERIA/Local/profile.json").read_bytes())
    owner=ipc(core,"owner")
    scope={name:owner[name] for name in ("owner_id","host_id")}
    status=ipc(core,"service_status",**scope)
    draft=dict(service="签名验证",provider="deepseek-official",endpoint="http://127.0.0.1:1",
               model="deepseek-flash",credential_ref="AETHERIA_A17_SIGNING_KEY",data_categories=BASE_CATEGORIES,
               max_calls=1,max_output_tokens=32)
    key=uuid4().hex
    result=ipc(core,"service_review",**scope,request_key=key,expected_revision=status["revision"],draft=draft)
    assert result["state"]=="reviewed"
    file=Path(profile["ui"])/"service-{host_id}-{owner_id}.plist".format(**scope)
    file.write_bytes(plistlib.dumps(dict(review_key=key,draft=draft)))


def run(opts):
    os.umask(0o077)
    home = opts.output/"home"
    home.mkdir(parents=True)
    core = opts.output/"db"
    before=codesign(opts.app)
    if opts.smoke:
        with cold(opts.app,opts.control,home,core) as window:
            status=ipc(core,"status")
            assert status["runtime"]=="unconfigured" and not status["dsh_pid"] and usage(core)==0
            row=window.labels()
            result=dict(opened_path=row["path"],pid=row["pid"],build=json.loads(
                (opts.app/"Contents/Resources/build.json").read_bytes())["source"],
                CDHash=before,host=status["host_pid"],core=status["core_pid"],runtime=status["runtime"],
                admissions=0)
    else:
        keys=[uuid4().hex,uuid4().hex]
        after=codesign(opts.update)
        assert before!=after
        with cold(opts.app,opts.control,home,core) as window:
            seed_review(home,core)
            window.manage()
            window.wait("缺少凭据")
            window.act("input",value=keys[0].encode())
            window.act("close")
            subprocess.run(["open",opts.app],check=True)
            window.wait("尚未连接")
            window.press("保存或替换凭据")
            window.wait("请输入有效的项目凭据")
            window.act("input",value=keys[1].encode())
            window.press("保存或替换凭据")
            window.wait("已保存，尚未连接")
        with cold(opts.app,opts.control,home,core) as window:
            window.wait("当前 Host 已加载")
            assert ipc(core,"status")["credential_loaded"]
        moved=opts.output/"Relocated.app"
        opts.app.rename(moved)
        rollback = opts.output/"original-schema.sqlite"
        try:
            assert codesign(moved)==before
            with cold(moved,opts.control,home,core) as window:
                window.wait("当前 Host 已加载")
                assert ipc(core,"status")["credential_loaded"]
            # Both packages use the same isolated Host identity and Keychain item.
            # Preserve the pre-upgrade schema for cleanup by the original executable.
            with closing(sqlite3.connect(core/"core.sqlite")) as db, closing(sqlite3.connect(rollback)) as backup:
                db.backup(backup)
            with cold(opts.update,opts.control,home,core) as window:
                accessible=ipc(core,"status")["credential_loaded"]
                observed=window.wait("当前 Host 已加载" if accessible else "未授权")
            result=dict(original_cdhash=before,updated_cdhash=after,same_bundle=True,relocated=True,
                        update_loaded=accessible,update_ui=observed,secure_field_cleared_on_close=True)
        finally:
            moved.rename(opts.app)
            if rollback.exists():
                with closing(sqlite3.connect(rollback)) as backup, closing(sqlite3.connect(core/"core.sqlite")) as db:
                    if backup.execute("PRAGMA user_version").fetchone() != db.execute("PRAGMA user_version").fetchone():
                        backup.backup(db)
            with cold(opts.app,opts.control,home,core) as window:
                recovered = ipc(core,"status")["credential_loaded"]
                seed_review(home,core)
                window.manage()
                window.press("移除凭据")
                window.wait("凭据已移除")
        with cold(opts.app,opts.control,home,core) as window:
            window.wait("缺少凭据")
            assert ipc(core,"status")["credential_loaded"] is False
            assert not (core/"live-route.json").exists() and usage(core)==0
        assert recovered
        result.update(removed=True,original_recovered=True,management_admissions=0,provider_requests=0,
                      files_scanned=scan([opts.output,opts.app,opts.update],keys))
    (opts.output/"summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("app","control","output"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--update",type=Path)
    parser.add_argument("--smoke",action="store_true")
    opts=parser.parse_args()
    if not opts.smoke and not opts.update:
        parser.error("--update is required for the signing test")
    run(opts)
