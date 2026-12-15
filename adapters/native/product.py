"""One fresh local Host, one QuickChat and one Workshop surface per launch."""

import asyncio
import base64
import os
from hashlib import sha256
from concurrent.futures import ThreadPoolExecutor
import json
import struct
from queue import Queue
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.outfits import LEASE, PROFILE
from aetheria_m0.wire import ProtocolError
from assets import Catalog
from quick_chat import QuickChat
from workshop_link import WorkshopLink

from .companion import Companion
from .handoff import Dialogue
from .response import Response, Recent

KEYS = ("command_id", "core_epoch", "turn_id", "operation", "generation")
ERRORS = (OSError, EOFError, TimeoutError, ProtocolError)


class Product:
    def __init__(self, out, main, qa, package=None):
        self.package = package
        self.renderer = self.pending = self.outfit = self.preview = None
        self.displaced = False
        self.visual = None
        self.out, self.main, self.qa = out, main, qa
        self.state = out / "host"
        self.lock = threading.RLock()
        self.log = (out / "ipc.jsonl").open("x")
        self.records = Queue(4096)
        self.writer = threading.Thread(target=self.write_records, daemon=True)
        self.writer.start()
        self.proc = self.identity = self.operation = self.last = self.previous = None
        self.revision = 0
        self.hidden = False
        self.denied = None
        self.quitting = False
        self.pending_stop = False
        self.quiet = False
        self.link = self.chat = None
        # One outstanding authorization request, no speculative action queue.
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scope")
        self.future = self.projection = self.projected_keys = None
        self.deadline = 0
        self.valid_until = None
        self.invalid = threading.Event()
        self.invalid.set()
        self.last_stop = 0
        self.smile = False
        self.recent = Recent()
        self.intent = None
        self.media = self.feedback = None
        self.attending = self.nod = False
        self.encoding = self.source = None
        self.closed = False
        self.fault = None
        self.retiring = None

    def inject(self, point):
        # QA only. Consume one bounded plan, never delay revoke or cleanup.
        plan = self.fault
        if not self.qa or not plan or point != plan[0]:
            return
        _, delay, count = plan
        self.fault = (point, delay, count - 1) if count > 1 else None
        self.note("delay", point=point, ms=delay, remaining=count - 1)
        time.sleep(delay / 1000)
        self.note("returned", point=point)

    def note(self, what, **data):
        self.records.put_nowait(
            dict(mono_ns=time.monotonic_ns(), wall=time.time(), event=what, **data)
        )

    def write_records(self):
        while (row := self.records.get()) is not None:
            self.log.write(json.dumps(row) + "\n")

    def workshop(self, method, body):
        start = time.monotonic_ns()
        if method != "workshop_receipt":
            self.inject(method)
        result = self.link.call(method, body)
        if method == "workshop_receipt":
            self.inject(method)
        if self.qa:
            self.note("workshop", method=method, start=start)
        return result

    def ipc(self, method, **fields):
        start = time.monotonic_ns()
        self.inject(method)
        result = asyncio.run(request(self.state, method, **fields))
        if self.qa:
            self.note("ipc", method=method, start=start)
        return result

    def start(self):
        with (self.out / "host.log").open("ab") as stream:
            self.proc = subprocess.Popen(
                [
                    sys.executable,
                    "-E",
                    "-S",
                    "-B",
                    "-m",
                    "aetheria_m0",
                    "--state",
                    self.state,
                    "start",
                    "--adapter",
                    "mock",
                    "--offline-dialogue",
                ],
                env={
                    "QG_READY": "1",
                    "QG_LOCAL_WRITER": os.getenv("QG_LOCAL_WRITER", ""),
                    "QG_TIMING": "1" if self.qa else "0",
                    "HOME": str(self.out),
                    "PATH": "/usr/bin:/bin",
                    "TMPDIR": str(self.out),
                },
                cwd=self.main,
                stdout=stream,
                stderr=stream,
            )
        for _ in range(150):
            if self.proc.poll() is not None:
                break
            try:
                status = self.ipc("status")
                if status.get("runtime") == "ready":
                    self.note("host_ready", pid=self.proc.pid, status=status)
                    return
            except ERRORS:
                pass
            time.sleep(0.05)
        raise RuntimeError("Host unavailable")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.ipc("stop")
            except ERRORS:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
            self.note("host_exit", pid=self.proc.pid, code=self.proc.returncode)

    def __enter__(self):
        try:
            self.start()
            self.ids = []
            for name, count in (("栖光 C03", 2), ("离线对照", 1)):
                c = self.ipc("character_create", profile=dict(display_name=name))[
                    "character_id"
                ]
                for _ in range(count):
                    conv = self.ipc("conversation_create", character_id=c)
                    self.ids.append(
                        dict(character_id=c, conversation_id=conv["conversation_id"])
                    )
            self.primary = self.ids[0]["character_id"]
            if self.package:
                (self.state / "c03-offline.json").write_text(
                    json.dumps(dict(character_id=self.primary, package=self.package))
                )
                self.note("loaded", package=self.package)
            args = SimpleNamespace(
                core_state=self.state,
                state=self.out,
                character=self.primary,
                conversation=None,
            )
            catalog = Catalog(self.out / "catalog")
            epoch = uuid4().hex
            catalog.lease(epoch, continuous=True)
            self.link = WorkshopLink(args, catalog, epoch)
            self.chat = QuickChat(args, self.rebind)
            if self.call("chat_bind", self.ids[0]).get("binding") != self.ids[0]:
                raise RuntimeError("initial test binding unavailable")
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *exc):
        if self.closed:
            return
        self.closed = self.quitting = True
        self.invalid.set()
        try:
            self.worker.shutdown(wait=True)
            try:
                if self.chat:
                    self.chat.close()
            finally:
                if self.link:
                    try:
                        self.retire("exit")
                    finally:
                        self.link.close()
        finally:
            try:
                self.stop()
            finally:
                self.records.put(None)
                self.writer.join()
                self.log.close()

    def rebind(self, scope):
        # QuickChat.call waits for this worker while the caller holds the gate.
        self.retire("binding")
        self.link.rebind(scope)
        self.note("bind", binding=scope, binding_generation=self.chat.generation)

    def collect(self, packet):
        key = packet["job"]
        if self.encoding is None:
            self.encoding = dict(job=key, phase="generate", offset=0)
            self.source = bytearray()
            self.note("confirmed", job=key, operation=self.operation, **packet["times"])
        if self.encoding["job"] != key:
            raise ProtocolError("wrong job")
        if packet.get("error"):
            self.note("synthesis_failed", job=key, reason=packet["error"])
            self.source = self.encoding = None
            return False
        if "chunk" in packet:
            if packet["offset"] != len(self.source) or packet["size"] > 3000000:
                raise ProtocolError("bad offset")
            self.note("chunk", job=key, offset=packet["offset"])
            self.source.extend(base64.b64decode(packet["chunk"], validate=True))
            self.encoding["offset"] = len(self.source)
            if len(self.source) == packet["size"]:
                digest = sha256(self.source).hexdigest()
                if digest != packet["sha256"]:
                    raise ProtocolError("bad digest")
                self.encoding["sha256"] = digest
                if self.qa:
                    (self.out / (digest + ".wav")).write_bytes(self.source)
                self.note("synthesized", job=key, sha256=digest, **packet["times"])
        return True

    def can_interrupt(self):
        # A submitted turn owns the right to future speech even before a
        # synthesis job exists. A terminal turn with no media owns nothing.
        return bool(self.operation and not self.invalid.is_set() and (
            self.encoding or self.media or not self.last or
            self.last[-1] not in ("completed", "cancelled", "failed", "unknown")
        ))

    def release_media(self, phase):
        pending, self.encoding = self.encoding, None
        self.source = None
        if pending:
            self.note("synthesis_cancel", job=pending["job"], operation=self.operation)
            if self.outfit and self.proc.poll() is None:
                self.workshop("workshop_state", self.body(
                    projection="c03_poll", operation=self.operation,
                    media=dict(pending, phase=phase)))
        grant, self.media = self.media, None
        if grant:
            key = grant["id"]
            self.note("media_end", playback=key["playback"], phase=phase)
            if self.outfit and self.proc.poll() is None:
                self.workshop("workshop_state", self.body(
                    projection="c03_poll", operation=key["operation"],
                    media=dict(id=key, phase=phase)))
        self.feedback = None

    def retire(self, why):
        self.recent = Recent()
        self.intent = None
        self.release_media("interrupted")
        self.invalid.set()
        # QuickChat has already switched scope when its callback runs. Drain the
        # previous WorkshopLink binding, even if a denied state allocated the slot.
        if self.link.generation and self.revision == self.link.revision:
            old = {k: self.link.scope[k] for k in ("character_id", "conversation_id")}
            result = self.workshop(
                "workshop_retire", dict(revision=self.revision, binding=old)
            )
            self.note(
                "retire",
                reason=why,
                revision=self.revision,
                generation=self.link.generation,
                result=result,
            )
            self.revision += 1
        if self.visual:
            self.note("local_end", reason=why, command=self.visual["command_id"])
            self.visual = None
        if self.operation:
            self.note(
                "presentation_end",
                operation=self.operation,
                reason=why,
                last=self.last,
                revision=self.revision,
            )
        self.release_renderer()
        self.identity = self.operation = self.last = None
        self.pending_stop = True

    def release_renderer(self):
        renderer, pending = self.renderer, self.pending
        self.renderer = self.pending = self.outfit = self.preview = None
        if renderer:
            try:
                if pending:
                    self.note(
                        "cancel_pending", result=self.ipc("outfit_cancel", **pending)
                    )
                self.note(
                    "release_renderer", result=self.ipc("outfit_retire", **renderer)
                )
            except ERRORS as exc:
                self.note("local_end", reason=type(exc).__name__)

    def activate(self, epoch):
        if self.displaced:
            return False
        if not self.renderer:
            opened = self.ipc(
                "outfit_open", character_id=self.primary, profile_id=PROFILE
            )
            self.renderer = {k: opened[k] for k in LEASE}
            if opened["core_epoch"] != epoch:
                self.release_renderer()
                return False
            self.pending = self.ipc("outfit_begin", **self.renderer, **self.package)[
                "ticket"
            ]
            self.note("pending", ticket=self.pending)
            return False
        if self.pending:
            if not self.preview:
                return False
            active = self.ipc("outfit_frame", **self.pending)["active"]
            if active["ticket"] != self.pending:
                self.retire("wrong_ticket")
                return False
            self.note("activated", frame=self.preview, active=active)
            self.pending = None
            self.preview = None
            self.outfit = dict(
                character_id=self.primary,
                renderer_lease=self.renderer["lease"],
                active=active,
            )
            inspected = self.ipc("outfit_inspect", **self.renderer)
            if inspected != dict(active=active, pending=False):
                self.retire("pending")
                return False
        watch = self.ipc(
            "outfit_watch",
            character_id=self.primary,
            profile_id=PROFILE,
            lease=self.renderer["lease"],
            selection_id=self.outfit["active"]["ticket"]["selection_id"],
        )
        if not watch["owned"] or "active" in watch or watch["core_epoch"] != epoch:
            self.displaced = True
            self.retire("replaced")
            return False
        return True

    def body(self, **fields):
        if self.package:
            if not self.outfit:
                raise RuntimeError("no active C03 ticket")
            fields["outfit_scope"] = self.outfit
        return dict(binding=self.chat.scope, revision=self.revision, **fields)

    def call(self, key, item):
        if key == "surface" and item.get("action") in (
            "hide",
            "revoke",
            "disconnect",
            "quit",
        ):
            self.invalid.set()
        # The single chat stream and QuickChat's own lock serialize reads
        # with mutations. A slow read must not hold the presentation gate.
        if key in ("chat_snapshot", "chat_choices"):
            self.inject(key)
            result = self.chat.call(key, item)
            if self.qa:
                self.note("snapshot", method=key, error=result.get("error"))
            return result
        with self.lock:
            try:
                if key in (
                    "chat_bind",
                    "chat_submit",
                    "chat_cancel",
                    "conversation_reset_preview",
                    "conversation_reset_context",
                ):
                    if key in ("chat_submit", "chat_bind", "conversation_reset_context"):
                        self.release_media("interrupted")
                    result = self.chat.call(key, item)
                    if (
                        key == "chat_submit"
                        and result.get("submitted")
                        and not self.hidden
                        # A restored conversation can have an invalidated
                        # history until its first NEW submit. Track only that
                        # submit, subject to fresh state, identity and validate.
                        and not self.displaced
                        and not self.quitting
                        and (
                            not self.invalid.is_set()
                            or (self.identity is None and self.retiring is None)
                        )
                        and self.chat.scope["character_id"] == self.primary
                    ):
                        self.operation = result["submitted"]
                        self.last = None
                    if key != "chat_snapshot" or result.get("error"):
                        self.note(
                            key,
                            operation=item.get("operation"),
                            result={
                                k: result[k]
                                for k in ("submitted", "accepted", "error", "binding")
                                if k in result
                            },
                        )
                    return result
                if key != "surface":
                    return dict(error="unavailable")
                op = item["action"]
                self.note("control", action=op)
                if op == "compete" and self.qa and self.outfit:
                    old = self.outfit
                    peer = self.ipc(
                        "outfit_open", character_id=self.primary, profile_id=PROFILE
                    )
                    lease = {k: peer[k] for k in LEASE}
                    self.invalid.set()
                    self.displaced = True
                    rejected = self.workshop("workshop_state", self.body())
                    if rejected.get("rejected") != "stale_binding":
                        return dict(error="replacement")
                    self.retire("competing_window")
                    ticket = self.ipc("outfit_begin", **lease, **self.package)["ticket"]
                    cancelled = self.ipc("outfit_cancel", **ticket)
                    released = self.ipc("outfit_retire", **lease)
                    self.note(
                        "competition",
                        peer=item["peer"],
                        renderer_lease=old["renderer_lease"],
                        rejected=rejected,
                        cancelled=cancelled,
                        released=released,
                    )
                    return dict(
                        ok=bool(cancelled.get("cancelled") and released.get("retired"))
                    )
                if op in ("hide", "show"):
                    self.hidden = op == "hide"
                    if self.hidden:
                        self.retire(op)
                elif op == "stop":
                    self.last_stop = time.monotonic_ns()
                    self.release_media("interrupted")
                    self.operation = None
                elif op in ("revoke", "restore"):
                    if op == "revoke":
                        self.retire("before_archive")
                    else:
                        self.displaced = False
                    version = self.ipc("character_get", character_id=self.primary)[
                        "version"
                    ]
                    result = self.ipc(
                        "character_archive" if op == "revoke" else "character_restore",
                        character_id=self.primary,
                        expected_version=version,
                    )
                    self.note(
                        "permission",
                        state=result["state"],
                        permission_version=result["permission_version"],
                    )
                    self.retire(op)
                elif op == "disconnect":
                    self.stop()
                    self.retire("disconnected")
                elif op == "connect" and self.proc.poll() is not None:
                    self.displaced = False
                    self.start()
                elif op == "quit":
                    self.quitting = True
                    self.retire(op)
                return dict(ok=True)
            except ERRORS as exc:
                self.note("ipc_error", method=key, error=type(exc).__name__)
                return dict(error="unavailable")

    def serve(self, conn):
        with conn, conn.makefile("rb") as f:
            while line := f.readline(262145):
                if not line.endswith(b"\n"):
                    return
                key, body = json.loads(line)
                start = time.monotonic_ns()
                data = json.dumps(self.call(key, body), ensure_ascii=False).encode()
                if self.qa:
                    self.note("rpc", method=key, start=start)
                try:
                    conn.sendall(struct.pack("!I", len(data)) + data)
                except OSError:
                    self.note("client_closed", method=key)
                    return

    def receipt(self, keys):
        self.worker.submit(self.deliver, keys)
        return dict(stages=[])

    def missed(self, keys):
        self.worker.submit(self.failed_commit, keys)

    def failed_commit(self, keys):
        with self.lock:
            if not self.identity or self.invalid.is_set() or keys != self.previous:
                self.note(
                    "local_end", reason="missed_commit", command=keys["command_id"]
                )
                return
            result = self.workshop(
                "workshop_receipt", dict(keys, stages=["accepted", "started", "failed"])
            )
            self.note(
                "terminal", stage="failed", command=keys["command_id"], result=result
            )

    def deliver(self, keys):
        with self.lock:
            self.confirm(keys)

    def confirm(self, keys):
        if self.invalid.is_set() or not self.identity or keys != self.previous:
            return dict(stages=[])
        result = self.workshop(
            "workshop_receipt",
            dict(keys, stages=["accepted", "started", "visual_committed"]),
        )
        self.note("receipt", result=result)
        if result.get("stages") == ["accepted", "started", "visual_committed"]:
            self.visual = keys
        return dict(stages=result.get("stages", []))

    def terminal(self, stage):
        if self.visual:
            keys, self.visual = self.visual, None
            if self.invalid.is_set() or keys["revision"] != self.revision:
                self.note("local_end", reason=stage, command=keys["command_id"])
                return
            result = self.workshop(
                "workshop_receipt",
                dict(keys, stages=["accepted", "started", "visual_committed", stage]),
            )
            self.note(
                "terminal", stage=stage, command=keys["command_id"], result=result
            )

    def step(self, action):
        if action == "retire":
            self.retire("renderer")
            return dict(retired=True)
        return self.projection

    def refresh(self, queued):
        with self.lock:
            start = time.monotonic_ns()
            self.poll()
            # Drain contiguous authenticated chunks and digest acknowledgement
            # on the same worker, capped by requests and elapsed lock time.
            for _ in range(6):
                if (not self.encoding or not self.encoding["offset"] or
                        self.invalid.is_set() or time.monotonic_ns()-start > 32_000_000):
                    break
                self.poll()
            if self.qa:
                self.note(
                    "refresh",
                    queued=queued,
                    start=start,
                    revision=self.revision,
                    expiry=self.expiry,
                    operation=self.operation,
                    state=self.event and self.event["state"],
                )
            stop, self.pending_stop = self.pending_stop, False
            published = time.monotonic_ns()
            if self.qa and self.media:
                self.note("published", start=start, published=published, operation=self.operation,
                          approved=self.media["approved_ns"], playback=self.media["id"]["playback"])
            return start, self.revision, self.event, self.expiry, stop, self.previous, published, self.operation, self.media

    def guard(self, now):
        return (
            now < self.deadline
            and (not self.valid_until or self.valid_until > time.time() * 1000)
            and self.proc.poll() is None
        )

    def timeout(self, now):
        self.invalid.set()
        self.note(
            "guard",
            deadline=self.deadline,
            observed=now,
            expiry=self.valid_until,
            revision=self.revision,
            operation=self.operation,
        )
        self.deadline = 0
        self.projection = None
        self.retiring = self.worker.submit(self.expire, self.revision)

    def project(self):
        self.projection = None
        stop = False
        now = time.monotonic_ns()
        if self.retiring:
            if not self.retiring.done():
                return False, False
            self.retiring.result()
            self.retiring = self.future = None
        # An idle refresh published before the old deadline covers a delayed
        # consumer only when both scopes are still identical. Never bridge a
        # missing validation, expired Workshop command or active media gap.
        # Bound the wait to a fraction of one pose interval. Sample the
        # guard again after waiting. Never borrow against an unfinished poll.
        if (self.media and self.future and not self.future.done()
                and 0 < self.deadline - now < 210_000_000):
            try:
                self.future.result(timeout=.008)
            except TimeoutError:
                pass
            now = time.monotonic_ns()
        result = self.future.result() if self.future and self.future.done() else None
        if self.deadline and not self.invalid.is_set() and not self.guard(now):
            if not (result and result[6] < self.deadline and result[1] == self.revision
                    and result[0] + 500_000_000 > now and self.identity
                    and not self.valid_until and not self.operation and not result[7]
                    and not result[4] and not self.hidden and not self.quitting
                    and not self.displaced and self.proc.poll() is None):
                self.timeout(now)
                return False, False
            self.note("idle_bridge", old=self.deadline, published=result[6], start=result[0])
        if result:
            start, revision, event, expiry, stop, keys, published, operation, grant = result
            if self.qa:
                self.note("consume", published=published, start=start, revision=revision,
                          old=self.deadline, operation=operation)
            self.future = None
            if (
                revision == self.revision
                and event
                and event["state"] == "bound"
                and self.identity
                and not self.quitting
                and not self.hidden
            ):
                self.invalid.clear()
            if revision == self.revision and not self.invalid.is_set() and operation == self.operation:
                # Never extend an action across a failed or missing validation.
                if (
                    (event and event["state"] == "bound")
                    or expiry
                    or not self.operation
                    or (
                        self.last
                        and self.last[-1] in ("cancelled", "failed", "unknown")
                    )
                ):
                    self.deadline = start + 500_000_000
                    self.valid_until = expiry
                    self.projected_media = grant
                if event and (
                    event["state"] == "bound"
                    or (start > self.last_stop and self.operation == event["operation"])
                ):
                    self.projection = event
                    self.projected_keys = keys
        if self.invalid.is_set():
            self.deadline = 0
            self.valid_until = None
        elif not self.guard(now):
            self.timeout(now)
            return False, False
        if self.future is None:
            self.future = self.worker.submit(self.refresh, now)
        valid = not self.invalid.is_set() and self.guard(now)
        if not valid:
            self.projection = None
            if not self.invalid.is_set() and self.deadline:
                self.timeout(now)
            self.deadline = 0
        return valid, stop

    def expire(self, revision):
        with self.lock:
            if revision == self.revision and self.invalid.is_set() and self.identity:
                self.retire("timeout")

    def poll(self):
        self.event = None
        self.expiry = None
        scope = self.chat.scope
        if (
            self.quitting
            or self.hidden
            or scope.get("character_id") != self.primary
            or self.proc.poll() is not None
        ):
            self.retire("offline_or_unowned")
            return
        try:
            snapshot = None
            if self.identity and self.outfit:
                self.inject("conversation_status")
                media = self.encoding or ("acquire" if self.operation and
                    not self.quiet and os.getenv("QG_VOICE_OFF") != "1" else None)
                if self.media:
                    media = dict(id=self.media["id"], phase=self.feedback or "approved")
                if self.qa and media:
                    self.note("media_request", operation=self.operation, request=media)
                snapshot = self.workshop(
                    "workshop_state",
                    self.body(projection="c03_poll", operation=self.operation, media=media),
                )
                if "status" not in snapshot:
                    self.note("denied", result=snapshot)
                    if snapshot.get("rejected") == "stale_binding":
                        self.displaced = True
                    self.retire("unavailable")
                    return
                status = snapshot["status"]
                if self.qa:
                    self.note("ipc_return", item=snapshot["item"], validation=snapshot.get("validation"),
                              basis=status["basis_revision"], context=status["context_generation"],
                              media=(snapshot.get("media") if "id" in (snapshot.get("media") or {}) else None), revision=self.revision)
            else:
                status = self.ipc("conversation_status", **scope)
            if status["state"] != "active" or status["character_state"] != "active":
                self.retire("inactive")
                return
            epoch, _, perm, _ = status["basis_revision"]
            identity = dict(
                **scope,
                core_epoch=epoch,
                permission_version=perm,
                context_generation=status["context_generation"],
                conversation_version=status["version"],
                binding_generation=self.chat.generation,
            )
            if self.identity and identity != self.identity:
                self.retire("version")
                return
            if snapshot:
                item = snapshot["item"]
            else:
                if self.package and not self.activate(epoch):
                    return
                item = self.workshop("workshop_state", self.body())
            if "semantic_state" not in item:
                if self.denied != item:
                    self.note("denied", result=item)
                    self.denied = item
                if self.identity:
                    self.retire("unavailable")
                else:
                    self.operation = None
                return
            common = dict(
                **identity,
                revision=self.revision,
                surface_id=self.link.scope["surface_id"],
                generation=self.link.generation,
            )
            if not self.identity:
                self.denied = None
                self.identity = identity
                self.event = dict(
                    **common, state="bound", published=time.monotonic_ns()
                )
                self.note("authorized", **self.event, outfit_scope=self.outfit)
                if self.qa and self.outfit and not self.previous:
                    active = self.outfit["active"]
                    bad = dict(
                        active, ticket=dict(active["ticket"], selection_id="stale")
                    )
                    for name, probe in [
                        ("active_selection", dict(self.outfit, active=bad)),
                        ("renderer", dict(self.outfit, renderer_lease="old")),
                        (
                            "character",
                            dict(self.outfit, character_id=self.ids[2]["character_id"]),
                        ),
                    ]:
                        result = self.workshop(
                            "workshop_state", dict(self.body(), outfit_scope=probe)
                        )
                        self.note("negative", kind=name, result=result)
                        if result.get("rejected") != "stale_binding":
                            raise RuntimeError("unfenced workshop scope")
                    wrong = self.workshop(
                        "workshop_state", dict(self.body(), binding=self.ids[1])
                    )
                    self.note("negative", kind="conversation", result=wrong)
                    if wrong != {"semantic_state": "idle"}:
                        raise RuntimeError("unfenced conversation")
                if self.qa and self.previous:
                    for kind, body in [
                        ("window", self.previous),
                        ("lease", dict(self.previous, revision=self.revision)),
                        (
                            "command",
                            self.body(
                                **{k: self.previous[k] for k in KEYS}
                                | {"generation": self.link.generation}
                            ),
                        ),
                    ]:
                        result = self.workshop("workshop_validate", body)
                        self.note("negative", kind=kind, result=result)
                        assert not result.get("valid")
                return
            if (
                not self.operation
                or self.last
                and self.last[-1] in ("cancelled", "failed", "unknown")
            ):
                return
            if (
                item.get("operation") != self.operation
                or item.get("core_epoch") != epoch
                or item["generation"] != self.link.generation
            ):
                self.retire("superseded")
                return
            keys = self.body(**{k: item[k] for k in KEYS})
            if snapshot:
                # Delay delivery of a specific real sub-result in the QA domain.
                self.inject("get")
                turn = snapshot["turn"]
                self.inject("workshop_validate")
                validation = snapshot["validation"]
            else:
                turn = self.ipc("get", **scope, operation=self.operation)
                validation = self.workshop("workshop_validate", keys)
            state = turn["turn_state"]
            if (
                validation.get("valid") is not True
                or item["expires_at"] <= time.time() * 1000
            ):
                # A selection can legitimately change between get and validate.
                if (
                    self.last
                    and self.last[-1] == "completed"
                    or self.workshop("workshop_state", self.body()).get("operation")
                    != self.operation
                ):
                    self.retire("validation")
                return
            if (
                any(item.get(k) != v for k, v in scope.items())
                or turn.get("id") != self.operation
            ):
                self.retire("mismatched_projection")
                return
            self.expiry = item["expires_at"]
            grant = snapshot and snapshot.get("media")
            if grant and grant.get("waiting"):
                return
            if (state == "completed" and turn.get("response")
                    and (not self.intent or self.intent[:2] != (self.operation, self.revision))):
                key = (grant or {}).get("synthesis", {}).get("job")
                plan = Response(key, turn["response"], self.recent,
                                os.getenv("QG_OFFER") == "1" and bool(key))
                self.intent = (self.operation, self.revision, plan)
                self.note("intent", job=key, kind=plan.kind, basis=plan.basis,
                          variant=plan.variant, operation=self.operation)
            if grant and "synthesis" in grant:
                if self.collect(grant["synthesis"]):
                    return
                if self.intent:
                    self.intent[2].silent = True
                grant = None
            if self.encoding:
                if not grant or grant["id"]["file"] != self.encoding["job"] or grant["id"]["sha256"] != self.encoding.get("sha256"):
                    self.retire("generation_lost")
                    return
                self.encoding = None
            if self.media and not grant:
                self.source = None
                self.note("media_end", playback=self.media["id"]["playback"],
                          phase=self.feedback if self.feedback in ("ended", "failed", "expired") else "expired")
                if self.feedback == "failed" and self.intent:
                    plan = self.intent[2]
                    plan.age = 0.
                    plan.silent = True
            self.media = grant
            if self.qa:
                self.note("validated_refresh", revision=self.revision, operation=self.operation,
                          command=item["command_id"], grant=grant)
            signature = (item["command_id"], state)
            if signature == self.last:
                return
            if (
                self.qa
                and self.previous
                and self.previous["operation"] != self.operation
            ):
                result = self.workshop("workshop_validate", self.previous)
                self.note("negative", kind="old_request", result=result)
                assert not result.get("valid")
            if self.visual and self.visual["command_id"] != keys["command_id"]:
                self.terminal(
                    "interrupted"
                    if state in ("cancelling", "cancelled")
                    or self.visual["operation"] != self.operation
                    else "completed"
                )
            self.previous = keys
            self.last = signature
            audio = grant["id"]["file"] if grant else None
            self.smile = audio == 1 or bool(grant and grant["id"].get("smile"))
            self.event = {
                **common,
                **item,
                "state": state,
                "audio": audio,
                "grant": grant,
                "published": time.monotonic_ns(),
            }
            self.note("validated", **self.event)
        except ERRORS as exc:
            if str(exc) == "stale_binding":
                self.displaced = True
            self.note("lost", reason=type(exc).__name__)
            self.retire("lost")


