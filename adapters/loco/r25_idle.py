"""Front-only Motion and Expression channels on the presenting LOCO lease."""

from math import cos, pi, sin
import numpy as np


def ease(t, a, b):
    u = min(1, max(0, (t - a) / (b - a)))
    return u * u * (3 - 2 * u)


def pulse(t, a, b, c, d):
    return ease(t, a, b) * (1 - ease(t, c, d))


class Companion:
    def __init__(self):
        self.enabled = True
        self.elapsed = 0
        self.start = None
        self.latest = -1

    def request(self, generation, ticket, current, front):
        if type(ticket) is not int or ticket <= self.latest or generation != current:
            return "stale"
        self.latest = ticket
        if not front:
            return "busy"
        if self.start is not None:
            return "duplicate"
        self.enabled = True
        self.start = self.elapsed
        return "accepted"

    def cancel(self, stop=False):
        self.start = None
        self.elapsed = 0
        self.enabled = not stop

    def advance(self, dt):
        if dt < 0:
            raise ValueError("Nonmonotone motion clock")
        if not self.enabled:
            return False
        self.elapsed += dt
        if self.start is not None and self.elapsed - self.start >= 1.04:
            self.start = None
            self.elapsed = 0
            return True
        return False

    def pose(self):
        t = self.elapsed
        # Sparse, reproducible paired blinks. The idle clock blends out
        # during a nod, including any blink already in progress.
        a = t - self.start if self.start is not None else -1.0
        rest = 1 - ease(a, 0, 0.16)
        blink = max(
            pulse(t % 14, b, b + 0.078, b + 0.117, b + 0.236)
            for b in (2.15, 6.84, 10.37)
        )
        breath = 0.5 - 0.5 * cos(2 * pi * t / 4.65)
        gaze = pulse(t % 14, 0.55, 0.83, 1.51, 1.86) - 0.82 * pulse(
            t % 14, 4.11, 4.37, 5.06, 5.5
        )
        nod = (
            pulse(a, 0.11, 0.39, 0.49, 0.91)
            - 0.075 * pulse(a, 0, 0.10, 0.11, 0.23)
            - 0.034 * pulse(a, 0.78, 0.91, 0.92, 1.04)
        )
        lag = pulse(a, 0.21, 0.47, 0.57, 0.98) - nod
        return dict(
            breath=breath * rest,
            blink=blink * rest + pulse(a, 0.22, 0.309, 0.354, 0.515),
            gaze=gaze * rest,
            tilt=0.006 * sin(2 * pi * t / 6.4) * rest,
            nod=nod,
            tuft=1.55 * sin(2 * pi * t / 3.4) * rest + 6 * lag,
        )


def apply(frame, values):
    """Rotate about the neck in depth, attenuate at the seam, lock the soles."""
    for layer in frame["layers"]:
        name = layer["id"]
        if name not in ("head", "torso", "forelock"):
            continue
        base = layer["base"]
        xy = np.asarray(base["xy"]).copy()
        x, y = (xy - frame["shift"]).T
        breath = values["breath"]
        lift = -1.85 * breath * np.clip((540 - y) / 110, 0, 1)
        if name == "torso":
            xy[:, 1] += lift
        else:
            # A shallow dome has more depth at the eyes than at the
            # silhouette. Project pitch there, never scale the body.
            phi = 0.091 * values["nod"]
            depth = 40 + 92 * np.maximum(
                0, 1 - ((x - 282) / 230) ** 2 - ((y - 287) / 198) ** 2
            )
            seat = np.clip((428 - y) / 62, 0, 1)
            roll = values["tilt"]
            xy[:, 0] += (416 - y) * roll * seat
            xy[:, 1] += lift + seat * (
                (x - 282) * roll + (y - 412) * (cos(phi) - 1) + depth * sin(phi)
            )
            if name == "forelock":
                xy[:, 0] += values["tuft"] * np.clip((137 - y) / 74, 0, 1) ** 2
            else:
                base["expression"] = [values["blink"], values["gaze"]]
        base["xy"] = xy
