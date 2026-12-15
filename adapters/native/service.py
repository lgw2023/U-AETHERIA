"""One ephemeral loopback origin per AppKit candidate. Optional interactive surface uses an independent Host."""

import json
import secrets
import struct
import socket
import threading
import time
from collections import deque
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from adapters.webgl2.r20_live import (
    FullBodyWorkshop,
    SIZE,
    builder,
    cv2,
    encode,
    registered_catalog,
)
from adapters.webgl2.r28 import Front
from .companion import Companion
from .archive import Archive

HERE = Path(__file__).resolve().parent
WEBGL = HERE.parent / "webgl2"
MODULES = {
    "/r21.frag": WEBGL / "r21.frag",
    "/r21.mjs": WEBGL / "r21.mjs",
    "/candidate.mjs": HERE / "candidate.mjs",
    "/bridge.mjs": HERE / "bridge.mjs",
    "/speech.mjs": WEBGL / "speech.mjs",
    "/driver.mjs": HERE / "driver.mjs",
}
SHARED = frozenset(
    "/" + name + ".mjs"
    for name in (
        "mesh",
        "webgl-adapter",
        "live-mask",
        "pose-runtime",
        "upper-motion",
        "mask-recipe",
    )
)
HTML = b"<!doctype html><meta charset=utf-8><link rel=stylesheet href=/pet.css><canvas width=564 height=728></canvas><script type=module src=/driver.mjs></script>"
CSS = b"html,body,canvas{margin:0;width:100%;height:100%;overflow:hidden;background:transparent;display:block}"


def ms():
    return time.monotonic_ns() / 1e6


def load(args):
    cv2.setNumThreads(1)
    front, side, middle, package, head, art, materials, left, right = map(Path, args)
    rig, ch, _, __, reg = builder(
        front, side, middle, package, SIZE, head_reference=head, art=art
    )
    model = Front(rig, ch, reg, front=front)
    catalog, views, _ = registered_catalog(materials, {"left": left, "right": right})
    return model, {"right": catalog["right"]}, views


