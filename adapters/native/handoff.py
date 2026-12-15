"""Visible-time expression release inside the existing R28 speech controller."""

from collections import deque
from adapters.loco.r25_idle import ease
from adapters.loco.r28_speech import Speech


class Handoff(Speech):
    # The mouth packet, ticket clock, feet and root never enter this blend.
    duration = 0.24
    axes = (
        "gaze",
        "up",
        "look",
        "blink",
        "breath",
        "tilt",
        "nod",
        "tuft",
        "arm",
        "hand",
    )

    def __init__(self, clips):
        super().__init__(clips)
        self.samples = deque(maxlen=4)
        self.displayed = self.origin = None

    def observe(self, ack):
        for key, values in self.samples:
            if key == ack:
                self.displayed = (key, values)
                break

    def cancel(self, stop=False):
        super().cancel(stop)
        self.samples.clear()
        self.displayed = self.origin = None

    def takeover(self):
        # Ordinary replacement only. Revocation, direction and hide use cancel.
        self.origin = self.displayed
        self.since = None
        elapsed = self.elapsed
        super().cancel()
        self.elapsed = elapsed

    def pose(self):
        values = super().pose()
        if not self.origin:
            return values
        _, prior = self.origin
        # A stalled producer can deliver its previous pose long after sampling.
        # Start the blend on the first replacement pose, not on that old tick.
        if self.since is None:
            self.since = self.elapsed
        dt = self.elapsed - self.since
        if dt >= self.duration or dt < 0:
            self.origin = None
            return values
        u = ease(dt, 0, self.duration)
        values["face"] = [
            a + u * (b - a) for a, b in zip(prior["face"], values["face"])
        ]
        for name in self.axes:
            if name in prior or name in values:
                a = prior.get(name, 0)
                values[name] = a + u * (values.get(name, 0) - a)
        if "mouth" in values:
            values["mouth"][1] = self.form + 0.84 * max(0, values["face"][4]) * (
                1 - abs(self.form)
            )
        return values
