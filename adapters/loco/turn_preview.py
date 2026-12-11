"""Bind Studio turn state to a guarded visible frame submission."""

from dataclasses import dataclass
from threading import RLock

import numpy as np

from .turn_control import Presentation


@dataclass(frozen=True)
class DrawnFrame:
    presentation: Presentation
    pixels: np.ndarray | None
    diagnostics: dict | None


class TurnPreview:
    """The sink commits pixels; the session receives a receipt after that commit."""

    def __init__(self, session, body, sink):
        self.session = session
        self.body = body
        self.sink = sink
        self.stage = session.walk.stage
        self.lock = RLock()
        self.revoked = False

    def command(self, action, now, **request):
        with self.lock:
            if self.revoked:
                return False
            if action in ("safety-stop", "policy-revoked"):
                self.revoked = True
                self.session.retire(now)
                self.sink.clear()
            else:
                self.session.command(action, now, **request)
                if action == "hide":
                    self.sink.clear()
            return True

    def issue(self, now):
        with self.lock:
            return None if self.revoked else self.session.issue(now)

    def draw(self, packet):
        pose = packet.turn or packet.neutral
        if pose is None:
            return DrawnFrame(packet, None, None)
        origin = np.asarray(self.stage.project(packet.root_world))
        pixels, diagnostics = self.body.draw(
            pose.yaw,
            origin,
            self.stage.body_height_px,
            feet=pose.feet,
            root_depth=packet.root_world[0],
        )
        return DrawnFrame(packet, pixels, diagnostics)

    def publish(self, frame):
        packet = frame.presentation
        with self.lock:
            if self.session.in_flight is not packet:
                return False
            if (
                self.revoked
                or self.session.hidden
                or packet.generation != self.session.generation
            ):
                return self.session.submit(packet, drawn=False)
            try:
                shown = self.sink.commit(frame)
            except Exception:
                self.session.submit(packet, drawn=False)
                raise
            return self.session.submit(packet, drawn=bool(shown))
