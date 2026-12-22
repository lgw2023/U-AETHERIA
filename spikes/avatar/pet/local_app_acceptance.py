"""Drive the fixed application via its instrumentation-only native controls."""
import argparse
import asyncio
from collections import deque
from contextlib import ExitStack, contextmanager, suppress
from hashlib import sha256
import errno
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import time
from types import SimpleNamespace
from uuid import uuid4

from evidence import FULL_RESIDENCY_SECONDS
from character_lifecycle_acceptance import create_source
from context_preview_acceptance import save
from context_preview_residency import visible
from conversation_manager_acceptance import manage
from m0.tests.integration import gone
from m0.tests.provider import provider
from persona_review_acceptance import chat_turn
from quick_chat_acceptance import control, inspect, ipc
from service_recovery_acceptance import host
from service_settings_acceptance import REF, apply, settings
from workshop_acceptance import Probe
from workshop_residency import Recording


def until(read, predicate, timeout=30):
    end = time.monotonic() + timeout
    while True:
        try:
            row = read()
        except OSError as exc:
            if exc.errno not in (errno.ENXIO, errno.ENOENT) or time.monotonic() >= end:
                raise
            time.sleep(.08)
            continue
        if predicate(row):
            return row
        if time.monotonic() >= end:
            raise AssertionError(row)
        time.sleep(.08)


class Controls:
    def __init__(self, root):
        self.root = root

    def send(self, op, **fields):
        msg = json.dumps(dict(action=op, **fields)).encode() + b"\n"
        assert len(msg) <= 4096
        fd = os.open(self.root/"fixture.fifo", os.O_WRONLY | os.O_NONBLOCK)
        try:
            assert os.write(fd, msg) == len(msg)
        finally:
            os.close(fd)

    def state(self):
        nonce = uuid4().hex
        self.send("inspect", nonce=nonce)
        path = self.root / "fixture-state.json"
        return until(lambda: json.loads(path.read_bytes()) if path.exists() else {},
                     lambda row: row.get("nonce") == nonce, 4)

    def append(self, value):
        self.send("probe", value=value)


class Trace:
    def __init__(self, controls):
        self.actions = controls
        self.path = controls.root / "trace.jsonl"
        self.offset = 0
        self.rows = deque(maxlen=1024)

    def recent(self, after=0):
        if self.path.exists():
            with self.path.open("rb") as stream:
                stream.seek(self.offset)
                while line := stream.readline():
                    if not line.endswith(b"\n"):
                        break
                    self.rows.append(json.loads(line))
                    self.offset = stream.tell()
        return [r for r in self.rows if r["seq"] > after]

    @property
    def sequence(self):
        rows = self.recent()
        return rows[-1]["seq"] if rows else 0


class Observed:
    def __init__(self, pid):
        self.pid = pid

    def poll(self):
        try:
            os.kill(self.pid, 0)
        except ProcessLookupError:
            return 0


@contextmanager
def opened(app, root, env_key=None):
    args = ["-fixtureRoot", str(root)]
    env = dict(HOME=str(Path.home()), PATH="/usr/bin:/bin", LANG="en_US.UTF-8")
    if env_key:
        proc = subprocess.Popen([app/"Contents/MacOS/U-AETHERIA", *args], env={**env, REF:env_key}, cwd="/")
    else:
        proc = subprocess.Popen(["/usr/bin/open", "-n", "-W", app, "--args", *args], env=env, cwd="/")
    c = Controls(root)
    try:
        until(lambda: (root/"fixture.fifo").exists() and proc.poll() is None, bool, timeout=120)
        until(c.state, lambda row: row["ready"] or "请" in row["status"])
        yield c
    finally:
        if proc.poll() is None:
            with suppress(BrokenPipeError, FileNotFoundError):
                try:
                    c.send("quit")
                except OSError as exc:
                    if exc.errno != errno.ENXIO:
                        raise
        assert proc.wait(timeout=45) == 0


