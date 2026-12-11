"""Presentation-driven turn scheduling on the Studio walking plan and clock."""
from dataclasses import dataclass
from fractions import Fraction

from loco2.plan import seconds

from .turn import TurnPlan, TurnPose


@dataclass(frozen=True)
class DirectionRequest:
    id: int
    target: str


@dataclass(frozen=True)
class Presentation:
    generation: int
    sequence: int
    facing: str
    root_world: tuple
    walk: object | None
    turn: TurnPose | None
    neutral: TurnPose | None
    request: int | None
    paused: bool
    events: tuple


class TurnSession:
    """A renderer explicitly opts in to routes it can present continuously.

    Acknowledgement means pixels were committed. One packet is in flight.
    Retired tickets cannot release or acknowledge a newer packet.
    """
    def __init__(self, walk, walk_views, profile, routes):
        self.walk = walk
        self.walk_views = walk_views
        self.profile = profile
        self.routes = frozenset(routes)
        self.facing = walk.facing
        self.now = seconds(walk.now)
        self.generation = self.sequence = 0
        self.elapsed = Fraction()
        self.active = self.pending = self.plan = self.in_flight = self.parked_pose = None
        self.events = []
        self.neutral_presented = self.presented_turn = False
        self.hidden = self.paused = self.play_queued = False
        self.latest_request = -1

    def _invalidate(self):
        self.generation += 1
        self.neutral_presented = False

    def _record(self, status, request):
        if request is not None:
            self.events.append(dict(status=status, request=request.id, target=request.target,
                                    time=float(self.now), generation=self.generation))

    def _advance(self, now):
        now = seconds(now)
        if now < self.now:
            raise ValueError("Turn clock moved backwards")
        if self.plan and not (self.paused or self.hidden):
            self.elapsed = min(self.plan.duration, self.elapsed + (now-self.now))
        self.walk.advance(now)
        self.now = now

    def _brake(self):
        if self.walk.stop(self.now):
            if self.hidden or self.paused:
                self.walk.pause(self.now)
            self._invalidate()

    def command(self, action, now, *, target=None, request=None):
        self._advance(now)
        if action == "face":
            if type(request) is not int or request <= self.latest_request:
                raise ValueError("Expected a fresh direction request ID")
            self.latest_request = request
            source = self.active.target if self.active else self.facing
            intent = DirectionRequest(request, target)
            if target != source and (source, target) not in self.routes:
                self._record("unsupported", intent)
                return
            self._record("retired", self.pending)
            self.pending = None
            if target == source:
                self._record("current-direction", intent)
                return
            self.pending = intent
            self._brake()
            self._record("accepted", intent)
        elif action == "stop":
            self._record("retired", self.pending)
            self.pending = None
            self.play_queued = False
            self._brake()
        elif action == "play":
            # A request for a direction with an approved walking plan can queue
            # playback through a turn. The front neutral has no D36 walk here.
            target = self.pending or self.active
            if (target.target if target else self.facing) in self.walk_views:
                self.play_queued = True
        elif action in ("pause", "resume", "hide", "show"):
            previous = self.hidden, self.paused
            was_held = self.hidden or self.paused
            if action in ("pause", "resume"):
                self.paused = action == "pause"
            else:
                self.hidden = action == "hide"
            held = self.hidden or self.paused
            if held != was_held:
                getattr(self.walk, "pause" if held else "resume")(self.now)
            if previous != (self.hidden, self.paused):
                self._invalidate()
        else:
            raise ValueError(f"Unknown turn action: {action}")

    def retire(self, now):
        """Withdraw an appearance lease immediately; callers create a new lease."""
        self._advance(now)
        self._record("interrupted", self.active)
        self._record("retired", self.active)
        self._record("retired", self.pending)
        self.active = self.pending = self.plan = self.parked_pose = None
        self.play_queued = False
        self.hidden = True
        self.walk.pause(self.now)
        self._invalidate()

    def issue(self, now):
        self._advance(now)
        if self.hidden or self.in_flight is not None:
            return None
        walk_pose = self.walk.snapshot()
        if self.plan is None and walk_pose.status == "Idle" and self.neutral_presented and not self.paused:
            if self.pending:
                intent = self.pending
                plan = TurnPlan(self.profile, self.facing, intent.target, walk_pose.root_world, self.walk.stage)
                self.active, self.pending, self.plan = intent, None, plan
                self.elapsed, self.presented_turn = Fraction(), False
                self._invalidate()
                self._record("started", intent)
            elif self.play_queued:
                self.play_queued = False
                if self.facing in self.walk_views:
                    if self.walk.facing != self.facing:
                        self.walk.reorient(*self.walk_views[self.facing], self.now)
                    if self.walk.play(self.now):
                        self._invalidate()
                    walk_pose = self.walk.snapshot()
        self.sequence += 1
        turn_pose = self.plan.sample(self.elapsed) if self.plan else None
        show_walk = turn_pose is None and self.walk.facing == self.facing
        neutral = self.parked_pose if turn_pose is None and not show_walk else None
        packet = Presentation(self.generation, self.sequence, self.facing, walk_pose.root_world,
                              walk_pose if show_walk else None, turn_pose, neutral,
                              self.active.id if self.active else None, self.paused, tuple(self.events))
        self.in_flight = packet
        self.events.clear()
        return packet

    def submit(self, packet, *, drawn):
        if self.in_flight is not packet or packet is None:
            return False
        self.in_flight = None
        if not drawn or packet.generation != self.generation or self.hidden:
            # Preserve request receipts even when a renderer drops an old frame.
            self.events[:0] = packet.events
            return False
        if packet.turn:
            if not self.presented_turn and packet.turn.yaw != self.plan.start_yaw:
                self.presented_turn = True
                self._record("presented", self.active)
            if packet.turn.ended:
                self.facing = self.active.target
                self.parked_pose = packet.turn
                self._record("completed", self.active)
                self._record("retired", self.active)
                self.active = self.plan = None
                self.neutral_presented = True
        elif packet.walk is None or packet.walk.status == "Idle":
            self.neutral_presented = True
        return True
