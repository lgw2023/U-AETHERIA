"""R24 local acceptance runner. The app gets one origin and no product state."""

import argparse
import gc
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

from .service import load, server_for, witnesses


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


def chrome(config, out):
    from playwright.sync_api import sync_playwright

    done = threading.Event()
    with sync_playwright() as pw, (out / "events.jsonl").open("x") as f:
        b = pw.chromium.launch(
            executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            args=["--use-angle=metal", "--disable-background-networking"],
        )
        page = b.new_page()

        def receive(event):
            print(json.dumps(dict(native="web", data=event)), file=f)
            if event["kind"] == "options":
                return config["options"]
            if event["kind"] == "failure":
                raise RuntimeError(event)
            if event["kind"] == "done":
                done.set()

        page.expose_function("receive", receive)
        page.on("pageerror", lambda e: print("page error", e, flush=True))
        page.route(
            config["url"],
            lambda route: route.continue_(
                headers={**route.request.headers, "X-Candidate": config["token"]}
            ),
        )
        page.goto(config["url"])
        end = time.monotonic() + config["options"]["duration"] / 1000 + 45
        while not done.is_set() and time.monotonic() < end:
            page.wait_for_timeout(150)
        b.close()
        return 0 if done.is_set() else 2


def app(binary, config, out, channel):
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
        born = time.time()
        with subprocess.Popen(
            [binary],
            pass_fds=(child.fileno(),),
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=stderr,
            env=env,
        ) as proc:
            child.close()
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
    parser.add_argument(
        "mode",
        choices=[
            "probe",
            "pressure",
            "exitTest",
            "disconnect",
            "history",
            "observe",
            "control",
            "pairs",
            "fault",
            "mixed",
            "sweep",
            "live",
        ],
    )
    parser.add_argument("--width", type=int, choices=[186, 372, 564], default=564)
    parser.add_argument("--seconds", type=float, default=60.5)
    parser.add_argument("--hz", type=int, choices=[30, 60], default=30)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument(
        "--collect",
        action="store_true",
        help="Collect Python cycles once before serving",
    )
    parser.add_argument(
        "--fast", action="store_true", help="Opt in to orjson for pose replies"
    )
    parser.add_argument(
        "--pixels", choices=["serial", "async", "binary"], default="async"
    )
    parser.add_argument("--pose", choices=["http", "direct"], default="http")
    parser.add_argument("--frozen", type=Path)
    parser.add_argument("--budget", type=int, choices=range(26), default=0)
    parser.add_argument("--window-stream", action="store_true")
    parser.add_argument("--response-buffer", action="store_true")
    parser.add_argument("--warm", action="store_true")
    parser.add_argument("--chrome", action="store_true")
    parser.add_argument(
        "--close", action="store_true", help="Use one HTTP/1.0 connection per request"
    )
    args = parser.parse_args()
    if args.window_stream and (
        args.chrome
        or args.mode != "mixed"
        or args.width != 564
        or not 0 < args.seconds <= 60
    ):
        parser.error(
            "marked window sampling is limited to short 564-point native mixed runs"
        )
    out = args.out.resolve()
    out.mkdir(parents=True, mode=0o700)
    options = dict(
        mode=args.mode,
        pixels=args.pixels,
        pose=args.pose,
        budget=args.budget,
        responseBuffer=args.response_buffer,
        windowStream=args.window_stream,
        width=args.width,
        warm=args.warm,
        fast=args.fast,
        collect=args.collect,
        hz=args.hz,
        duration=args.seconds * 1000 if args.mode != "live" else 2**52,
        actions=json.loads(args.plan.read_text())["actions"] if args.plan else [],
    )
    start = dict(
        **stamp(),
        options=options,
        platform=platform.platform(),
        chrome=args.chrome,
        persistent=not args.close,
        head=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        dirty=bool(subprocess.check_output(["git", "status", "--porcelain"])),
    )
    (out / "start.json").write_text(json.dumps(start))
    model, catalog, views = load(args.inputs)
    full = args.mode == "history"
    if full and not args.frozen:
        parser.error("history needs --frozen")
    cases = (
        witnesses(model, args.reference, full)
        if args.mode in ("pairs", "history")
        else None
    )
    server, access = server_for(
        model,
        catalog,
        views,
        out,
        cases,
        not args.close,
        args.fast,
        args.frozen if full else None,
    )
    config = dict(
        **access, options=options, mode=args.mode, width=args.width, out=str(out)
    )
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
    if args.collect:
        gc.collect()
    with server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            checked = guard_checks(server, access)
            result = (
                chrome(config, out)
                if args.chrome
                else app(args.binary, config, out, server.channel)
            )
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
    return result or int(not closed)


if __name__ == "__main__":
    raise SystemExit(main())
