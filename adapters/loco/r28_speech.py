"""Front speech is a clip on Context. No audio source owns a LOCO clock."""

from .r25_idle import Companion, ease
from .r27_context import Context, PRESETS, CUES

# Visible seconds, aperture, signed form. Authored keys, no audio analysis.
KEYS = (
    (0, 0, 0),
    (0.4, 0, 0),
    (0.75, 0.24, 0),
    (1.12, 0.58, 0.16),
    (1.48, 0.12, 0.1),
    (1.72, 0, 0),
    (2.1, 0.52, -1),
    (2.45, 0.81, -1),
    (2.84, 0.22, -0.64),
    (3.16, 0.56, 0.4),
    (3.53, 0.85, 0.92),
    (4.02, 0.2, 0.8),
    (4.3, 0, 0),
    (4.65, 0, 0),
)
PLANS = {
    "Dialogue": (*CUES[:3], (0.42, "Speech"), (0.36, "acknowledge")),
    "Interrupt": (
        (0.3, "ListenEnter"),
        (0.3, "ThinkEnter"),
        (0.27, "Speech"),
        (0.78, "Speech"),
    ),
}


def key_at(t):
    for a, b in zip(KEYS, KEYS[1:]):
        if t < b[0]:
            u = ease(t, a[0], b[0])
            return tuple(x + u * (y - x) for x, y in zip(a[1:], b[1:]))
    return (0, 0)


class Speech(Context):
    commands = (*Context.commands, "Speech", "Timeline", "Inspect", "EndSpeech", *PLANS)

    def __init__(self, clips):
        super().__init__(clips)
        self.serial = 0
        self.plan = None
        self.reset_lips()

    def reset_lips(self):
        self.position = self.aperture = self.form = 0.0
        self.finished = False
        self.cut = False
        self.tail = False

    def cancel(self, stop=False):
        super().cancel(stop)
        self.reset_lips()
        self.plan = None

    def begin(self, name):
        self.enabled = True
        self.clip = name
        self.start = self.elapsed
        self.exit_at = None
        self.reset_lips()
        self.serial += 1

    @property
    def speaking(self):
        return self.clip in ("Speech", "Timeline", "Inspect")

    def request_clip(self, name, generation, ticket, current, ready):
        if (
            type(ticket) != int
            or type(generation) != int
            or ticket <= self.latest
            or generation != current
        ):
            return "stale"
        if name in PRESETS or name in Context.commands:
            return super().request_clip(name, generation, ticket, current, ready)
        self.latest = ticket
        if not ready:
            return "busy"
        if name == "EndSpeech":
            if not self.speaking:
                return "busy"
            self.finish()
            self.plan = self.cue = None
            return "interrupted"
        if self.clip or self.cue is not None:
            return "duplicate"
        if name in PLANS:
            if any(self.face()) or self.override:
                return "busy"
            self.enabled = True
            self.plan = name
            self.cue = 0
            self.wait_since = self.elapsed
        else:
            self.begin(name)
        return "accepted"

    def receive(self, packet, current):
        if (
            self.clip not in ("Speech", "Inspect")
            or self.finished
            or packet.get("generation") != current
            or packet.get("serial") != self.serial
        ):
            return "stale"
        t, a, f = (packet[k] for k in ("time", "open", "form"))
        if not (self.position <= t <= 3600 and 0 <= a <= 1 and -1 <= f <= 1):
            return "invalid"
        self.position, self.aperture, self.form = t, a, f
        self.tail = packet.get("tail") is True
        self.cut = self.plan == "Interrupt" and self.cue == 2 and t >= 0.82
        self.finished = packet.get("done") is True or self.cut
        return "cut" if self.cut else "sampled"

    def finish(self):
        self.clip = self.start = None
        self.reset_lips()

    def advance(self, dt):
        if dt < 0:
            raise ValueError("Nonmonotone motion clock")
        plan, cue = self.plan, self.cue
        if self.speaking:
            self.elapsed += dt
            if self.clip == "Timeline":
                self.position = self.elapsed - self.start
                self.aperture, self.form = key_at(self.position)
                self.finished = self.position >= KEYS[-1][0]
            done = self.finished
            if done:
                self.finish()
        elif plan and self.clip is None:
            self.elapsed += dt
            wait, clip = PLANS[plan][cue]
            if self.elapsed - self.wait_since >= wait:
                self.begin(clip)
            return False
        elif plan:
            # Context owns all legacy clips. Advance its original sequence
            # only when the user selected the R27 plan.
            self.cue = None
            done = super().advance(dt)
            self.cue = cue
        else:
            return super().advance(dt)
        if done and plan:
            self.cue = self.plan = None
            if cue + 1 < len(PLANS[plan]):
                self.plan, self.cue = plan, cue + 1
                self.wait_since = self.elapsed
        return done

    def label(self):
        if not self.speaking:
            return super().label()
        if self.clip == "Inspect":
            return "Inspect"
        if self.position < 0.12:
            return "SpeakingEnter"
        if self.clip == "Timeline" and self.position > 4.25:
            return "SpeakingExit"
        if self.clip == "Speech" and getattr(self, "tail", False):
            return "SpeakingExit"
        return "SpeakingActive"

    def face(self, envelope=True):
        return super().face(envelope and not self.speaking)

    def pose(self):
        if not self.speaking:
            return super().pose()
        idle = Companion()
        idle.elapsed = self.elapsed
        v = idle.pose()
        face = self.face()
        # Only one aperture. Smile biases the signed shape, never adds a
        # second lip layer. At zero the R27 closed key is exact.
        form = self.form + 0.84 * max(0, face[4]) * (1 - abs(self.form))
        v.update(face=face, mouth=[self.aperture, form])
        return v
