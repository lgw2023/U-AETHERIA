"""Optional development companion. One session binding across exclusive surface leases."""
import asyncio
from hashlib import file_digest, sha256
import importlib.util
import json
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

    async def _command(self, method, **keys):
        result = await super()._command(method, **keys)
        if method == "workshop_validate" and result == {"valid": True}:
            self.operation = keys["operation"]
        return result

    def reviewed_speech(self):
        # Match the committed speech identities used by text_authority.previous_delivery.
        # No draft, text, reasoning, local control or silent decision is read here.
        row = self.core.store.db.execute("""
            SELECT h.native_id FROM conversation_history h JOIN turns t USING(operation)
            WHERE h.operation=? AND h.source='core' AND h.kind='assistant' AND h.native_seq IS NULL
              AND h.native_session=t.session AND t.state='completed' AND t.session!='local-control'
        """, (self.operation,)).fetchone()
        return row and re.fullmatch(r"review-(?:intact|short)-[a-f0-9]{32}", row[0] or "")

    def present(self, packet):
        # Reviewed live turns suppress streaming deltas. Animate only a new,
        # verified delivery for the exact turn observed while listening.
        if not self.core.schema or not packet or packet["invite"] or self.operation != self.core.review_operation:
            self.listening = self.spoken = None
            return packet
        if packet["phase"] == "listening":
            self.spoken = None
            if self.core.active == self.operation:
                self.listening = self.operation
        elif packet["phase"] == "idle":
            now = now_ms()
            if self.listening == self.operation:
                self.listening = None
                if self.reviewed_speech():
                    self.spoken = self.operation
                    self.until = min(packet["expires_at"], now + 1200)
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
        if phase not in ("idle", "listening", "speaking") or style not in (None, "engaged", "settled", "fading"):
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
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


async def supervise(core, path):
    try:
        await asyncio.to_thread(load_config, path)
        await watch(core, path, adapter().follow)
    except Exception:
        # Neither child output, private paths nor user data belong in Host diagnostics.
        diagnostic("metal_preview_unavailable")
