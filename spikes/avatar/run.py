"""Run a private, loopback-only Spike B session. Third-party assets stay outside the app and Git."""

import argparse
import asyncio
import sys
from contextlib import nullcontext, contextmanager, suppress
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import select
import socket
import stat
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit

from portraits import PACK, DEFAULT, add_appearance_argument, read_portrait
from workshop import read_workshop
from metrics import Samples
from assets import Catalog, Invalid, describe, member, model_refs

HERE = Path(__file__).resolve().parent
LIBS = {
    "live2d.min.js": "96cd98047edc7ff319c35c344ede4dc62a286d3c7e1173e5365e7a7ea6bad69e",
    "pixi.min.js": "712a3e1943b062a907d86c5bb56b67c7b32a3f03b3654768b00b7016d30a24c6",
    "live2dcubismcore.min.js": "25ae938cb4fe282ce189b357bcc97e603d1e1f7ec78bf04150d401c23cdc792f",
    "index.min.js": "c6a16464c7e9295e9d21998e4dc5c6b8baffb17737953f811546e33024391f9e",
}
BUNDLE = "org.uaetheria.spikeb.renderer"


def socket_identity(path):
    info = path.lstat()
    if not stat.S_ISSOCK(info.st_mode):
        raise OSError("Host control path is not a socket")
    return info.st_dev, info.st_ino


