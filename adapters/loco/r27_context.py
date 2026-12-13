"""R27 adds two held curves and one optional face owner to the R26 lease."""

from math import radians, sin, pi

from .r25_idle import Companion, ease, pulse
from .r26_motion import Motion, sample

THINK = {
    "ThinkEnter": (
        "think-enter",
        "9c8f60637d472de3b95dbec8f410fa55a299fa0945b15b22ba8778f5ffc21111",
    ),
    "ThinkExit": (
        "think-exit",
        "8c2a804632f2ef68ce520adb13da53404fb31814fc78659842ad5c488c4f5812",
    ),
}
# Brow height and form in character order. Mouth axes are signed local ink keys.
PRESETS = {
    "Smile": (0.14, 0.14, 0.20, 0.20, 1.0),
    "Focused": (-0.60, -0.51, -0.76, -0.69, -1.0),
    "Neutral": (0.0,) * 5,
}
# Idle intervals before ordinary lease clips, including a neutral presentation
# on every completion. The clock is advanced only by visible submissions.
CUES = (
    (0.85, "WaveL"),
    (0.82, "ListenEnter"),
    (0.45, "ThinkEnter"),
    (0.40, "acknowledge"),
)


class Context(Motion):
    holds = {**Motion.holds, "Think": (1.58, 2.80, 1.20)}
    commands = (*Motion.commands, *THINK, *PRESETS, "Sequence")

    def __init__(self, clips):
        super().__init__(clips)
        self.clear_context()

    def clear_context(self):
        self.cue = None
        self.override = None
        self.face_from = PRESETS["Neutral"]
        self.changed = 0.0

    def cancel(self, stop=False):
        super().cancel(stop)
        self.clear_context()

    def request_clip(self, name, generation, ticket, current, ready):
        if (
            type(ticket) is not int
            or type(generation) is not int
            or ticket <= self.latest
            or generation != current
        ):
            return "stale"
        if not ready:
            self.latest = ticket
            return "busy"
        if name in PRESETS:
            self.latest = ticket
            if self.override == name or (
                name == "Neutral" and self.override is None and not any(self.face())
            ):
                return "duplicate"
            self.enabled = True
            self.face_from = self.face(envelope=False)
            self.override = name
            self.changed = self.elapsed
            return "accepted"
        if name == "Sequence":
            self.latest = ticket
            if self.cue is not None or self.clip or any(self.face()):
                return "duplicate"
            self.enabled = True
            self.cue = 0
            self.wait_since = self.elapsed
            self.override = None
            return "accepted"
        if self.cue is not None and not name.endswith("Exit"):
            self.latest = ticket
            return "duplicate"
        return super().request_clip(name, generation, ticket, current, ready)

    def advance(self, dt):
        cue = self.cue
        done = super().advance(dt)
        if (
            not self.clip
            and self.override == "Neutral"
            and self.elapsed - self.changed >= 0.35
        ):
            self.override = None
        if done:
            self.clear_context()
            if cue is not None and cue + 1 < len(CUES):
                self.cue = cue + 1
                self.wait_since = self.elapsed
        elif cue is not None and not self.clip:
            wait, action = CUES[cue]
            if self.elapsed - self.wait_since >= wait - 1e-9:
                self.clip = action
                self.start = self.elapsed
                self.exit_at = None
        return done

    def think(self):
        exiting = self.label() == "ThinkExit"
        t = self.elapsed - self.start - (self.exit_time() if exiting else 0)
        return {
            key: sample(curve, t)
            for key, curve in self.clips[
                "ThinkExit" if exiting else "ThinkEnter"
            ].items()
        }

    def face(self, envelope=True):
        t = self.elapsed - self.start if self.clip else 0.0
        # Resolve a single expression target. The sampled think asymmetry is
        # retained even as the E07 brows settle into a more attentive pose.
        auto = PRESETS["Neutral"]
        remaining = 10.0
        if self.clip == "ThinkEnter":
            v = self.think()
            focus = 0.59 * pulse(
                t, 0.46, 1.54, self.exit_time(), self.exit_time() + 1.07
            )
            brow = [
                v["ParamBrow" + side + axis] for axis in ("Y", "Form") for side in "LR"
            ]
            auto = tuple(a + focus * b for a, b in zip([*brow, 0], PRESETS["Focused"]))
            remaining = self.exit_time() + 1.2 - t
        elif self.clip == "ListenEnter":
            amp = 0.47 * pulse(t, 0.13, 1.18, self.exit_time(), self.exit_time() + 0.95)
            auto = tuple(amp * x for x in PRESETS["Focused"])
            remaining = self.exit_time() + 1.1 - t
        elif self.clip == "WaveL":
            remaining = 3.06 - t
            if self.cue is not None:
                auto = tuple(x * ease(t, 0, 0.35) for x in PRESETS["Smile"])
        elif self.clip:
            remaining = 1.04 - t
        if self.override is not None:
            u = ease(self.elapsed - self.changed, 0, 0.35)
            auto = tuple(
                a * (1 - u) + b * u
                for a, b in zip(self.face_from, PRESETS[self.override])
            )
        return [v * ease(remaining, 0, 0.35) for v in auto] if envelope else auto

    def pose(self):
        if self.clip == "ThinkEnter":
            v = self.think()
            idle = Companion()
            idle.elapsed = self.elapsed
            values = idle.pose()
            t = self.elapsed - self.start
            end = self.exit_time() + 1.2
            settle = ease(end - t, 0, 0.43)
            rest = 1 - ease(t, 0, 0.48)
            hold = pulse(t, 1.58, 1.96, self.exit_time(), self.exit_time() + 0.30)
            values.update(
                tilt=values["tilt"] * rest + radians(v["ParamAngleZ"]),
                look=v["ParamAngleX"] / 4.4,
                gaze=values["gaze"] * rest
                + 4 * v["ParamEyeBallX"]
                + 0.24 * hold * sin(2 * pi * (t - 1.58) / 2.8),
                up=6 * v["ParamEyeBallY"],
                breath=values["breath"] * settle,
                blink=values["blink"] * settle,
                tuft=values["tuft"] * settle - 1.2 * v["ParamAngleZ"],
            )
        else:
            values = super().pose()
            if self.clip in ("WaveL", "ListenEnter"):
                idle = Companion()
                idle.elapsed = self.elapsed
                t = self.elapsed - self.start
                end = 3.06 if self.clip == "WaveL" else self.exit_time() + 1.1
                values["blink"] = idle.pose()["blink"] * ease(end - t, 0, 0.30)
        face = self.face()
        if self.clip is None or self.override == "Focused" or self.face_from[-1] < 0:
            # Explicit gaze owns only the idle viewing axis. During a held
            # action its recorded gaze takes precedence.
            handover = (
                1 if not self.clip else 1 - ease(self.elapsed - self.start, 0, 0.38)
            )
            focus = max(0, -face[-1]) * handover
            values["gaze"] = values["gaze"] * (1 - focus) - 0.96 * focus
        values["face"] = face
        return values