class Interactive(Companion):
    controller = Dialogue

    def sample(self, msg):
        host = self.model.fixture
        queued = time.monotonic_ns()
        if "revoke" in msg.get("commands", []):
            with host.lock:
                return super().sample(msg)
        if (
            host.pending
            and getattr(self, "staged", None)
            and self.staged[0] == host.pending["selection_id"]
            and msg.get("ack") == self.staged[1]
        ):
            host.preview = self.staged[1]
            self.staged = None
        if host.qa and msg.get("fault"):
            point, delay, count = msg["fault"]
            if (
                point
                not in (
                    "conversation_status",
                    "workshop_receipt",
                    "workshop_state",
                    "get",
                    "chat_snapshot",
                    "workshop_validate",
                )
                or delay
                not in (100, 250, 450, 480, 490, 499, 500, 501, 510, 550, 1000, 3000)
                or count not in (1, 3)
                or host.fault
            ):
                raise ValueError("invalid QA plan")
            host.fault = (point, delay, count)
        if msg.get("barge"):
            with host.lock:
                if msg["barge"] == host.operation and host.can_interrupt():
                    host.note("barge", operation=host.operation, revision=host.revision)
                    host.last_stop = time.monotonic_ns()
                    host.release_media("interrupted")
                    host.operation = host.intent = None
                    host.pending_stop = True
                    msg = dict(msg, control="stop", audio=None)
        packet = msg.get("audio")
        current = host.media
        if packet and current and all(packet.get(k) == v for k, v in current["id"].items()):
            host.feedback = {
                "clock": "playing", "paused": "paused", "ended": "ended",
                "failed": "failed", "expired": "expired"
            }.get(packet.get("kind"))
        elif packet:
            msg = dict(msg, audio={"kind": "stale"})
        if msg.get("audio") and msg["audio"]["kind"] == "expired":
            msg = dict(msg, audio=dict(packet, kind="cancel"))
        valid, stop = host.project()
        polled = time.monotonic_ns()
        self.motion.observe(msg.get("ack"))
        b = self.binding
        event = host.projection
        if stop or not valid:
            release = self.motion.displayed if valid and stop else None
            host.attending = host.nod = False
            b.invalidate()
            if not valid:
                b.scope = None
            self.motion.cancel()
            if release:
                self.motion.origin, self.motion.since = release, None
            self.pending_receipt = None
        # Chat can retire media before its replacement projection is ready.
        # A late terminal packet then correctly fails the identity check above,
        # but the previous aperture must not survive the loss of its own grant.
        grant = host.media
        lost_playback = b.playback and (
            not grant or grant["id"]["playback"] != b.playback
        )
        if lost_playback or msg.get("control") == "stop":
            b.invalidate()
            if self.motion.speaking:
                self.motion.finish()
                if self.motion.override == "Smile":
                    self.ticket += 1
                    self.trigger(
                        "Neutral",
                        self.clock.generation,
                        self.ticket,
                        self.clock.generation,
                        self.ready(),
                    )
            self.pending_receipt = None
        if event and event["state"] != "bound" and event["operation"] != b.operation:
            if (
                b.scope
                and event["generation"] == b.generation
                and event["operation"] == host.operation
            ):
                b.invalidate()
                b.operation = host.operation
                b.stage = -1
                self.motion.takeover()
                self.pending_receipt = None
        if msg.get("control") == "stop":
            host.projection = None
        cue = msg.get("control")
        allowed = host.qa and valid and cue in ("greeting", "focus", "acknowledge")
        attention = valid and msg.get("attention") and not event and not b.playback and b.stage in (-1, 5)
        if not attention:
            self.typing_since = None
        elif getattr(self, "typing_since", None) is None:
            self.typing_since = msg["time"]
        if attention:
            self.focus_began = None
        elif msg.get("focused") and not getattr(self, "had_focus", False):
            self.focus_began = msg["time"]
        self.had_focus = msg.get("focused")
        orient = (self.had_focus and getattr(self, "focus_began", None) is not None
                  and msg["time"] - self.focus_began < 850)
        self.motion.pause_age = msg.get("pauseAge") or 0
        self.motion.drafting = bool(attention)
        self.motion.gentle = os.getenv("QG_ATTENTION") == "A"
        self.motion.watching = bool(valid and (attention or host.encoding or
            (orient and not b.playback) or self.motion.label() == "Attention"))
        if event or cue or not valid:
            host.attending = host.nod = False
        elif attention and msg["time"] - self.typing_since >= 520 and not host.attending and not self.motion.clip:
            cue, allowed, host.attending = "focus", True, True
        elif not attention and host.attending:
            if self.motion.label() == "ListenEnter":
                self.motion.takeover()
            elif self.motion.clip == "ListenEnter":
                self.ticket += 1
                self.trigger("ListenExit", self.clock.generation, self.ticket, self.clock.generation, self.ready())
            host.attending = False
        elif host.nod and not self.motion.clip:
            cue, allowed, host.nod = "acknowledge", True, False
        intent = host.intent
        plan = None
        if (valid and b.scope and not stop and cue != "stop" and intent
                and intent[:2] == (host.operation, host.revision)
                and b.operation == host.operation and not host.invalid.is_set()):
            candidate = intent[2]
            pending = host.encoding
            active = host.media
            if msg.get("attention") and candidate.variant == "offer":
                candidate.variant = "return"
                if self.motion.displayed:
                    self.motion.origin, self.motion.since = self.motion.displayed, None
            if candidate.silent and candidate.age < 1.45 and not b.playback and not attention:
                plan = candidate
            elif ((pending and pending["job"] == candidate.job)
                    or (active and active["id"]["file"] == candidate.job
                        and active["until_ns"] > time.monotonic_ns()
                        and (b.playback == active["id"]["playback"] or (event and event.get("grant")==active)))):
                plan = candidate
        if self.motion.response is not plan:
            if plan and self.motion.clip == "ThinkEnter":
                self.motion.takeover()
            elif not plan and valid and self.motion.displayed:
                self.motion.origin, self.motion.since = self.motion.displayed, None
            self.motion.response = plan
            self.motion.linger = bool(not plan and valid and host.feedback == "ended")
        data = super().sample(dict(msg, control=cue if allowed else None))
        if valid and host.can_interrupt():
            data["interruptible"] = host.operation
        data["preparing"] = bool(host.encoding or (plan and not plan.silent and plan.t < .08))
        if plan and host.qa:
            data["audit"]["intent"] = dict(job=plan.job, kind=plan.kind, basis=plan.basis,
                variant=plan.variant, elapsed=plan.t-plan.onset if plan.onset is not None else None, age=plan.age, energy=plan.energy, pause=plan.silence, position=plan.t,
                stage="text" if plan.silent else "speech" if plan.t else "prepare")
        if host.attending:
            data["audit"]["attention"] = True
        if (packet and packet.get("kind") == "ended" and (packet.get("file") == 3 or packet.get("nod"))
                and data["audit"].get("audio") == "close"):
            host.nod = True
        if valid and "channels" in data:
            self.motion.samples.append(
                ([data["generation"], data["sequence"]], data["channels"])
            )
            if self.motion.origin:
                data["audit"]["blendFrom"] = self.motion.origin[0]
        if host.qa:
            data["audit"]["timing"] = [queued, queued, polled, time.monotonic_ns()]
        data["authorized"] = valid and bool(b.scope) and not host.invalid.is_set()
        pending = host.pending
        if pending and not valid and not host.preview and "sequence" in data:
            # A neutral, invisible renderer preview. No command, speech or display scope.
            data["preview"] = True
            self.staged = (
                pending["selection_id"],
                [data["generation"], data["sequence"]],
            )
        data["pending"] = bool(pending)
        data["expiry"] = host.valid_until
        if data["authorized"]:
            data["deadline"] = host.deadline / 1e6
            grant = getattr(host, "projected_media", None)
            if grant and host.media and grant["id"]["playback"] == b.playback:
                data["media"] = grant
        if host.qa:
            data["audit"]["generating"] = bool(host.encoding)
            data["audit"]["acceptedOperation"] = host.operation
            data["audit"]["pauseAge"] = self.motion.pause_age
            data["faultPending"] = bool(host.fault)
            data["audit"]["revision"] = host.revision
        data["audit"].update(ticket=self.ticket, serial=self.motion.serial)
        return data