@contextmanager
def chat_relay_ready(path, upstream, downstream):
    """Wait for stream input or loss of the private Unix socket name."""
    if not hasattr(select, "kqueue"):
        def readable():
            while downstream not in select.select((upstream, downstream), (), ())[0]:
                yield

        yield readable()
        return

    directory = os.open(path.parent, os.O_EVTONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        queue = select.kqueue()
        try:
            retired = select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME | select.KQ_NOTE_REVOKE
            queue.control([
                select.kevent(directory, filter=select.KQ_FILTER_VNODE,
                              flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                              fflags=retired | select.KQ_NOTE_WRITE),
                select.kevent(downstream, filter=select.KQ_FILTER_READ),
            ], 0)
            identity = socket_identity(path)

            def readable():
                # The socket begins unconnected. Register it after the handshake so
                # a pre-connect readiness event cannot look like a stream EOF.
                queue.control([select.kevent(upstream, filter=select.KQ_FILTER_READ)], 0)
                while True:
                    events = queue.control(None, 3)
                    for event in events:
                        if event.flags & select.KQ_EV_ERROR or event.ident == downstream.fileno():
                            return
                        if event.ident == directory:
                            if event.fflags & retired or socket_identity(path) != identity:
                                return
                    if any(event.ident == upstream.fileno() for event in events):
                        yield

            yield readable()
        finally:
            queue.close()
    finally:
        os.close(directory)


def prepare(args, catalog):
    routes = {p.name: p for p in (HERE / "web").iterdir() if p.is_file()}
    if args.libs and args.backend == "web":
        for name, expected in LIBS.items():
            path = args.libs / name
            if sha256(path.read_bytes()).hexdigest() != expected:
                raise Invalid("runtime digest mismatch")
            routes["lib/" + name] = path
    packs, public = {}, {}
    inputs = [(path, None) for path in args.model]
    for spec in getattr(args, "package", []):
        with member(spec.parent, spec.name) as stream:
            declared = json.load(stream)
        entry = declared["entrypoints"]["model"]
        from assets import relative

        if "/" in relative(entry):
            raise Invalid("model entry must be at package root")
        inputs.append((spec.parent / entry, declared))
    for path, declared in inputs:
        with member(path.parent, path.name) as stream:
            data = json.load(stream)
        refs = data["FileReferences"]
        paths = model_refs(data) | {path.name}
        package = path.name.removesuffix(".model3.json").lower()
        if package != "hiyori":
            raise Invalid("only the Hiyori SDK benchmark model is supported")
        with member(path.parent, refs["DisplayInfo"]) as stream:
            parameters = {param["Id"] for param in json.load(stream)["Parameters"]}
        caps = {
            "motions": list(refs.get("Motions", {})),
            "expressions": [e["Name"] for e in refs.get("Expressions", [])],
            "blink": all(k in parameters for k in ("ParamEyeLOpen", "ParamEyeROpen")),
            "lip": "ParamMouthOpenY" in parameters,
        }
        manifest = describe(
            path.parent,
            package,
            "1",
            path.name,
            paths,
            "Live2D",
            "Live2D Free Material",
            "Live2D Hiyori sample terms",
            ["macos-local", "ios-simulator-local"],
            caps,
        )
        digest = sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
        if digest != HIYORI_FILES:
            raise Invalid("unrecognized Hiyori file inventory")
        if declared is not None:
            if (
                declared["package_id"] != package
                or declared["files"] != manifest["files"]
                or declared["entrypoints"] != manifest["entrypoints"]
                or declared["capabilities"] != caps
                or set(declared["distribution_targets"]) - set(manifest["distribution_targets"])
                or not set(declared["platform_compatibility"]) <= set(manifest["platform_compatibility"])
                or ("macos-local" if args.platform == "macos" else "ios-simulator-local")
                not in set(declared["distribution_targets"]) & set(declared["platform_compatibility"])
            ):
                raise Invalid("manifest exceeds verified scope or model capabilities")
            manifest = declared
        root = catalog.install(path.parent, manifest)
        if manifest["package_version"] != "1":
            package += "--" + sha256(manifest["package_version"].encode()).hexdigest()[:12]
        if package in packs:
            raise Invalid("duplicate outfit entry")
        packs[package] = (root, manifest)
        public[package] = {
            "entry": path.name,
            "capabilities": caps,
            "size": manifest["size"],
            "inventory_sha256": digest,
            "moc_sha256": manifest["files"][refs["Moc"]]["sha256"],
        }
    if packs and not args.libs and args.backend == "web":
        raise Invalid("supply pinned local runtime with --libs")
    return routes, packs, public


@contextmanager
def bridge(args, catalog):
    prepared_at = time.monotonic()
    routes, packs, packages = prepare(args, catalog)
    appearance = getattr(args, "appearance", DEFAULT)
    fallback = getattr(args, "art_pack", None) or PACK
    source = nullcontext(fallback)
    if appearance == DEFAULT and getattr(args, "pet_runtime", None) and not packages:
        from default_install import startup_source
        source = startup_source(args.state, fallback)
    with source as root:
        portrait = read_portrait(appearance, root=root)
        workshop, media = {}, {}
        if (portrait or appearance == DEFAULT) and getattr(args, "pet", False) and not packages:
            workshop, media = read_workshop(appearance, root=root)
    verified_at = time.monotonic()
    epoch = secrets.token_urlsafe(24)
    catalog.lease(epoch, continuous=getattr(args, "pet", False))
    def active_outfit():
        active = catalog.active(args.character)
        return next((name for name, (_, m) in packs.items()
                     if active == (m["package_id"], m["package_version"])), None)

    config = {
        "appearance": appearance,
        "workshop": workshop,
        "portrait_available": portrait is not None,
        "pet": getattr(args, "pet", False),
        "probe": getattr(args, "probe", False),
        "platform": args.platform,
        "backend": args.backend,
        "bench": not args.interactive,
        "frames": args.frames,
        "display_probe": args.display_probe,
        "character_id": args.character,
        "packages": packages,
        "model_order": list(packages),
        "perception_preview": getattr(args,"perception_preview",False),
        "core_link": bool(args.core_state and args.operation and args.conversation),
    }
    rows, finished = [], threading.Event()

    pet = getattr(args, "pet_runtime", None)
    outfits = None
    native_link = None
    chat = None
    chat_observer = threading.Lock()
    chat_connection = None
    bridge_retiring = False
    if pet:
        from quick_chat import SOCIAL_METHODS, CONVERSATION_METHODS, SERVICE_METHODS, LIFECYCLE_METHODS, MEMORY_FIELDS, PERSONA_FIELDS, PROFILE_METHODS, QuickChat
        def binding_changed(scope):
            if native_link:
                native_link.rebind(scope)
            if outfits:
                outfits.rebind(scope.get("character_id"), scope.get("conversation_id"))
            pet.chat_scope = scope

        chat = QuickChat(args, binding_changed)
        if hasattr(pet, "chat_scope"):
            chat.scope = pet.chat_scope
        config.update(chat.scope)
    if pet and appearance == DEFAULT and not packages:
        from natural_idle import NaturalIdlePackage, SPEC as idle_spec
        from outfit_link import OutfitLink
        from static_outfits import StaticPackages
        static = StaticPackages(args.state / "static-packages")
        blink = NaturalIdlePackage(static)
        config["natural_idle"] = idle_spec
        outfits = OutfitLink(args.core_state, config["character_id"], static, config.get("conversation_id"))
        outfits.diagnostics.startup(root, portrait, workshop, media,
                                   "配置的外部精选目录" if getattr(args, "art_pack", None) else "开发环境 PACK")
        config["default_source"] = outfits.diagnostics.loaded["source"]
        config["diagnostic_private_roots"] = [str(p) for p in (args.state, args.core_state, outfits.diagnostics.art) if p]
        if args.core_state:
            from workshop_link import WorkshopLink
            native_link = WorkshopLink(args, catalog, epoch)
            native_link.scope.update(chat.scope)
    config["outfit_motions"] = {k: {**p.motion.descriptor(), "installed": p.path.is_file()}
                                for k, p in outfits.motions.items()} if outfits else {}
    if outfits:
        config["outfit_expressions"] = {
            outfit: dict(digest=pack.identity, entries=pack.spec["entries"], neutral=pack.neutral,
                         installed=pack.path.is_file(), resource="expressions" if outfit == "base" else "work-expressions")
            for outfit, pack in outfits.expression_packs.items()}
        config["base_expressions"] = config["outfit_expressions"]["base"]
    config["outfit_core_configured"] = bool(getattr(args, "core_state", None))
    config["static_outfits"] = outfits is not None
    config["workshop_link"] = native_link is not None
    if pet:
        pet.record({"kind":"stage","stage":"asset_verified","duration_ms":round((verified_at-prepared_at)*1000,2)})

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def path_key(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                raise Invalid("wrong host")
            prefix = "/" + epoch + "/"
            path = unquote(urlsplit(self.path).path)
            if not path.startswith(prefix):
                raise Invalid("wrong lease")
            return path[len(prefix) :]

        def reply(self, data, mime="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-eval'; style-src 'unsafe-inline'; "
                "img-src 'self' blob: data:; connect-src 'self' blob:; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def chat_notices(self):
            from aetheria_m0.chat_notices import MAX_FRAME, METHOD, VERSION
            from aetheria_m0.host import secure_root
            from aetheria_m0.wire import IO_TIMEOUT, ProtocolError

            nonlocal chat_connection
            with chat_observer:
                if not chat or not chat.state or bridge_retiring or chat_connection is not None:
                    self.send_error(503)
                    return
                chat_connection = self.connection
            try:
                path = secure_root(chat.state, create=False)
                with socket.socket(socket.AF_UNIX) as upstream, chat_relay_ready(
                    path, upstream, self.connection
                ) as ready:
                    upstream.settimeout(IO_TIMEOUT)
                    upstream.connect(os.fspath(path))
                    upstream.sendall(json.dumps({"method": METHOD, "version": VERSION}).encode() + b"\n")
                    first = b""
                    while b"\n" not in first and len(first) < MAX_FRAME:
                        data = upstream.recv(MAX_FRAME - len(first))
                        if not data:
                            raise EOFError
                        first += data
                    if b"\n" not in first:
                        raise ValueError("invalid notification handshake")
                    hello = json.loads(first.split(b"\n", 1)[0])
                    if hello == {"error": "invalid_request"} or hello == {"error": "unsupported_version"}:
                        self.reply(b'{"legacy":true}\n', "application/x-ndjson")
                        return
                    if hello.get("version") != VERSION:
                        self.send_error(503)
                        return
                    self.connection.settimeout(IO_TIMEOUT)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(first)
                    for _ in ready:
                        frame = upstream.recv(MAX_FRAME)
                        if not frame:
                            return
                        self.wfile.write(frame)
            except (EOFError, OSError, ValueError, ProtocolError):
                pass  # Close the response. A supported renderer invalidates its projection.
            finally:
                with chat_observer:
                    chat_connection = None

        def do_GET(self):
            try:
                key = self.path_key()
                if key == "chat_notices":
                    self.chat_notices()
                    return
                if outfits and key == "natural-idle":
                    self.reply(blink.read(), "application/octet-stream")
                    return
                if outfits and key.startswith("expression/"):
                    parts = key.split("/")
                    outfit, code = ("base", parts[1]) if len(parts) == 2 else parts[1:]
                    self.reply(outfits.expression_packs[outfit].image(code), "image/png")
                    return
                if outfits and key in ("motion/base", "motion/work"):
                    self.reply(outfits.motions[key.split("/")[1]].read(), "application/octet-stream")
                    return
                if outfits and key in ("static/base", "static/work"):
                    self.reply(static.read(key.split("/")[1]), "image/png")
                    return
                if key in media:
                    self.reply(*media[key])
                    return
                if key == "portrait" and portrait is not None:
                    self.reply(*portrait)
                    return
                if key == "config.json":
                    self.reply(json.dumps({**config, "active": active_outfit(), "generation": catalog.generation(epoch)}).encode())
                    return
                if key.startswith("asset/"):
                    _, serial, package, name = key.split("/", 3)
                    root, manifest = packs[package]
                    if (
                        not serial.isdecimal()
                        or name not in manifest["files"]
                        or not catalog.enabled(manifest["package_id"], manifest["package_version"])
                    ):
                        raise Invalid("undeclared resource")
                    path = root / name
                else:
                    path = routes[key]
                data = path.read_bytes()
                if key in ("index.html", "pet.html") and not packages:
                    start = data.index(b"<!-- runtime-start -->")
                    end = data.index(b"<!-- runtime-end -->") + len(b"<!-- runtime-end -->")
                    data = data[:start] + data[end:]
                self.reply(data, mimetypes.guess_type(path)[0] or "application/octet-stream")
            except (BrokenPipeError, ConnectionResetError):
                return  # Renderer retired during a resource read.
            except (KeyError, ValueError, OSError):
                self.send_error(404)

        def do_POST(self):
            try:
                key = self.path_key()
                if self.headers.get_content_type() != "application/json":
                    raise Invalid("invalid request")
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    raise Invalid("invalid length")
                item = json.loads(self.rfile.read(length))
                if outfits and key == "resource_details" and item.get("mode") in ("open", "refresh", "check"):
                    result = outfits.diagnostics.report(item["card"], item["mode"])
                    task = outfits.importer.snapshot()
                    if task.get("outfit") == item["card"]:
                        result = {**result, "import_input": {k: task[k] for k in (
                            "input_type", "input_name", "zip_bytes", "zip_sha256", "entry", "manifest_sha256",
                            "motion_manifest_sha256", "schema", "sample_commit", "source_indexes",
                            "expression_index_sha256", "stage", "components", "existing_expressions",
                            "installed", "reused", "source_bytes", "error") if k in task}}
                elif outfits and key == "natural_idle_install":
                    try:
                        result = {"revision": blink.install(item["sample"])}
                    except (ValueError, OSError) as exc:
                        result = {"error": str(exc)}
                elif outfits and key == "resource_import":
                    result = outfits.importer.start(item)
                elif outfits and key == "resource_cancel":
                    result = outfits.importer.cancel(item)
                elif outfits and key in ("expression_check", "expression_install", "motion_check", "motion_install", "outfit_restore", "outfit_observe", "outfit_install", "outfit_begin", "outfit_frame", "outfit_cancel"):
                    result = outfits.call(key, item)
                elif key == "retire_window" and pet:
                    result = catalog.retire_window(epoch, item["generation"])
                elif key in ("perception_settings","perception_pause") and pet and config["perception_preview"]:
                    from aetheria_m0.__main__ import request
                    from aetheria_m0.wire import ProtocolError
                    try:
                        result = asyncio.run(request(args.core_state,key))
                    except (ProtocolError, OSError, TimeoutError, EOFError):
                        raise Invalid("perception unavailable") from None
                elif chat and (key in CONVERSATION_METHODS or key in SERVICE_METHODS or key in LIFECYCLE_METHODS or key in PERSONA_FIELDS or key in SOCIAL_METHODS or key in PROFILE_METHODS or key in ("chat_choices", "chat_bind", "chat_submit", "chat_cancel", "chat_snapshot")):
                    result = chat.call(key, item)
                elif chat and key in MEMORY_FIELDS:
                    result = chat.memory_call(key, item)
                elif native_link and key.startswith("proactive_"):
                    from aetheria_m0.proactive import INPUTS
                    if key not in INPUTS or not isinstance(item, dict):
                        raise Invalid("invalid request")
                    result = native_link.companion(key, item)
                elif native_link and key in ("workshop_state", "workshop_validate", "workshop_receipt", "workshop_retire"):
                    result = native_link.call(key, item)
                    if key == "workshop_receipt" and config["probe"]:
                        # Pre-A4 probes did not number their attempts.
                        attempt = {"attempt": item["attempt"]} if "attempt" in item else {}
                        if result.get("received_at_ms"):
                            pet.record({"kind": "workshop_ack", **result, **attempt})
                        elif "rejected" in result:
                            identity = {k: item[k] for k in ("generation", "command_id", "core_epoch",
                                                             "operation", "turn_id", "stages")}
                            pet.record({"kind": "workshop_rejected", **identity, **attempt, "reason": result["rejected"]})
                elif key == "pet_control" and pet:
                    result = pet.poll()
                    if outfits and item.get("natural_idle_status"):
                        result["natural_idle_revision"] = blink.status()
                    if outfits and item.get("check_packages"):
                        result["import_task"] = outfits.importer.snapshot()
                        result["default_disk"] = outfits.diagnostics.disk_summary()
                    if outfits and item.get("appearance_scope"):
                        method = "outfit_inspect_window" if item.get("check_packages") else "outfit_watch"
                        result["appearance"] = outfits.call(method, item["appearance_scope"])
                        if "identity" in item:
                            target = {"character_id": item["appearance_scope"]["character_id"]}
                            if item["identity"].get("conversation_id"):
                                target["conversation_id"] = item["identity"]["conversation_id"]
                            identity = outfits.call("outfit_identity", target)
                            if "name" in identity:
                                result["appearance"]["identity"] = identity
                    selected = item.get("appearance_scope", {}).get("selection_id")
                    if outfits and (item.get("check_packages") or selected):
                        result.setdefault("appearance", {})["resources"] = outfits.resources()
                    if outfits and item.get("expression_scope"):
                        scope = item["expression_scope"]
                        checked = outfits.call("expression_check", scope)
                        if "error" in checked:
                            checked = outfits.call("outfit_observe", scope)
                        result["expression_scope"] = checked
                elif key in ("intent", "presentation_receipt") and args.core_state:
                    if pet and not catalog.eligible(epoch,item["generation"]):
                        raise Invalid("retired surface")
                    from aetheria_m0.__main__ import request
                    from aetheria_m0.wire import ProtocolError

                    try:
                        result = asyncio.run(
                            request(
                                args.core_state,
                                "presentation_intent" if key == "intent" else "presentation_receipt",
                                **({k:item[k] for k in ("command_id","core_epoch")} if key == "presentation_receipt" else {}),
                                operation=args.operation,
                                character_id=args.character,
                                conversation_id=args.conversation,
                                generation=item["generation"],
                                outfit_id=item["outfit"],
                            )
                        )
                    except ProtocolError:
                        raise Invalid("scoped intent unavailable") from None
                elif key == "begin" and item["character"] == args.character:
                    outfit = item["outfit"]
                    if outfit in packs:
                        m = packs[outfit][1]
                        result = catalog.begin(
                            epoch, item["generation"], args.character, m["package_id"], m["package_version"]
                        )
                    else:
                        catalog.invalidate(epoch, item["generation"])
                        result = False
                elif key == "eligible":
                    result = catalog.eligible(epoch, item["generation"])
                elif key == "asset_live":
                    m = packs[item["outfit"]][1]
                    result = catalog.generation(epoch) > 0 and catalog.enabled(
                        m["package_id"], m["package_version"]
                    )
                elif key == "invalidate":
                    result = catalog.invalidate(epoch, item["generation"])
                elif key == "frame":
                    result = catalog.frame(epoch, item["generation"])
                elif key == "evidence":
                    if pet:
                        pet.record(item)
                    else:
                        rows.append(item)
                    if item["kind"] in ("complete", "error"):
                        finished.set()
                    result = True
                else:
                    raise Invalid("unknown command")
                self.reply(json.dumps(result).encode())
            except (BrokenPipeError, ConnectionResetError):
                return  # A closed renderer has no recipient for this completed request.
            except (KeyError, ValueError, TypeError, RuntimeError, OSError):
                self.send_error(400)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/{epoch}", packages, rows, finished
        finally:
            with chat_observer:
                bridge_retiring = True
                if chat_connection is not None:
                    with suppress(OSError):
                        chat_connection.shutdown(socket.SHUT_RDWR)
            if chat:
                chat.close()
            if outfits:
                outfits.close()
            if native_link:
                native_link.close()
            server.shutdown()
            thread.join()


# Digest of the complete model3 dependency closure in the upstream Hiyori sample.
HIYORI_FILES = "bb983da70e213a811c0f95cf8b143b0772308cd298a2648e45403a139e465b26"


def run(args):
    if args.core_state and (
        not args.conversation or not args.operation or args.backend != "web" or args.platform != "macos"
    ):
        raise Invalid("Core preview requires macOS Web, Conversation and Operation")
    if args.backend == "metal" and not os.environ.get("CUBISM_NATIVE_ROOT"):
        raise Invalid("set CUBISM_NATIVE_ROOT to the extracted SDK 5-r.5")
    if args.backend == "metal" and not (args.model or args.package):
        raise Invalid("Metal probe requires a model")
    if not 8 <= args.frames <= 1800:
        raise Invalid("frame count out of range")
    if args.platform == "ios" and not args.sim:
        raise Invalid("supply the booted simulator UDID")
    with tempfile.TemporaryDirectory(prefix="aeth-avatar-") as temp:
        cache = Catalog(args.state or Path(temp) / "cache")
        build = Path(temp) / "build"
        build_env = os.environ.copy()
        if args.backend != "metal":
            build_env.pop("CUBISM_NATIVE_ROOT", None)
        subprocess.run([HERE / "apple/build.sh", args.platform, build], env=build_env, check=True)
        app = build / "AvatarSpike.app"
        with bridge(args, cache) as (url, packages, rows, finished):
            samples = Samples()
            if args.platform == "ios":
                subprocess.run(["xcrun", "simctl", "install", args.sim, app], check=True)
                launch = subprocess.check_output(
                    [
                        "xcrun",
                        "simctl",
                        "launch",
                        "--terminate-running-process",
                        args.sim,
                        BUNDLE,
                        "-spikeURL",
                        url,
                    ],
                    text=True,
                )
                pid = int(launch.strip().rsplit(":", 1)[1])
                proc = None
            else:
                proc = subprocess.Popen([app / "Contents/MacOS/AvatarSpike", "-spikeURL", url])
                pid = proc.pid
            try:
                limit = time.monotonic() + (86400 if args.interactive else 180)
                backgrounded = False
                while not finished.wait(0.2):
                    if not args.interactive:
                        samples.sample(pid)
                    if (
                        args.platform == "ios"
                        and not backgrounded
                        and any(r["kind"] == "lifecycle_probe" for r in rows)
                    ):
                        backgrounded = True
                        subprocess.run(
                            ["xcrun", "simctl", "launch", args.sim, "com.apple.Preferences"],
                            check=True,
                            stdout=subprocess.DEVNULL,
                        )
                        time.sleep(1.2)
                        resumed = subprocess.check_output(
                            ["xcrun", "simctl", "launch", args.sim, BUNDLE], text=True
                        )
                        if int(resumed.rsplit(":", 1)[1]) != pid:
                            raise RuntimeError("simulator process was relaunched instead of resumed")
                    if proc and proc.poll() is not None:
                        if args.interactive and proc.returncode == 0:
                            return
                        raise RuntimeError("renderer exited before verified frame")
                    if time.monotonic() > limit:
                        raise TimeoutError("renderer timed out")
                rows = list(rows)
                terminal = next(r for r in rows if r["kind"] in ("complete", "error"))
                if packages and terminal["kind"] == "complete":
                    start = {r["package_id"]: r for r in rows if r["kind"] == "model_start"}
                    for end in (r for r in rows if r["kind"] == "model_end"):
                        first = start[end["package_id"]]
                        delta_ms = end["uptime_ms"] - first["uptime_ms"]
                        target = next(r for r in terminal["rows"] if r["package_id"] == end["package_id"])
                        target["shell_cpu_percent"] = (
                            100000 * (end["shell_cpu_s"] - first["shell_cpu_s"]) / delta_ms
                        )
                        target["shell_peak_rss_mib"] = end["shell_peak_rss_mib"]
                result = {
                    "platform": args.platform,
                    "environment": "simulator" if args.platform == "ios" else "mac",
                    "packages": packages,
                    "events": rows,
                    "os_samples": samples.report(),
                    "runtime_sha256": LIBS if args.libs and args.backend == "web" else {},
                }
                for row in rows:
                    row.pop("uptime_ms", None)
                if args.output:
                    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
                else:
                    print(json.dumps(result, indent=2))
                if terminal["kind"] == "error":
                    raise RuntimeError(terminal["code"])
            finally:
                if proc is not None:
                    if proc.poll() is None:
                        proc.terminate()
                    proc.wait(timeout=10)
                else:
                    subprocess.run(["xcrun", "simctl", "terminate", args.sim, BUNDLE], check=False)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parents[1]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("ios", "macos"), required=True)
    parser.add_argument("--backend", choices=("web", "metal"), default="web")
    add_appearance_argument(parser)
    parser.add_argument("--sim")
    parser.add_argument("--package", type=Path, action="append", default=[])
    parser.add_argument("--model", type=Path, action="append", default=[])
    parser.add_argument("--libs", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--character", default="synthetic-character")
    parser.add_argument("--core-state", type=Path)
    parser.add_argument("--conversation")
    parser.add_argument("--operation")
    parser.add_argument("--frames", type=int, default=90)
    parser.add_argument("--display-probe", action="store_true")
    parser.add_argument("--interactive", action="store_true")
    run(parser.parse_args())