def server_for(model, catalog, views, out, product=None, surface=Companion):
    import orjson

    def array(value):
        raw = orjson.dumps(value.tolist())
        if b"null" in raw:
            raise ValueError("non-finite numeric array")
        return orjson.Fragment(raw)

    def pack(data):
        return orjson.dumps(data, default=array)

    spec = encode(model.spec)
    if product is None:
        from .fixture import Fixture

        product = Fixture()
    model.fixture = product
    lock = threading.Lock()
    token = secrets.token_urlsafe(32)
    cookie = "r22=" + secrets.token_urlsafe(32)
    lease = key = None
    # Only retain a bounded suffix. Archive accepted transfers incrementally.
    writes = deque(maxlen=128)
    stats = dict(leases=0, retired=0, replaced=0, requests=0)
    transfers = (out / "transport.jsonl").open("x")

    archive = Archive(transfers)
    slot = None

    def sample(msg):
        nonlocal lease, key, slot
        if not lease or key != msg.get("key"):
            raise LookupError
        data = lease.sample(msg)
        packet = lease.clock.in_flight
        if packet and packet.turn and packet.turn.ended:
            data["boundary"] = True
        stats["requests"] += 1
        if data.get("retired"):
            lease = key = slot = None
            stats["retired"] += 1
        return data

    def written(msg, size, accepted, detail=None):
        done = ms() if detail is None else detail[6]
        with lock:
            writes.append(
                [msg.get("session"), msg.get("id"), size, accepted, done, detail]
            )
            if len(writes) >= 100:
                archive.offer(list(writes))
                writes.clear()

    # One inherited stream, no listening address. One response per request.
    def pipe(conn):
        nonlocal slot
        with conn, conn.makefile("rb") as stream:
            while True:
                # The request has no length prefix. Observe first buffered data
                # and the newline separately; peek can already contain the body.
                waiting = ms()
                if not stream.peek(1):
                    return
                first = ms()
                line = stream.readline(4097)
                accepted = ms()
                if len(line) > 4096 or not line.endswith(b"\n"):
                    return
                msg = json.loads(line)
                pose = "ticket" not in msg
                with lock:
                    cpu0 = time.thread_time_ns()
                    begin = ms()
                    if pose:
                        try:
                            data = sample(msg)
                        except LookupError:
                            data = None
                    else:
                        data = None
                        if slot and slot[:2] == (msg["ticket"], msg["frame"]):
                            data = slot[2]
                            slot = None
                    end = ms()
                    cpu1 = time.thread_time_ns()
                raw = data or b""
                if pose and data:
                    encoding = ms()
                    body = pack(data)
                    encoded = ms()
                    raw = encode([accepted, begin, end, encoded, ms()]) + b"\n" + body
                cpu2 = time.thread_time_ns()
                header = ms()
                conn.sendall(struct.pack("!I", len(raw)))
                sent = ms()
                cpu3 = time.thread_time_ns()
                sending = ms()
                conn.sendall(raw)
                done = ms()
                if pose and data:
                    cpu4 = time.thread_time_ns()
                    written(
                        msg,
                        len(body),
                        accepted,
                        [
                            waiting,
                            first,
                            encoding,
                            header,
                            sent,
                            sending,
                            done,
                            (cpu1 - cpu0) / 1e6,
                            (cpu2 - cpu1) / 1e6,
                            (cpu3 - cpu2) / 1e6,
                            (cpu4 - cpu3) / 1e6,
                            len(raw),
                        ],
                    )

    class Local(FullBodyWorkshop):
        protocol_version = "HTTP/1.1"

        def setup(self):
            self.request.settimeout(60)
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            super().setup()

        def log_request(self, *args):
            pass

        def allowed(self):
            return self.local() and secrets.compare_digest(
                self.headers.get("Cookie", ""), cookie
            )

        def do_GET(self):
            if (
                self.path == "/"
                and self.local()
                and secrets.compare_digest(self.headers.get("X-Candidate", ""), token)
            ):
                self.send_response(200)
                self.send_header(
                    "Set-Cookie", cookie + "; SameSite=Strict; HttpOnly; Path=/"
                )
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'",
                )
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(HTML)))
                self.end_headers()
                self.wfile.write(HTML)
                return
            if not self.allowed():
                return self.send_error(403)
            if self.path.startswith("/speech/"):
                grant = getattr(product, "media", None)
                source = getattr(product, "source", None)
                if (not source or not grant or product.invalid.is_set()
                        or self.path != "/speech/" + grant["id"]["playback"]
                        or time.monotonic_ns() >= grant["until_ns"]):
                    return self.send_error(404)
                return self.send_data(bytes(source), "audio/wav")
            if self.path == "/pet.css":
                return self.send_data(CSS, "text/css")
            if self.path in ("/0.wav", "/1.wav", "/2.wav", "/3.wav"):
                return self.send_data(*model.local_assets[self.path[1:]])
            if self.path == "/exercise.mjs" and getattr(product, "qa", False):
                return self.send_data(
                    (HERE / "exercise.mjs").read_bytes(), "text/javascript"
                )
            if self.path in MODULES:
                return self.send_data(
                    MODULES[self.path].read_bytes(), "text/javascript"
                )
            if self.path == "/surface":
                return self.send_data(spec)
            if self.path.startswith("/texture/") and self.path[9:] in model.blobs:
                return self.send_data(
                    model.blobs[self.path[9:]], "application/octet-stream"
                )
            if self.path in SHARED or (
                self.path.startswith("/package/right/") and self.path.count("/") == 3
            ):
                return super().do_GET()
            return self.send_error(404)

        def do_POST(self):
            nonlocal lease, key, slot
            accepted = ms()
            if (
                not self.allowed()
                or self.headers.get("Origin") != "http://" + self.headers["Host"]
            ):
                return self.send_error(403)
            size = self.headers.get("Content-Length", "")
            if not size.isdecimal() or self.headers.get("Transfer-Encoding"):
                return self.send_error(400)
            size = int(size)
            if self.path == "/slot":
                if size not in (186 * 248 * 4, 372 * 496 * 4, 564 * 728 * 4):
                    return self.send_error(400)
                try:
                    frame = json.loads(self.headers.get("X-Frame", ""))
                    if (
                        not isinstance(frame, dict)
                        or not isinstance(frame.get("session"), str)
                        or not all(
                            type(frame.get(k)) is int and frame[k] >= 0
                            for k in ("epoch", "generation", "sequence", "windowId")
                        )
                        or set(frame)
                        != {"windowId", "session", "epoch", "generation", "sequence"}
                        or len(self.headers["X-Frame"]) > 512
                    ):
                        raise ValueError
                except (ValueError, TypeError):
                    return self.send_error(400)
                old = self.headers.get("X-Lease")
                if not key or old != key:
                    return self.send_error(410)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    return self.send_error(400)
                ticket = secrets.token_hex(16)
                with lock:
                    # One writer. A rejected ticket may never have been fetched.
                    # Only a newer sequence or an explicit retry can replace it.
                    if old != key or (
                        slot is not None
                        and (
                            slot[1]["session"] != frame["session"]
                            or slot[1]["sequence"] > frame["sequence"]
                            or slot[1]["epoch"] > frame["epoch"]
                            or slot[1]["generation"] > frame["generation"]
                        )
                    ):
                        return self.send_error(409)
                    slot = (ticket, frame, raw)
                return self.send_data(ticket.encode(), "text/plain")
            if not 0 < size < 4096:
                return self.send_error(400)
            try:
                msg = json.loads(self.rfile.read(size))
                if not isinstance(msg, dict):
                    raise ValueError()
                with lock:
                    begin = ms()
                    if self.path == "/sync":
                        data = {}
                    elif self.path == "/lease":
                        if lease is not None or stats["leases"]:
                            return self.send_error(409)
                        slot = None
                        key = secrets.token_urlsafe()
                        lease = surface(views, model)
                        stats["leases"] += 1
                        data = dict(key=key)
                    elif self.path == "/pose" and lease and key == msg.get("key"):
                        data = sample(msg)
                    else:
                        return self.send_error(410)
                    end = ms()
                body = pack(data)
                encoded = ms()
            except (TypeError, KeyError, ValueError, OverflowError):
                return self.send_error(400)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header(
                "X-Trace", json.dumps([accepted, begin, end, encoded, ms()])
            )
            self.end_headers()
            self.wfile.write(body)
            written(msg, len(body), accepted)

    class Service(ThreadingHTTPServer):
        channel = staticmethod(pipe)

        def finish_lease(self):
            # Called after the native channels have joined. Run the same
            # LOCO revoke as the page, even when WebKit disappeared first.
            with lock:
                if lease is not None:
                    stats["fallback"] = True
                    sample(
                        dict(
                            key=key,
                            commands=["revoke"],
                            time=float(lease.clock.now) * 1000,
                        )
                    )
                if lease is not None or slot is not None:
                    raise RuntimeError("live frame owner after revoke")

        def report(self):
            with transfers:
                audit = archive.finish(list(writes))
            return dict(**stats, active=lease is not None, archive=audit)

    server = Service(("127.0.0.1", 0), partial(Local, catalog=catalog, session=None))
    server.daemon_threads = False
    return server, dict(url=f"http://127.0.0.1:{server.server_port}/", token=token)
