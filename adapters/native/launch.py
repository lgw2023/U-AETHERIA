"""R29 local acceptance runner. The app gets one origin and no product state."""

import argparse
import gc
import shutil
from collections import deque
import json
import os
import platform
import socket
from http.client import HTTPConnection
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil

from .service import load, server_for


def stamp():
    return dict(wall=datetime.now().astimezone().isoformat(), mono=time.monotonic())


def process_row(p):
    with p.oneshot():
        cpu = p.cpu_times()
        row = dict(
            pid=p.pid,
            name=p.name(),
            born=p.create_time(),
            cpu=cpu.user + cpu.system,
            rss=p.memory_info().rss,
        )
        try:
            row.update(fd=p.num_fds())
        except psutil.AccessDenied:
            pass
        return row


def monitor(out, stop, child, born):
    # WebKit uses launchd, not the app's PPID. Keep separate lifecycle
    # candidates and report ambiguity rather than claiming ownership.
    found = {}
    with (out / "os.jsonl").open("x") as f:
        while True:
            for p in psutil.process_iter(["name", "create_time"]):
                if (p.info["name"] or "").startswith("com.apple.WebKit.") and (
                    p.info["create_time"] or 0
                ) >= born - 0.1:
                    found[p.pid] = p
            rows = []
            for p in [psutil.Process(), child, *found.values()]:
                try:
                    if p.is_running():
                        rows.append(process_row(p))
                except psutil.Error:
                    pass
            print(
                json.dumps(
                    dict(
                        **stamp(),
                        vm=psutil.virtual_memory()._asdict(),
                        swap=psutil.swap_memory()._asdict(),
                        procs=rows,
                    )
                ),
                file=f,
                flush=True,
            )
            if stop.is_set():
                break
            stop.wait(5 if time.time() - born > 10 else 0.5)
    # Exits are observations only. Never signal an XPC process by name.
    with (out / "lifetime.jsonl").open("x") as f:
        for _ in range(30):
            live = [p.pid for p in found.values() if p.is_running()]
            print(
                json.dumps(dict(**stamp(), observed=list(found), live=live)),
                file=f,
                flush=True,
            )
            if not live:
                break
            time.sleep(0.5)


def app(binary, config, out, channel, product=None):
    with (
        (out / "events.jsonl").open("xb") as stdout,
        (out / "app.log").open("xb") as stderr,
    ):
        env = {
            k: os.environ[k]
            for k in ("HOME", "USER", "TMPDIR", "LANG", "PATH")
            if k in os.environ
        }
        parent, child = socket.socketpair()
        if config["options"]["responseBuffer"]:
            parent.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 131072)
            child.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 131072)
        actual = {
            name: {
                key: sock.getsockopt(socket.SOL_SOCKET, opt)
                for key, opt in (
                    ("send", socket.SO_SNDBUF),
                    ("receive", socket.SO_RCVBUF),
                )
            }
            for name, sock in (("server", parent), ("client", child))
        }
        (out / "buffers.json").write_text(json.dumps(actual))
        config["channel"] = child.fileno()
        worker = threading.Thread(target=channel, args=(parent,))
        worker.start()
        fds = [child.fileno()]
        if product:
            host, ui = socket.socketpair()
            config["chatFD"] = ui.fileno()
            fds.append(ui.fileno())
            chat = threading.Thread(target=product.serve, args=(host,))
            chat.start()
        born = time.time()
        with subprocess.Popen(
            [binary],
            pass_fds=fds,
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=stderr,
            env=env,
        ) as proc:
            child.close()
            if product:
                ui.close()
            stop = threading.Event()
            thread = threading.Thread(
                target=monitor, args=(out, stop, psutil.Process(proc.pid), born)
            )
            thread.start()
            try:
                proc.communicate(
                    json.dumps(config).encode(),
                    timeout=None
                    if config["mode"] == "live"
                    else 90 + config["options"]["duration"] / 1000,
                )
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait()
                stop.set()
                thread.join()
                worker.join()
                if product:
                    chat.join()
            return proc.returncode


def guard_checks(server, access):
    """Local negative probes without querying a product store or lease."""

    def request(path, method="GET", headers=None):
        client = HTTPConnection(*server.server_address, timeout=4)
        try:
            client.request(
                method,
                path,
                body=b"{}" if method == "POST" else None,
                headers=headers or {},
            )
            r = client.getresponse()
            r.read()
            return r.status, r.getheader("Set-Cookie", "").split(";")[0]
        finally:
            client.close()

    assert request("/")[0] == 403
    assert request("/surface")[0] == 403
    assert (
        request("/", headers={"Host": "localhost", "X-Candidate": access["token"]})[0]
        == 403
    )
    status, cookie = request("/", headers={"X-Candidate": access["token"]})
    assert status == 200 and cookie
    same = {"Cookie": cookie, "Origin": access["url"].rstrip("/")}
    assert request("/catalog", headers=same)[0] == 404
    assert (
        request("/lease", "POST", dict(same, Origin="http://foreign.invalid"))[0] == 403
    )
    assert request("/pose", "POST", same)[0] == 410
    assert request("/slot", "POST", same)[0] == 400
    assert request("/import", "POST", same)[0] == 410
    assert request("/pairs", headers=same)[0] in (200, 404)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs=9)
    parser.add_argument("binary", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("mode", choices=["control", "mixed"])
    parser.add_argument("--window-stream", action="store_true")
    args = parser.parse_args()
    if args.window_stream and args.mode != "mixed":
        parser.error("window stream requires mixed mode")
    out = args.out.resolve()
    if shutil.disk_usage(out.parent).free < 4 * 1024**3:
        parser.error("insufficient capture headroom")
    out.mkdir(mode=0o700)
    options = dict(
        mode=args.mode,
        pixels="async",
        pose="direct",
        budget=22,
        responseBuffer=False,
        windowStream=args.window_stream,
        width=564,
        warm=False,
        duration=55000,
    )
    start = dict(
        **stamp(),
        options=options,
        platform=platform.platform(),
        head=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        dirty=bool(subprocess.check_output(["git", "status", "--porcelain"])),
    )
    (out / "start.json").write_text(json.dumps(start))
    model, catalog, views = load(args.inputs)
    server, access = server_for(model, catalog, views, out)
    config = dict(**access, options=options, mode=args.mode, width=564, out=str(out))
    periods = deque(maxlen=4096)
    starts = {}

    def observe_gc(phase, info):
        at = time.monotonic_ns() / 1e6
        gen = info["generation"]
        if phase == "start":
            starts[gen] = at
        elif gen in starts and at - starts[gen] >= 0.5:
            periods.append((starts[gen], at, gen, info["collected"]))

    gc.callbacks.append(observe_gc)
    gc.collect()
    with server, model.fixture:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            checked = guard_checks(server, access)
            result = app(args.binary, config, out, server.channel)
        finally:
            server.shutdown()
            thread.join()
    gc.callbacks.remove(observe_gc)
    (out / "gc.json").write_text(json.dumps(list(periods)))
    with socket.socket() as s:
        closed = s.connect_ex(server.server_address) != 0
    (out / "exit.json").write_text(
        json.dumps(
            dict(
                **stamp(),
                code=result,
                closed=closed,
                guardChecks=checked,
                **server.report(),
            )
        )
    )
    return result or int(not closed or not checked)


if __name__ == "__main__":
    raise SystemExit(main())
