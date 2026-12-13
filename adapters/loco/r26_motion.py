"""Explicit Motion leases, in seconds. Restricted Cubism curves use evenly spaced handles."""

from hashlib import sha256
from math import sin, pi
import json
from .r25_idle import Companion, ease

ART = "8e64023c584b1cdfbbf54a398eaee8bcb89429bbfff216154b7ba5caefbfd157"
CLIPS = {
    "WaveL": (
        "wave-L",
        "66e811cb3ce4f2773e903618e6ae060e24ec2d19fb4d77a23140310c5b1a95f6",
    ),
    "ListenEnter": (
        "listen-enter",
        "38115862cfa0afafc7bce22bfcf57fd3eaec8f7493f6ed6f9bbf55bd5d850d20",
    ),
    "ListenExit": (
        "listen-exit",
        "a1c4900f71cbf1c560b75a4436fe36320a9abd1bae040b1d16dec6edcd2b4f4c",
    ),
}
HOLD = 2.4


def checked(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("Unexpected E02 source " + path.name)
    return data


def library(root, files=CLIPS):
    clips = {}
    for name, (file, digest) in files.items():
        doc = json.loads(checked(root / (file + ".motion3.json"), digest))
        clips[name] = {curve["Id"]: curve["Segments"] for curve in doc["Curves"]}
    return clips


def sample(points, t):
    x, y = points[:2]
    i = 2
    while i < len(points):
        kind = points[i]
        if kind not in (0, 1):
            raise ValueError("Unsupported motion curve")
        end = i + 3 + 4 * kind
        a, b = points[end - 2 : end]
        if t <= a:
            v = max(0, (t - x) / (a - x))
            if not kind:
                return y + (b - y) * v
            return (
                y * (1 - v) ** 3
                + 3 * v * (1 - v) * ((1 - v) * points[i + 2] + v * points[i + 4])
                + v**3 * b
            )
        x, y, i = a, b, end
    return y


class Motion(Companion):
    holds = {"Listen": (1.42, HOLD, 1.10)}
    commands = ("acknowledge", *CLIPS)

    def __init__(self, clips):
        super().__init__()
        self.clips = clips
        self.clip = None
        self.exit_at = None

    def request_clip(self, name, generation, ticket, current, ready):
        if (
            type(generation) is not int
            or type(ticket) is not int
            or ticket <= self.latest
            or generation != current
        ):
            return "stale"
        if name.endswith("Exit") and (group := name[:-4]) in self.holds:
            self.latest = ticket
            if not ready:
                return "busy"
            if self.label() == name:
                return "duplicate"
            if self.label() not in (group + "Enter", group + "Hold"):
                return "busy"
            if self.exit_at is not None:
                return "duplicate"
            self.exit_at = max(self.holds[group][0], self.elapsed - self.start)
            return "exiting"
        reply = super().request(generation, ticket, current, ready)
        if reply == "accepted":
            self.clip = name
            self.exit_at = None
        return reply

    def cancel(self, stop=False):
        super().cancel(stop)
        self.clip = self.exit_at = None

    def advance(self, dt):
        if self.clip is None or self.clip == "acknowledge":
            done = super().advance(dt)
            if done:
                self.clip = None
            return done
        if dt < 0:
            raise ValueError("Nonmonotone motion clock")
        self.elapsed += dt
        limit = (
            3.06
            if self.clip == "WaveL"
            else self.exit_time() + self.holds[self.clip[:-5]][2]
        )
        if self.elapsed - self.start >= limit - 1e-9:
            self.cancel()
            return True
        return False

    def exit_time(self):
        return (
            self.exit_at
            if self.exit_at is not None
            else sum(self.holds[self.clip[:-5]][:2])
        )

    def label(self):
        if self.clip is None:
            return "Idle"
        if self.clip == "acknowledge":
            return "Acknowledge"
        if self.clip == "WaveL":
            return self.clip
        t = self.elapsed - self.start
        group = self.clip[:-5]
        if t + 1e-9 >= self.exit_time():
            return group + "Exit"
        return group + "Hold" if t + 1e-9 >= self.holds[group][0] else self.clip

    def pose(self):
        if self.clip in (None, "acknowledge"):
            return super().pose()
        # Continue the pre-command breath and blink through the attack.
        idle = Companion()
        idle.elapsed = self.elapsed
        t = self.elapsed - self.start
        values = {k: v * (1 - ease(t, 0, 0.38)) for k, v in idle.pose().items()}
        phase = self.label()
        if phase == "WaveL":
            arm = sample(self.clips[phase]["ParamArmL"], t)
            hand = sample(self.clips[phase]["ParamHandPose"], t)
            values.update(arm=arm, hand=hand)
            values["tilt"] -= 0.012 * arm
            values["tuft"] -= 2.2 * arm
        else:
            local = t - self.exit_time() if phase == "ListenExit" else t
            clip = self.clips["ListenEnter" if phase == "ListenHold" else phase]
            v = {k: sample(c, local) for k, c in clip.items()}
            gaze = v["ParamEyeBallX"]
            values["gaze"] += gaze * 4
            values["tilt"] += v["ParamAngleZ"] * pi / 180
            values["look"] = v["ParamAngleX"] / 4.4
            values["breath"] += v["ParamBodyAngleY"] * (
                1.42 - 0.74 * sin(2 * pi * t / 3.8)
            )
            values["tuft"] += v["ParamBodyAngleX"] * 2.7
        return values