def run_pet(c, core, mode):
    trace = Trace(c)
    if trace.path.exists():
        trace.offset = trace.path.stat().st_size
    c.send("launch", mode=mode, core=str(core))
    until(c.state, lambda r: r["chat"])
    row = until(trace.recent, lambda rows: any(r["kind"] == "pet_ready" for r in rows))
    return Probe(trace, Observed(row[-1]["pid"]))


def usage(core):
    with sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro", uri=True) as db:
        return db.execute("select count(*) from live_admissions").fetchone()[0]


def place(opts, c, pet):
    w = pet.window("restore", "restored")
    for index in range(w["screens"]):
        if index:
            w = pet.window("move","move")
        c.send("measure", screen=index)
        page = until(c.state,lambda r:r["visible"] and r["space"])
        w = pet.window()
        geometry = [opts.output/"visible-windows",str(w["window_number"]),str(page["window"])]
        if visible(w) and subprocess.run(geometry).returncode == 0:
            return page, w, geometry
    raise AssertionError("no unobscured display for both measured windows")


def resident(opts, c, pet, endpoint, placement):
    initial, w, geometry = placement
    control(pet, "hide")
    subprocess.run(geometry,check=True)
    pid = pet.process.pid
    last = -1
    links = []
    started = time.monotonic()
    with (opts.output/"resources.jsonl").open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = started
        rec.log("start", renderer_pid=pid, window_number=w["window_number"], connection_window=initial["window"])
        while True:
            subprocess.run(geometry,check=True)
            rec.sample(pet, opts.core)
            window = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
            trace = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "workshop_trace")
            page = c.state()
            assert page["visible"] and page["space"] and page["chat"] and page["window"] == initial["window"]
            assert visible(window) and window["window_number"] == w["window_number"] and window["pid"] == pid
            reads = trace["snapshot"]["poll"]["reads"]
            assert reads > last and len(endpoint.requests) == 2
            last = reads
            status = ipc(opts.core, "status")
            roles = {k:status[k+"_pid"] for k in ("host","core","dsh")}
            services = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "webkit_processes")["services"]
            roles.update(bootstrap=page["pid"], launcher=page["launcher"], renderer=pid,
                         **{"webkit_"+k:v for k,v in services.items()})
            raw = subprocess.check_output(["ps", "-p", ",".join(map(str,roles.values())), "-o", "pid=,pcpu=,rss="], text=True)
            table = {int(p):dict(cpu=float(cpu),rss_mib=int(rss)/1024) for p,cpu,rss in (s.split() for s in raw.splitlines())}
            metrics = {role:dict(pid=p, **table[p]) for role,p in roles.items()}
            total = sum(m["rss_mib"] for m in metrics.values())
            assert total < 1536 and metrics["renderer"]["rss_mib"] < 768
            assert shutil.disk_usage("/System/Volumes/Data").free > 768*1024**2
            links.append(dict(wall_ms=time.time_ns()//10**6, window_seq=window["seq"], window_ms=window["wall_ms"],
                              trace_seq=trace["seq"], reads=reads, page=page, resources=metrics, total_rss_mib=total))
            save(opts.output/"samples.json", links)
            remain = started + opts.seconds - time.monotonic()
            if remain <= 0:
                break
            time.sleep(min(28, remain))
        rec.log("measurement_end", elapsed_s=time.monotonic()-started)
    return dict(seconds=time.monotonic()-started, samples=len(links), reads=[links[0]["reads"],last])


