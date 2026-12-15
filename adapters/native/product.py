"""One fresh local Host, one QuickChat and one Workshop surface per launch."""

import asyncio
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
from aetheria_m0.wire import ProtocolError
from assets import Catalog
from quick_chat import QuickChat
from workshop_link import WorkshopLink

from .companion import Companion

AUDIO = {
    "你好，今天过得怎么样？": 0,
    "我在听，你可以慢慢说。": 1,
    "原来是这样，我明白了。": 3,
    "嗯，我想一想。": 9,
}
KEYS = ("command_id", "core_epoch", "turn_id", "operation", "generation")
ERRORS = (OSError, EOFError, TimeoutError, ProtocolError)


class Product:
    def __init__(self, out, main, qa):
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
        self.link = self.chat = None
        # One outstanding authorization request, no speculative action queue.
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="scope")
        self.future = self.projection = None
        self.deadline = 0
        self.valid_until = None
        self.invalid = threading.Event()
        self.invalid.set()
        self.last_stop = 0
        self.smile = False

    def note(self, what, **data):
        self.records.put_nowait(dict(mono_ns=time.monotonic_ns(), wall=time.time(), event=what, **data))

    def write_records(self):
        while (row := self.records.get()) is not None:
            self.log.write(json.dumps(row) + "\n")

    def workshop(self, method, body):
        start = time.monotonic_ns()
        result = self.link.call(method, body)
        if self.qa:
            self.note("workshop", method=method, start=start)
        return result

    def ipc(self, method, **fields):
        start = time.monotonic_ns()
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
            self.note("host_exit", pid=self.proc.pid, code=self.proc.wait(timeout=12))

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
        try:
            self.worker.shutdown(wait=True)
            if self.chat:
                self.chat.close()
            if self.link:
                self.retire("exit")
                self.link.close()
        finally:
            self.stop()
            self.records.put(None)
            self.writer.join()
            self.log.close()

    def rebind(self, scope):
        # QuickChat.call waits for this worker while the caller holds the gate.
        self.retire("binding")
        self.link.rebind(scope)
        self.note("bind", binding=scope, binding_generation=self.chat.generation)

    def retire(self, why):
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
        self.identity = self.operation = self.last = None
        self.pending_stop = True

    def body(self, **fields):
        return dict(binding=self.chat.scope, revision=self.revision, **fields)

    def call(self, key, item):
        if key == "surface" and item.get("action") in ("hide", "revoke", "disconnect", "quit"):
            self.invalid.set()
        with self.lock:
            try:
                if key in (
                    "chat_bind",
                    "chat_choices",
                    "chat_snapshot",
                    "chat_submit",
                    "chat_cancel",
                    "conversation_reset_preview",
                    "conversation_reset_context",
                ):
                    result = self.chat.call(key, item)
                    if (
                        key == "chat_submit"
                        and result.get("submitted")
                        and not self.hidden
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
                if op in ("hide", "show"):
                    self.hidden = op == "hide"
                    if self.hidden:
                        self.retire(op)
                elif op == "stop":
                    self.last_stop = time.monotonic_ns()
                    self.operation = None
                elif op in ("revoke", "restore"):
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
                conn.sendall(struct.pack("!I", len(data)) + data)

    def receipt(self, keys):
        self.worker.submit(self.deliver, keys)
        return dict(stages=[])

    def deliver(self, keys):
        with self.lock:
            self.confirm(keys)

    def confirm(self, keys):
        if not self.identity or keys != self.previous:
            return dict(stages=[])
        result = self.workshop(
            "workshop_receipt",
            dict(keys, stages=["accepted", "started", "visual_committed"]),
        )
        self.note("receipt", result=result)
        return dict(stages=result.get("stages", []))

    def step(self, action):
        if action == "retire":
            self.retire("renderer")
            return dict(retired=True)
        return self.projection

    def refresh(self):
        with self.lock:
            start = time.monotonic_ns()
            self.poll()
            if self.identity and self.event and self.event["state"] == "bound":
                self.invalid.clear()
            stop, self.pending_stop = self.pending_stop, False
            return start, self.revision, self.event, self.expiry, stop

    def project(self):
        self.projection = None
        stop = False
        now = time.monotonic_ns()
        if self.future and self.future.done():
            start, revision, event, expiry, stop = self.future.result()
            self.future = None
            if revision == self.revision and not self.invalid.is_set():
                # Never extend an action across a failed or missing validation.
                if expiry or not self.operation or (self.last and self.last[-1] in ("cancelled","failed","unknown")):
                    self.deadline = start + 500_000_000
                    self.valid_until = expiry
                if event and (event["state"] == "bound" or (
                    start > self.last_stop and self.operation == event["operation"]
                )):
                    self.projection = event
        if self.future is None:
            self.future = self.worker.submit(self.refresh)
        valid = (not self.invalid.is_set() and now < self.deadline
                 and (not self.valid_until or self.valid_until > time.time()*1000)
                 and self.proc.poll() is None)
        if not valid:
            self.projection = None
            if not self.invalid.is_set() and self.deadline:
                self.invalid.set()
                self.worker.submit(self.expire)
            self.deadline = 0
        return valid, stop

    def expire(self):
        with self.lock:
            if self.invalid.is_set() and self.identity:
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
                self.note("authorized", **self.event)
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
            turn = self.ipc("get", **scope, operation=self.operation)
            state = turn["turn_state"]
            if (
                self.workshop("workshop_validate", keys).get("valid") is not True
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
            self.previous = keys
            self.last = signature
            audio = AUDIO.get(turn.get("response")) if state == "completed" else None
            self.smile = audio == 1
            self.event = {
                **common,
                **item,
                "state": state,
                "audio": audio,
                "published": time.monotonic_ns(),
            }
            self.note("validated", **self.event)
        except ERRORS as exc:
            self.note("lost", reason=type(exc).__name__)
            self.retire("lost")


class Interactive(Companion):
    def sample(self, msg):
        host = self.model.fixture
        queued = time.monotonic_ns()
        if "revoke" in msg.get("commands", []):
            with host.lock:
                return super().sample(msg)
        valid, stop = host.project()
        polled = time.monotonic_ns()
        b = self.binding
        event = host.projection
        if stop or not valid:
            b.invalidate()
            if not valid:
                b.scope = None
            self.motion.cancel()
            self.pending_receipt = None
        if msg.get("control") == "stop":
            b.invalidate()
            if self.motion.speaking:
                self.motion.finish()
                if self.motion.override == "Smile":
                    self.ticket += 1
                    self.trigger("Neutral",self.clock.generation,self.ticket,self.clock.generation,self.ready())
            self.pending_receipt = None
        if event and event["state"] != "bound" and event["operation"] != b.operation:
            if b.scope and event["generation"] == b.generation and event["operation"] == host.operation:
                b.invalidate()
                b.operation = host.operation
                b.stage = -1
                self.motion.cancel()
                self.pending_receipt = None
        data = super().sample(dict(msg, control=None))
        if host.qa:
            data["audit"]["timing"] = [queued,queued,polled,time.monotonic_ns()]
        data["authorized"] = valid and bool(b.scope) and not host.invalid.is_set()
        data["expiry"] = host.valid_until
        data["audit"].update(ticket=self.ticket, serial=self.motion.serial)
        return data
