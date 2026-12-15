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
        "offer",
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
        if getattr(self, "response", None):
            self.response.apply(values)
        if not self.origin:
            return values
        _, prior = self.origin
        # A stalled producer can deliver its previous pose long after sampling.
        # Start the blend on the first replacement pose, not on that old tick.
        if self.since is None:
            self.since = self.elapsed
        dt = self.elapsed - self.since
        duration = .58 if prior.get("arm") else .46 if getattr(self, "linger", False) else self.duration
        if dt >= duration or dt < 0:
            self.origin = None
            return values
        u = ease(dt, 0, duration)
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


class Dialogue(Handoff):
    """Retime only the held gesture, keeping the audio and idle clocks intact."""
    response = None
    round_index = -1

    def cancel(self, stop=False):
        self.response = None
        super().cancel(stop)

    interest = 0.0
    gentle = False
    pause_age = 0
    watching = False
    drafting = False
    delay = 0
    tempo = 1

    def request_clip(self, name, *args):
        result = super().request_clip(name, *args)
        if result == "accepted" and name == "ThinkEnter":
            self.round_index = (self.round_index + 1) % 4
            # A pose already facing the user can stay there slightly longer.
            self.delay = (.32, .58, .41, .69)[self.round_index] + .09 * self.interest
            self.tempo = (1.12, .98, 1.22, 1.06)[self.round_index]
            self.start += self.delay
        return result

    def label(self):
        if self.clip == "ThinkEnter" and self.elapsed < self.start:
            return "Attention"
        return super().label()

    def advance(self, dt):
        if self.response:
            self.response.update(dt, self.position, self.aperture)
        target = 1.0 if self.watching else 0.0
        self.interest += (target - self.interest) * min(1, dt * 6)
        if self.clip == "ThinkEnter":
            phase = self.label()
            if phase in ("ThinkEnter", "ThinkExit"):
                speed = self.tempo if phase == "ThinkEnter" else 1.13 + .08 * self.round_index
                self.start -= dt * (speed - 1)
            elif phase == "ThinkHold" and self.exit_at is None:
                self.start += dt * .42
        elif self.clip == "ListenEnter" and self.drafting and self.label() == "ListenHold":
            self.start += dt
        return super().advance(dt)

    def pose(self):
        from math import sin
        from adapters.loco.r25_idle import pulse

        values = super().pose()
        label = self.label()
        if label in ("Idle", "Attention"):
            weight = self.interest
            if self.response:
                return values
            values["gaze"] += weight * (-.61 - values["gaze"])
            if not self.response:
                values["tilt"] -= .029 * weight
                values["nod"] += .17 * weight
        if self.clip == "ListenEnter":
            t = self.elapsed-self.start
            lean = pulse(t, .04, 1.08, self.exit_time(), self.exit_time()+.93)
            still = pulse(self.pause_age, 1.48, 1.94, 2.17, 2.73)
            depth = lean * (.66 if self.gentle else 1)
            values["tilt"] = values["tilt"]*(1-depth) - .073 * depth
            values["nod"] += (.67 + .027*sin(self.elapsed*1.85)) * depth
            values["blink"] = max(values["blink"], .22*depth)
            values["breath"] += (.33+.24*sin(self.elapsed*1.85))*depth
            values["gaze"] += depth * (-.28 + still*.59 - values["gaze"])
            values["look"] += depth * (-.55 - values.get("look",0))
            values["face"] = [a+depth*(b-a) for a,b in zip(
                values["face"], [.43,.36,.47,.36,.14])]
        elif self.clip == "ThinkEnter":
            t = self.elapsed-self.start
            turn = pulse(t, .18, 1.12, self.exit_time(), self.exit_time()+.84)
            values["tilt"] += turn*(.083-values["tilt"])
            values["nod"] -= .27*turn
            values["gaze"] += turn*(.94-values["gaze"]+.05*sin(self.elapsed*2))
            values["up"] += turn*(.66-values["up"])
        return values