def run(opts):
    os.umask(0o077)
    opts.output.mkdir()
    if opts.mode == "resident":
        src = Path(__file__).resolve().parents[1]/"tests/VisibleWindows.m"
        subprocess.run(["xcrun","clang","-fobjc-arc",src,"-framework","Foundation","-framework","CoreGraphics",
                        "-o",opts.output/"visible-windows"],check=True)
    root, core = opts.output/"app", opts.core
    root.mkdir()
    manifest = json.loads((opts.app/"Contents/Resources/build.json").read_bytes())
    result = dict(source=manifest["source"], renderer=manifest["renderer"], mode=opts.mode)
    # Match the existing A15 probe geometry without altering a developer's preferences.
    ui = root/"ui"/sha256(os.fsencode(core.resolve())).hexdigest()
    ui.mkdir(parents=True)
    (ui/"window.plist").write_bytes(plistlib.dumps(dict(top=True, placement=dict(width=186,x=.04,y=.02))))
    with provider() as endpoint, ExitStack() as stack:
        endpoint.key = "fixture-" + uuid4().hex
        endpoint.responder = lambda text, archive: "本机合成回复"
        external = opts.mode == "B"
        owned = not external
        if external:
            deps = manifest["dependencies"]
            args = SimpleNamespace(core_state=core, node=deps["node"]["path"], dsh=deps["dsh"]["path"])
            stack.enter_context(host(args, Path(__file__).resolve().parents[3], "live", endpoint))
        with opened(opts.app, root, endpoint.key if opts.mode in ("C", "resident") else None) as c:
            pet = run_pet(c, core, "owned" if owned else "attach")
            health = ipc(core, "status")
            assert health["runtime"] == "unconfigured" and not health["dsh_pid"]
            assert not ipc(core,"character_list")["items"] and not usage(core)
            c.send("chat")
            inspect(pet, lambda r:r["visible"] and not r["busy"])
            card = create_source(pet, core)
            if opts.mode == "A":
                unbound = inspect(pet, lambda r: r["guide_action"] == "新建会话" and not r["busy"])
                assert not unbound["scope"] and not unbound["send_enabled"]
            opened_service = settings(pet, "open")
            assert opened_service["status"]["state"] == "unconfigured"
            if opts.mode == "A":
                settings(pet,"fill",fields=dict(service="本机文字服务", endpoint=f"http://127.0.0.1:{endpoint.server_port}",
                         model="deepseek-flash",credential_ref=REF,max_calls=2,max_output_tokens=128))
                checked = settings(pet,"review")["checked"]["review"]
                assert not checked["credential_available"]
                save(opts.output/"offline-review.json",dict(credential_available=False,
                    state=opened_service["status"]["state"], can_send=opened_service["status"]["can_send"]))
            else:
                apply(pet, endpoint, calls=2)
            settings(pet,"close")
            manage(pet,"open")
            conversation = manage(pet,"create")["selected"]
            scope = dict(character_id=card["character_id"], conversation_id=conversation["conversation_id"])
            manage(pet,"bind")
            inspect(pet,lambda r:r["scope"] == scope)
            assert not endpoint.requests and not endpoint.discovery_requests and not usage(core)
            original_grant = ipc(core, "status")["route"]["grant"]
            placement = place(opts,c,pet) if opts.mode=="resident" else None
            if opts.mode != "A":
                pet.window("restore","restored")
                for i in range(2):
                    turn = opts.output/f"turn{i+1}"
                    turn.mkdir()
                    chat_turn(pet, endpoint, scope, "本机入口第"+str(i+1)+"轮", turn,
                              verify_paint=(lambda:subprocess.run(placement[2],check=True)) if placement else None)
                history = ipc(core,"conversation_history",**scope)["items"]
                assert len([r for r in history if r["kind"]=="assistant"]) == 2 and usage(core) == 2
                quota = until(c.state, lambda r: "额度已耗尽" in r["status"])
                result["exhausted"] = quota["status"]
            if opts.mode == "resident":
                result.update(resident(opts,c,pet,endpoint,placement))
            else:
                control(pet,"input",text="留到下次打开的中文草稿")
                if opts.mode == "A":
                    control(pet,"send")
                    failed = inspect(pet,lambda r:not r["busy"] and "草稿已保留" in r["notice"])
                    assert "文字服务未配置" in failed["notice"] and failed["guide_action"] == "文字服务…"
                    assert "未配置" in failed["mode"] and failed["draft"] == "留到下次打开的中文草稿"
                    assert not usage(core) and not endpoint.requests
            save(opts.output/"receiver-bodies.json",endpoint.requests)
            assert not endpoint.discovery_requests
            result.update(profile=json.loads((root/"profile.json").read_bytes()), scope=scope,
                          host=ipc(core,"status")["host_pid"], renderer_pid=pet.process.pid,
                          requests=len(endpoint.requests), admissions=usage(core), external_requests=0)
            owned_pids = [c.state()["pid"], c.state()["launcher"], pet.process.pid]
            if owned:
                status = ipc(core,"status")
                owned_pids.extend(status[k] for k in ("host_pid","core_pid","dsh_pid") if status[k])
        for pid in owned_pids:
            asyncio.run(gone(pid))
        stopped = json.loads((root/"connection-exit.json").read_bytes())
        worker = json.loads((root/"launcher-exit.json").read_bytes())
        assert worker["status"]==0 and stopped["renderer_exit"]==0
        assert stopped["owned_host_exit"]==(0 if owned else None)
        result.update(launcher_exit=worker, connection_exit=stopped)
        if external:
            assert ipc(core,"status")["host_pid"] == result["host"]
        if opts.mode != "resident":
            with opened(opts.app, root, endpoint.key if opts.mode == "C" else None) as reopened:
                # Trace sequences belong to a launch. Read only new records for this reopen.
                offset = (root/"trace.jsonl").stat().st_size
                launch_mode = "attach" if external else "owned"
                reopened.send("launch",mode=launch_mode,core=str(core))
                until(reopened.state, lambda r:r["chat"])
                new_trace = Trace(reopened)
                new_trace.offset = offset
                events = until(new_trace.recent,lambda rows:any(r["kind"]=="pet_ready" for r in rows))
                recovered = Probe(new_trace,Observed(events[-1]["pid"]))
                reopened.send("chat")
                ui = inspect(recovered,lambda r:r["scope"] == scope and not r["busy"] and r["draft"] == "留到下次打开的中文草稿")
                assert ui["draft"] and json.loads((root/"profile.json").read_bytes()) == result["profile"]
                assert usage(core) == result["admissions"] and len(endpoint.requests) == result["requests"]
                if result["requests"]:
                    assert "本机入口第2轮" in inspect(recovered,lambda r:"本机入口第2轮" in r["history"])["history"]
                current = ipc(core, "status")["route"]
                assert current["grant"] == original_grant and current["remaining_calls"] == 0
                result["cold_recovery"] = True
        if opts.mode == "C":
            # Reopen the same granted profile from LaunchServices without the fixture credential.
            with opened(opts.app, root) as finder:
                run_pet(finder, core, "owned")
                missing = until(finder.state, lambda r: "缺少凭据" in r["status"])
                status = ipc(core, "status")
                assert status["runtime"] == "credential_missing" and not status["dsh_pid"]
                assert status["route"]["grant"] == original_grant and usage(core) == len(endpoint.requests) == 2
                result["finder_after_injected_launch"] = missing["status"]
        rows = pet.runtime.recent()
        assert rows[-1]["kind"] == "process_ended" and rows[-1]["returncode"] == 0, rows[-1]
        result.update(timer_count=next(r["timer_count"] for r in reversed(rows) if r["kind"] == "workshop_shutdown"),
                      renderer_exit=rows[-1]["returncode"], external_host_survived=external)
        assert result["timer_count"] == 0
    save(opts.output/"summary.json", result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("app","output","core"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--mode",choices=("A","B","C","resident"),required=True)
    p.add_argument("--seconds",default=FULL_RESIDENCY_SECONDS,type=int)
    run(p.parse_args())
