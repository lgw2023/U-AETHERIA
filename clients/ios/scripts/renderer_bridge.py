"""Simulator-only, read-only IOS-02 asset bridge. Assets and capability URLs stay local."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import importlib.util
import importlib
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import secrets
import signal
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[3]
AVATAR = ROOT / "spikes" / "avatar"
WEB = Path(__file__).resolve().parents[1] / "renderer"
SOURCES = ("synthetic", "portrait", "model")
FAULTS = ("none", "load-failed", "empty-frame", "delayed")
JSON_MIME = "application/json; charset=utf-8"


class BridgeInputError(ValueError):
    """Fixed diagnostic codes only: never include a local resource path or a lease."""


@dataclass(frozen=True)
class Prepared:
    source: str
    routes: dict[str, tuple[bytes, str]]
    packages: dict[str, dict[str, tuple[bytes, str]]]
    config: dict
    cache_root: Path | None = None


def _spike():
    # Import the existing validator, not its CLI or macOS bridge/launcher.
    location = str(AVATAR)
    if location not in sys.path:
        sys.path.insert(0, location)
    name = "u_aetheria_ios02_spike_source"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, AVATAR / "run.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(name, None)
            raise
    return sys.modules[name]


def _mime(path: str) -> str:
    if path.endswith(".js"):
        return "text/javascript; charset=utf-8"
    return mimetypes.guess_type(path)[0] or "application/octet-stream"


def _json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _read_portrait(reader, appearance, **kwargs):
    class LocalDiagnostic(logging.Filter):
        def filter(self, record):
            if record.module == "portraits":
                record.msg, record.args = "Local portrait validation failed", ()
            return True

    diagnostic = LocalDiagnostic()
    logger = logging.getLogger()
    logger.addFilter(diagnostic)
    try:
        return reader(appearance, **kwargs)
    finally:
        logger.removeFilter(diagnostic)


@contextmanager
def prepare_resources(*, source="synthetic", appearance="DeepSeek", art_pack=None,
                      model=None, libs=None, fault="none", delay_ms=250):
    """Snapshot validated bytes; HTTP requests cannot change or enumerate the source files."""
    if source not in SOURCES or fault not in FAULTS:
        raise BridgeInputError("invalid_source")
    if type(delay_ms) is not int or not 0 <= delay_ms <= 30_000:
        raise BridgeInputError("invalid_delay")
    if source != "synthetic" and fault != "none":
        raise BridgeInputError("fixture_requires_synthetic")
    if source != "model" and (model is not None or libs is not None):
        raise BridgeInputError("unexpected_model_input")
    if source == "model" and (model is None or libs is None):
        raise BridgeInputError("model_and_runtime_required")
    if source == "model" and Path(model).name.lower() != "hiyori.model3.json":
        raise BridgeInputError("unsupported_ios_model")
    if source != "portrait" and art_pack is not None:
        raise BridgeInputError("unexpected_portrait_input")

    html = (WEB / "host.html").read_bytes()
    if source != "model":
        start = html.index(b"<!-- runtime-start -->")
        end = html.index(b"<!-- runtime-end -->") + len(b"<!-- runtime-end -->")
        html = html[:start] + html[end:]
    routes = {
        "host.html": (html, "text/html; charset=utf-8"),
        "host.js": ((WEB / "host.js").read_bytes(), _mime("host.js")),
        "coordinator.js": ((AVATAR / "web" / "coordinator.js").read_bytes(), _mime("coordinator.js")),
        "renderer.js": ((AVATAR / "web" / "renderer.js").read_bytes(), _mime("renderer.js")),
    }
    display_name = appearance if source == "portrait" else "Hiyori" if source == "model" else "合成渲染夹具"
    config = {"schema": 1, "source": source, "appearance": display_name,
              "packages": {}, "model_order": [], "portrait_available": False,
              "fixture_fault": fault, "fixture_delay_ms": delay_ms}
    packages = {}
    with tempfile.TemporaryDirectory(prefix="u-aetheria-ios-renderer-") as temporary:
        cache_root = Path(temporary) / "cache"
        if source == "portrait":
            spike = _spike()
            portraits = importlib.import_module("portraits")
            if appearance not in portraits.PORTRAITS:
                raise BridgeInputError("unsupported_portrait")
            kwargs = {"root": Path(art_pack)} if art_pack is not None else {}
            portrait = _read_portrait(spike.read_portrait, appearance, **kwargs)
            if portrait is None:
                raise BridgeInputError("portrait_unavailable")
            routes["portrait"] = portrait
            config["portrait_available"] = True
        elif source == "model":
            from hashlib import sha256
            spike = _spike()
            catalog = spike.Catalog(cache_root)
            args = SimpleNamespace(platform="ios", backend="web", libs=Path(libs),
                                   model=[Path(model)], package=[])
            validated_routes, installed, public = spike.prepare(args, catalog)
            # Only the four pinned libraries are carried over; no existing web page,
            # private Core route, or arbitrary source directory is exposed.
            for name, expected in spike.LIBS.items():
                data = validated_routes["lib/" + name].read_bytes()
                if sha256(data).hexdigest() != expected:
                    raise BridgeInputError("runtime_changed")
                routes["lib/" + name] = (data, _mime(name))
            for package, (installed_root, manifest) in installed.items():
                members = {}
                for name, metadata in manifest["files"].items():
                    with spike.member(installed_root, name) as stream:
                        data = stream.read(metadata["size"] + 1)
                    if len(data) != metadata["size"] or sha256(data).hexdigest() != metadata["sha256"]:
                        raise BridgeInputError("installed_resource_changed")
                    members[name] = (data, _mime(name))
                packages[package] = members
            config["packages"] = public
            config["model_order"] = list(public)
        routes["config.json"] = (_json(config), JSON_MIME)
        yield Prepared(source, routes, packages, config, cache_root)


@contextmanager
def serve(prepared: Prepared):
    """Serve only immutable prepared bytes at a private, random loopback capability."""
    lease = secrets.token_urlsafe(24)
    prefix = "/" + lease + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            # BaseHTTPRequestHandler otherwise prints the capability-bearing path.
            pass

        def _send(self, status, data=b"", mime="text/plain; charset=utf-8", *, head=False):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-eval'; "
                             "style-src 'unsafe-inline'; img-src 'self' blob: data:; "
                             "connect-src 'self' blob:; frame-src 'none'; frame-ancestors 'none'; "
                             "base-uri 'none'; object-src 'none'; media-src 'none'")
            if status == 405:
                self.send_header("Allow", "GET, HEAD")
            self.end_headers()
            if not head:
                self.wfile.write(data)

        def _key(self):
            authority = f"127.0.0.1:{self.server.server_port}"
            origin = "http://" + authority
            if self.headers.get("Host") != authority:
                raise BridgeInputError("wrong_host")
            if self.headers.get("Origin") not in (None, origin):
                raise BridgeInputError("wrong_origin")
            referrer = self.headers.get("Referer")
            if referrer is not None:
                ref = urlsplit(referrer)
                if ref.scheme != "http" or ref.netloc != authority or not ref.path.startswith(prefix):
                    raise BridgeInputError("wrong_referrer")
            if self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin"):
                raise BridgeInputError("wrong_site")
            target = urlsplit(self.path)
            if target.scheme or target.netloc or target.fragment:
                raise BridgeInputError("invalid_target")
            if re.search(r"%(?:2f|5c|00)", target.path, re.I):
                raise BridgeInputError("invalid_path")
            path = unquote(target.path, errors="strict")
            if not path.startswith(prefix) or "\\" in path or "\0" in path:
                raise BridgeInputError("wrong_lease")
            key = path[len(prefix):]
            if any(part in ("", ".", "..") for part in key.split("/")):
                raise BridgeInputError("invalid_path")
            # Page parameters are parsed by the host; resources have no query surface.
            if target.query and key != "host.html":
                raise BridgeInputError("invalid_query")
            return key

        def _get(self, *, head=False):
            try:
                key = self._key()
                if key.startswith("asset/"):
                    _, serial, package, name = key.split("/", 3)
                    if not re.fullmatch(r"[0-9]{1,16}", serial) or int(serial) < 1:
                        raise BridgeInputError("invalid_serial")
                    data, mime = prepared.packages[package][name]
                else:
                    data, mime = prepared.routes[key]
                self._send(200, data, mime, head=head)
            except (BridgeInputError, KeyError, ValueError, UnicodeError):
                self._send(404, b"Not found\n", head=head)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

        def do_GET(self):
            self._get()

        def do_HEAD(self):
            self._get(head=True)

        def _readonly(self):
            self._send(405, b"Read-only bridge\n")

        do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _readonly

    class Server(ThreadingHTTPServer):
        daemon_threads = True

        def get_request(self):
            connection, address = super().get_request()
            connection.settimeout(3)
            return connection, address

    with Server(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield {"base_url": f"http://127.0.0.1:{server.server_port}{prefix}",
                   "source": prepared.source, "pid": os.getpid()}
        finally:
            server.shutdown()
            worker.join(timeout=5)


@contextmanager
def connection_record(path, record):
    """A one-session local connection file, not a durable evidence artifact."""
    if path is None:
        print(json.dumps(record), flush=True)
        yield
        return
    path = Path(path)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    identity = os.fstat(descriptor)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(_json(record) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        yield
    finally:
        try:
            current = path.lstat()
            if (current.st_dev, current.st_ino) == (identity.st_dev, identity.st_ino):
                path.unlink()
        except FileNotFoundError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=SOURCES, default="synthetic")
    parser.add_argument("--appearance", default="DeepSeek")
    parser.add_argument("--art-pack", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--libs", type=Path)
    parser.add_argument("--fault", choices=FAULTS, default="none")
    parser.add_argument("--delay-ms", type=int, default=250)
    parser.add_argument("--connection-file", type=Path)
    args = parser.parse_args(argv)
    stopped = threading.Event()
    previous = {}
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, lambda *_: stopped.set())
        with prepare_resources(source=args.source, appearance=args.appearance, art_pack=args.art_pack,
                               model=args.model, libs=args.libs, fault=args.fault, delay_ms=args.delay_ms) as prepared:
            with serve(prepared) as record, connection_record(args.connection_file, record):
                stopped.wait()
    except (OSError, ValueError, ImportError, RuntimeError):
        print(json.dumps({"error": "renderer_source_unavailable"}), file=sys.stderr)
        return 2
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
