"""One ephemeral loopback origin per AppKit candidate. No Host or Core IPC."""

import json
import secrets
import socket
import threading
import time
from collections import deque
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from adapters.webgl2.r20_live import (
    FullBodyWorkshop,
    Lease,
    SIZE,
    builder,
    cv2,
    encode,
    registered_catalog,
)
from adapters.webgl2.r21 import Model

HERE = Path(__file__).resolve().parent
WEBGL = HERE.parent / "webgl2"
MODULES = {
    "/r21.frag": WEBGL / "r21.frag",
    "/r21.mjs": WEBGL / "r21.mjs",
    "/candidate.mjs": HERE / "candidate.mjs",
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
FOCUS = (797, 887, 1061, 970, 866, 337, 486, 1597, 1421, 1414, 1034, 140)


def ms():
    return time.monotonic_ns() / 1e6


def load(args):
    cv2.setNumThreads(1)
    front, side, middle, package, head, art, materials, left, right = map(Path, args)
    rig, ch, _, __, reg = builder(
        front, side, middle, package, SIZE, head_reference=head, art=art
    )
    model = Model(rig, ch, reg)
    catalog, views, _ = registered_catalog(materials, {"left": left, "right": right})
    return model, {"right": catalog["right"]}, views


def witnesses(model, root):
    from adapters.webgl2.r20_check import inputs, packets

    cases = list(inputs(root))
    return {i: next(packets(model, [cases[i]])) for i in FOCUS}


def server_for(model, catalog, views, out, cases=None, persistent=True, fast=False):
    pack = encode
    if fast:
        import orjson

        def array(value):
            raw = orjson.dumps(value.tolist())
            if b"null" in raw:
                raise ValueError("non-finite numeric array")
            return orjson.Fragment(raw)

        def pack(data):
            # Preserve the frozen conversion to Python scalars (not a reduced
            # precision numpy-to-decimal path). Reject non-finite replacements.
            return orjson.dumps(data, default=array)

        for frame in (cases or {}).values():
            if json.loads(pack(frame)) != json.loads(encode(frame)):
                raise ValueError("pose serialization drift")

    spec = encode(model.spec)
    lock = threading.Lock()
    token = secrets.token_urlsafe(32)
    cookie = "r22=" + secrets.token_urlsafe(32)
    lease = key = None
    # Only retain a bounded suffix. Archive accepted transfers incrementally.
    writes = deque(maxlen=128)
    stats = dict(leases=0, retired=0, replaced=0, requests=0)
    transfers = (out / "transport.jsonl").open("x")

    class Local(FullBodyWorkshop):
        protocol_version = "HTTP/1.1" if persistent else "HTTP/1.0"

        def setup(self):
            self.request.settimeout(15)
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
            if self.path == "/pet.css":
                return self.send_data(CSS, "text/css")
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
            if cases and self.path == "/pairs":
                return self.send_data(encode(list(cases)))
            if (
                cases
                and self.path.startswith("/pairs/")
                and self.path[7:] in map(str, cases)
            ):
                return self.send_data(pack(cases[int(self.path[7:])]))
            return self.send_error(404)

        def do_POST(self):
            nonlocal lease, key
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
            if (
                cases
                and self.path.startswith("/pixels/")
                and self.path[8:] in map(str, cases)
            ):
                i = int(self.path[8:])
                rects = {layer["id"]: layer["rect"] for layer in cases[i]["layers"]}
                expected = 16 * (
                    564 * 728 + sum(w * h for x, y, w, h in rects.values())
                )
                if expected != size or size > 64 << 20:
                    return self.send_error(400)
                body = self.rfile.read(size)
                if len(body) != size:
                    return self.send_error(400)
                stem = out / str(i)
                stem.with_suffix(".meta").write_bytes(
                    encode(
                        dict(layers=rects, diag=False, read=None, cpu=cases[i]["cpu"])
                    )
                )
                stem.with_suffix(".bin").write_bytes(body)
                return self.send_data(b"{}")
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
                        if lease is not None:
                            stats["replaced"] += 1
                        key = secrets.token_urlsafe()
                        lease = Lease(views, model)
                        stats["leases"] += 1
                        data = dict(key=key)
                    elif self.path == "/pose" and lease and key == msg.get("key"):
                        data = lease.sample(msg)
                        stats["requests"] += 1
                        if data.get("retired"):
                            lease = key = None
                            stats["retired"] += 1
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
            done = ms()
            with lock:
                writes.append(
                    [msg.get("session"), msg.get("id"), len(body), accepted, done]
                )
                if len(writes) >= 100:
                    transfers.write(json.dumps(list(writes)) + "\n")
                    writes.clear()

    class Service(ThreadingHTTPServer):
        def report(self):
            with lock:
                transfers.write(json.dumps(list(writes)) + "\n")
                transfers.close()
                return dict(**stats, active=lease is not None)

    server = Service(("127.0.0.1", 0), partial(Local, catalog=catalog, session=None))
    server.daemon_threads = False
    return server, dict(url=f"http://127.0.0.1:{server.server_port}/", token=token)
