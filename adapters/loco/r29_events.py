"""Small replacement fence for validated Workshop projections. No animation clock."""

from math import isfinite

STAGES = {
    "queued": 0,
    "dispatching": 1,
    "running": 2,
    "cancelling": 4,
    "completed": 5,
    "cancelled": 5,
    "failed": 5,
    "unknown": 5,
}


class Binding:
    """One Core surface. A new request uses a fresh presentation generation."""

    def __init__(self):
        self.scope = None
        self.generation = self.published = -1
        self.operation = self.playback = None
        self.stage = -1
        self.hidden = False
        self.position = -1

    def invalidate(self):
        self.stage = 5
        self.playback = None

    def accept(self, event):
        scope = tuple(
            event.get(k) for k in ("character_id", "conversation_id", "surface_id")
        )
        gen, at = event.get("generation"), event.get("published")
        if (
            not all(isinstance(s, str) and s for s in scope)
            or type(gen) is not int
            or gen <= 0
            or type(at) is not int
            or at <= self.published
            or gen < self.generation
        ):
            return "stale"
        state = event.get("state")
        if state == "bound":
            if gen <= self.generation:
                return "stale"
            self.scope, self.generation, self.published = scope, gen, at
            self.stage, self.operation, self.playback = -1, None, None
            return "bind"
        op = event.get("operation")
        if (
            scope != self.scope
            or not isinstance(op, str)
            or not op
            or not isinstance(state, str)
            or state not in STAGES
        ):
            return "stale"
        stage = STAGES[state]
        if state == "running" and event.get("semantic_state") == "speaking":
            stage = 3  # text delta only
        if gen == self.generation:
            if (
                op != self.operation
                or stage <= self.stage
                or (self.stage == 4 and state == "completed")
            ):
                return "stale"
        elif state not in ("queued", "dispatching", "running") or op == self.operation:
            return "stale"
        self.stage, self.operation, self.generation, self.published = stage, op, gen, at
        self.playback = None
        if self.hidden:
            self.invalidate()
            return "suppressed"
        if stage == 0:
            return "attention"
        if stage in (1, 2):
            return "wait"
        if stage == 3:
            return "text"
        if state == "completed" and event.get("audio") is not None:
            self.playback = f"{gen}/{op}"
            self.position = -1
            return "prepare"
        return "settle"

    def audio(self, packet):
        if (
            self.hidden
            or not self.playback
            or packet.get("playback") != self.playback
            or packet.get("operation") != self.operation
            or type(packet.get("generation")) is not int
            or packet["generation"] != self.generation
        ):
            return "stale"
        kind = packet.get("kind")
        if kind in ("failed", "ended", "cancel"):
            self.invalidate()
            return "close"
        t, a = packet.get("time"), packet.get("open")
        if (
            kind != "clock"
            or not all(type(v) in (float, int) and isfinite(v) for v in (t, a))
            or not self.position < t <= 3600
            or t <= 0
            or not 0 <= a <= 1
        ):
            return "stale"
        first = self.position < 0
        self.position = t
        return "start" if first else "sample"
