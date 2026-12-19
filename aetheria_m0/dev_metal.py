"""Optional development companion. One session binding across exclusive surface leases."""
import asyncio
from hashlib import file_digest, sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat

from .avatar_signal import AvatarProjection
from .core import diagnostic
from .proactive import metal_surface
from .identity import Rejected, now_ms


def load_config(path):
    """Pin the executable, adjacent shader and private package as a single build."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077
                or info.st_size > 8192):
            raise ValueError("private configuration required")
        data = json.load(stream)
    if set(data) != {"binary", "package", "sha256"}:
        raise ValueError("invalid configuration")
    binary, package = Path(data["binary"]), Path(data["package"])
    files = {"binary": binary, "shader": binary.with_name("Audit.metal"), "package": package}
    for key, source in files.items():
        info = source.lstat()
        if (not source.is_absolute() or not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or info.st_size > 96 * 1024 * 1024):
            raise ValueError("invalid preview file")
        with source.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != data["sha256"][key]:
                raise ValueError("preview changed")
    if not os.access(binary, os.X_OK):
        raise ValueError("missing executable")
    return binary, package


def adapter():
    # Use only the module in this checkout. Never add user paths to sys.path.
    path = Path(__file__).resolve().parents[1] / "spikes/avatar-studio/adapters/metal/metal_preview.py"
    spec = importlib.util.spec_from_file_location("metal_preview", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def binding(core):
    policy = core.proactive
    p = policy.presence
    # "available" is the invitation gate. Quick Chat may be open while it is false.
    if p and policy.monotonic() < p.lease_until:
        active, stamp, _ = policy.target(p.scope)
        if active and stamp == p.stamp:
            return p.scope, p.surface[6:] if metal_surface(p.surface) else p.surface, stamp
    return None


class BindingChanged(Exception):
    pass


def panels_live(token, digest, renderer):
    """Read the revocable AppKit draw witness inside the settlement transaction.

    The name is unique to this paired launch and audited frame. The upper
    word is the bubble process, the lower word its last visible draw lease.
    """
    import ctypes
    native = ctypes.CDLL(None)
    handle, state = ctypes.c_int(), ctypes.c_uint64()
    name = f"org.uaetheria.dev.{token}.draw.{digest}".encode()
    if native.notify_register_check(name, ctypes.byref(handle)):
        return False
    try:
        if native.notify_get_state(handle, ctypes.byref(state)):
            return False
        pid = state.value >> 32
        if pid <= 1 or renderer <= 1 or (now_ms() - state.value) % 2**32 > 150:
            return False
        if os.getenv("AETHERIA_DESKTOP_PID") and pid != renderer:
            return False
        os.kill(pid, 0)
        os.kill(renderer, 0)
        return True
    except OSError:
        return False
    finally:
        native.notify_cancel(handle)


class DesktopReceipt:
    """One in-memory rendezvous per child. Only the pinned pipe can supply a frame."""
    def __init__(self, projection):
        self.projection = projection
        self.policy = projection.core.proactive
        self.surface = "metal-" + projection.key[1]
        self.window = self.anchor = self.frame = self.event = self.visual = None
        self.until = self.commit_until = self.started = 0
        self.sent = {}
        self.fresh = None
        self.idle = False

    @property
    def pending(self):
        return self.event and self.policy.monotonic() - self.started < 2

    def available(self, presence):
        return (self.idle and self.policy.monotonic() < self.until and presence.surface == self.surface
                and (presence.scope, presence.stamp) == (self.projection.scope, self.projection.key[2]))

    def invalidate(self):
        self.idle = False
        if self.event:
            # Suppress before a later heartbeat can make the gate live again.
            p = self.policy
            with p.db:
                event = p.open_event()
                if event and event["event_id"] == self.event:
                    p.reconcile(p.clock(), p.monotonic())
        self.reset()

    def reset(self):
        self.frame = self.visual = self.event = None
        self.sent.clear()
        self.commit_until = 0
        if self.fresh:
            self.fresh.set()

    def validate(self, event):
        if self.event != event["event_id"]:
            self.reset()
            self.event = event["event_id"]
            self.started = self.policy.monotonic()

    def current(self):
        p = self.policy
        if not self.event or not p.presence or not self.available(p.presence):
            return None
        now, mono = p.clock(), p.monotonic()
        with p.db:
            event = p.reconcile(now, mono, p.clock_changed(now, mono))
        if event and event["event_id"] == self.event and event["status"] in ("claimed", "displayed"):
            return event
        return None

    def sending(self, packet):
        self.challenge = self.fresh
        if self.event and packet and packet["invite"] == {"event_id": self.event}:
            if not self.frame:
                self.sent[packet["sequence"]] = packet["expires_at"]
        elif self.event:
            self.invalidate()

    def observe(self, packet, state):
        # This is the reply to the just-sent snapshot. A frame in it must
        # refer to a previous accepted snapshot, never to the reply counter.
        now = now_ms()
        window = state.get("window")
        anchor = state.get("anchor")
        if not (state.get("acceptedSequence") == (packet["sequence"] if packet else 0)
                and state.get("desktop") is True and state.get("visible") is True
                and state.get("gesture") == "idle" and state.get("phase") == "idle"
                and state.get("binding") == self.projection.binding
                and type(window) is int and window > 0 and self.window in (None, window)
                and isinstance(anchor, list) and len(anchor) == 5
                and all(type(x) in (float, int) and math.isfinite(x) for x in anchor)
                and min(anchor[2:]) > 0 and abs(now-state["wall"]) < 300
                and (not packet or (state["accepted"] is True and packet["phase"] == "idle"
                                    and packet["expires_at"] > now))):
            self.invalidate()
            return
        if self.frame and anchor != self.anchor:
            self.invalidate()
            return
        self.window, self.anchor = window, anchor
        self.pid = state["pid"]
        self.until = self.policy.monotonic() + .65
        self.idle = True
        if not self.event:
            return
        frame = state.get("proof")
        if not frame and not self.frame and self.pending:
            return
        if not frame or (self.frame and self.frame != frame):
            self.invalidate()
            return
        if not self.frame:
            source = frame.get("source")
            time = frame.get("presentedTime")
            if not (packet and packet["invite"] == {"event_id": self.event}
                    and all(type(frame.get(k)) is int for k in
                            ("window", "generation", "sequence", "frame", "drawable"))
                    and type(time) in (int, float) and type(frame.get("pulse")) in (int, float)
                    and frame.get("event") == self.event and frame.get("window") == window
                    and frame.get("generation") == self.projection.generation
                    and frame.get("sequence") in self.sent and frame["sequence"] < packet["sequence"]
                    and self.sent[frame["sequence"]] > now
                    and 0 < frame["frame"] <= state["frames"] and frame["drawable"] >= 0
                    and 0 < frame["pulse"] <= 1 and abs(now-frame["wall"]) < 500
                    and re.fullmatch("[a-f0-9]{64}", frame["pixels"])
                    and ((source == "presented" and math.isfinite(time) and time > 0)
                         or (source == "redraw" and time == 0 and frame.get("drawn") is True))):
                self.invalidate()
                return
            self.frame = frame
            identity = [self.projection.binding, self.surface, frame]
            digest = sha256(json.dumps(identity, sort_keys=True, allow_nan=False).encode()).hexdigest()
            self.visual = dict(resource="metal/invite-" + source, fallback=False, digest=digest)
        if self.fresh and self.challenge is self.fresh:
            self.fresh.set()

    def bubble(self, event):
        if self.visual and event["event_id"] == self.event:
            return dict(desktop=dict(anchor=self.anchor, visual=self.visual, window=self.window,
                                     generation=self.projection.generation, pid=self.pid))
        return {}

    async def fence(self, request):
        if (not self.visual or self.fresh or request.get("event_id") != self.event
                or self.visual != request.get("visual")):
            raise Rejected("stale_presentation")
        self.commit_until = 0
        self.challenge = None
        self.fresh = asyncio.Event()
        anchor = self.anchor
        try:
            await asyncio.wait_for(self.fresh.wait(), .25)
            if self.visual != request["visual"] or anchor != self.anchor:
                raise Rejected("stale_presentation")
            self.commit_until = self.policy.monotonic() + .08
        except TimeoutError:
            raise Rejected("stale_presentation") from None
        finally:
            self.fresh = None

    def confirmed(self, event, visual):
        valid = (event["event_id"] == self.event and visual == self.visual
                 and self.policy.monotonic() < self.commit_until and self.pending)
        self.commit_until = 0
        return valid and panels_live(self.projection.desktop, visual["digest"], self.pid)


class BoundProjection(AvatarProjection):
    def __init__(self, core, key, generation, surface):
        scope, companion, _ = key
        super().__init__(core, scope, generation, companion_surface=companion)
        self.key = key
        # Only this opt-in dev projection can request the desktop window.
        token = os.environ.get("AETHERIA_DEV_METAL_DESKTOP", "")
        self.desktop = token if re.fullmatch("[0-9a-f]{32}", token) else None
        # Reuse one independent slot across generations, never the pet's slot.
        self.surface = surface
        self.operation = self.listening = self.spoken = None
        self.until = 0

    receipt = None

    def claimed_invitation(self):
        if self.receipt:
            return self.receipt.current()

    async def _command(self, method, **keys):
        result = await super()._command(method, **keys)
        if method == "workshop_validate" and result == {"valid": True}:
            self.operation = keys["operation"]
        return result

    def reviewed_speech_ms(self):
        # Recognize committed speech identities, including historical delivery receipts.
        # No draft, text, reasoning, local control or silent decision is read here.
        row = self.core.store.db.execute("""
            SELECT h.native_id, length(h.content) FROM conversation_history h JOIN turns t USING(operation)
            WHERE h.operation=? AND h.source='core' AND h.kind='assistant' AND h.native_seq IS NULL
              AND h.native_session=t.session AND t.state='completed' AND t.session!='local-control'
        """, (self.operation,)).fetchone()
        if not row or not row[1] or not re.fullmatch(r"review-(?:intact|short)-[a-f0-9]{32}", row[0] or ""):
            return 0
        # Only the committed character count is used locally. Leave room for
        # one idle poll without stretching the workshop delivery lease.
        return min(1900, 600 + 40 * row[1])

    def present(self, packet):
        # Reviewed live turns suppress streaming deltas. Animate only a new,
        # verified delivery for the exact turn observed while listening.
        # Natural chat has no review operation after retirement of grounded
        # replies. Pass its already validated packet through unchanged.
        review = getattr(self.core, "review_operation", None)
        if not review or not self.core.schema or not packet or packet["invite"] or self.operation != review:
            self.listening = self.spoken = None
            return packet
        if packet["phase"] in ("listening", "thinking"):
            self.spoken = None
            if self.core.active == self.operation:
                self.listening = self.operation
        elif packet["phase"] == "idle":
            now = now_ms()
            if self.listening == self.operation:
                self.listening = None
                if duration := self.reviewed_speech_ms():
                    self.spoken = self.operation
                    self.until = min(packet["expires_at"], now + duration)
            # Leave one poll for the idle snapshot before the hard deadline.
            if self.spoken == self.operation and self.until > now + 300:
                return dict(packet, phase="speaking", expires_at=min(packet["expires_at"], self.until))
        else:
            self.listening = self.spoken = None
        return packet

    async def snapshot(self):
        if binding(self.core) != self.key:
            raise BindingChanged
        try:
            packet = await super().snapshot()
        except Rejected:
            if binding(self.core) != self.key:
                raise BindingChanged from None
            raise
        # Validation can yield to a concurrent switch or permission change.
        if binding(self.core) != self.key:
            raise BindingChanged
        return self.present(packet)


class Transitions:
    """Report only acknowledged, closed-set states. Never echo child data."""
    previous = None

    def __call__(self, state):
        phase = state.get("phase")
        style = state.get("style")
        if phase not in ("idle", "listening", "thinking", "speaking") or style not in (None, "engaged", "settled", "fading"):
            return
        current = (phase, style, bool(state.get("displayed")), bool(state.get("pulsing")))
        if current != self.previous:
            self.previous = current
            diagnostic("metal_preview_" + (phase if current[2] else "unbound") +
                       ("_" + style if style else "") + ("_invite" if current[3] else ""))


async def watch(core, path, follow):
    surface = sha256(os.urandom(32)).hexdigest()
    generation = 0
    while True:
        while not (key := binding(core)):
            await asyncio.sleep(.25)
        files = await asyncio.to_thread(load_config, path)
        if binding(core) != key:
            continue
        generation += 1
        projection = BoundProjection(core, key, generation, surface)
        if projection.desktop:
            projection.companion_surface = None
            projection.receipt = core.proactive.desktop = DesktopReceipt(projection)
        task = asyncio.create_task(follow(projection, *files, observe=Transitions()))
        try:
            while binding(core) == key:
                done, _ = await asyncio.wait({task}, timeout=.25)
                if done:
                    task.result()
                    return  # A manual close ends the preview for this Core.
        except BindingChanged:
            pass
        finally:
            if projection.receipt:
                core.proactive.desktop = None
                projection.receipt.invalidate()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def supervise(core, path):
    try:
        await asyncio.to_thread(load_config, path)
        await watch(core, path, adapter().follow)
    except Exception:
        # Neither child output, private paths nor user data belong in Host diagnostics.
        diagnostic("metal_preview_unavailable")
