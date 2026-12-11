"""Absolute-time turns in a stationary LOCO stage and registered neutral stance."""
from bisect import bisect_right
from dataclasses import dataclass
from fractions import Fraction
from math import ceil, cos, isfinite, radians, sin

from loco2.plan import SIDES, Stage, seconds


def ease(u):
    return u**3 * (10 + u * (-15 + 6*u))


def mix(a, b, u):
    return a + (b - a) * u


def rotate(xz, yaw):
    """Character X/Z to fixed camera horizontal and toward-eye depth."""
    angle = radians(yaw % 360)
    x, z = xz
    return -x*cos(angle) + z*sin(angle), x*sin(angle) + z*cos(angle)


def world_xz(horizontal, depth):
    """LOCO Stage.project reads +Z horizontally. Reserved +X points toward the eye."""
    return depth, horizontal


@dataclass(frozen=True)
class Registration:
    facing: str
    yaw: float
    art: str
    height: float
    anchor: tuple
    feet: tuple
    neutral: tuple
    axes: tuple

    @classmethod
    def read(cls, name, view, reference):
        yaw = view["yawDeg"]
        height = view["bodyHeightPx"]
        ax, ay = view["anchorPx"]
        feet = tuple(tuple(view["feetPx"][s]) for s in SIDES)
        if not (0 <= yaw < 360 and isfinite(height) and height > 0 and
                all(isfinite(v) for point in ((ax, ay), *feet) for v in point)):
            raise ValueError("Invalid view registration")
        depth = view["inferredDepthReferencePx"]
        if not all(isfinite(depth[s]) for s in SIDES):
            raise ValueError("Invalid inferred view depth")
        neutral = tuple(((x-ax)/height, depth[side]/reference, (y-ay)/height)
                        for side, (x, y) in zip(SIDES, feet, strict=True))
        return cls(name, yaw, view["artId"], height, (ax, ay), feet, neutral, tuple(view["sourceAxes"]))


@dataclass(frozen=True)
class TurnProfile:
    views: tuple[Registration, ...]
    common: tuple
    step: Fraction
    transfer: Fraction
    settle: Fraction
    lift: float
    max_pair_angle: float

    @classmethod
    def read(cls, data):
        reference = data["bodyReferencePx"]
        common = data["commonFeetPx"]
        if data["version"] != 1 or not isfinite(reference) or reference <= 0:
            raise ValueError("Invalid turn profile")
        if any(len(common[s]) != 2 or not all(map(isfinite, common[s])) for s in SIDES):
            raise ValueError("Invalid common stance")
        views = tuple(sorted((Registration.read(name, v, reference)
                             for name, v in data["views"].items()), key=lambda v: v.yaw))
        timing = data["timing"]
        step, transfer, settle = (seconds(timing[key]) for key in
                                   ("stepSeconds", "transferSeconds", "settleSeconds"))
        lift, angle = timing["swingHeightBodyUnits"], timing["maxPairAngleDeg"]
        if (len(views) < 2 or len({v.yaw for v in views}) != len(views) or
                not 0 < transfer < step or settle <= 0 or not 0 < lift < 1 or not 0 < angle <= 90):
            raise ValueError("Invalid turn registrations or timing")
        return cls(views, tuple(tuple(v/reference for v in common[s]) for s in SIDES),
                   step, transfer, settle, lift, angle)

    def view(self, facing):
        for view in self.views:
            if view.facing == facing:
                return view
        raise ValueError(f"Unregistered turn direction: {facing}")

    def stance(self, yaw):
        """Rotate the common stance and add smooth corrections from adjacent registrations."""
        yaw %= 360
        index = bisect_right([v.yaw for v in self.views], yaw)
        a, b = self.views[index-1], self.views[index % len(self.views)]
        if yaw == a.yaw:
            return a.neutral
        u = ease(((yaw-a.yaw) % 360) / ((b.yaw-a.yaw) % 360))
        return tuple(self._correct(xz, yaw, a, b, i, u) for i, xz in enumerate(self.common))

    @staticmethod
    def _correct(xz, yaw, a, b, i, u):
        h, d = rotate(xz, yaw)
        ah, ad = rotate(xz, a.yaw)
        bh, bd = rotate(xz, b.yaw)
        ax, az, ar = a.neutral[i]
        bx, bz, br = b.neutral[i]
        return h+mix(ax-ah, bx-bh, u), d+mix(az-ad, bz-bd, u), mix(ar, br, u)


@dataclass(frozen=True)
class Foot:
    side: str
    contact: str
    anchor_world: tuple
    world: tuple
    landing_world: tuple
    contact_yaw: float
    yaw: float
    row_offset: float
    stage_xy: tuple


@dataclass(frozen=True)
class TurnPose:
    yaw: float
    feet: tuple[Foot, Foot]
    root_world: tuple
    transfer_world: tuple
    support: str
    phase: str
    ended: bool


@dataclass(frozen=True)
class Placement:
    world: tuple
    yaw: float
    row: float


@dataclass(frozen=True)
class Step:
    foot: int
    start_yaw: float
    end_yaw: float
    feet: tuple[Placement, Placement]
    landing: Placement
    transfer_from: tuple


class TurnPlan:
    """Advances both feet through each yaw increment before the following increment."""

    def __init__(self, profile, source, target, root_world, stage: Stage, *, pairs=None,
                 direction=None, lead="R"):
        if len(root_world) != 3 or not all(map(isfinite, root_world)) or lead not in SIDES:
            raise ValueError("Invalid turn root or lead foot")
        start, end = profile.view(source).yaw, profile.view(target).yaw
        if start == end:
            raise ValueError("A turn requires distinct directions")
        positive = (end-start) % 360
        if direction is None:
            direction = 1 if positive <= 180 else -1
        if direction not in (-1, 1):
            raise ValueError("Rotation direction must be -1 or +1")
        sweep = positive if direction == 1 else positive-360
        minimum = ceil(abs(sweep) / profile.max_pair_angle)
        if pairs is None:
            pairs = minimum
        if type(pairs) is not int or pairs < minimum:
            raise ValueError("Turn pair angle exceeds the profile limit")
        self.profile, self.stage = profile, stage
        self.source, self.target = source, target
        self.root = tuple(root_world)
        self.start_yaw, self.end_yaw = start, start+sweep
        self.duration = profile.step * (2*pairs) + profile.settle
        self.steps, self.final_feet = self._steps(pairs, SIDES.index(lead))

    def _placements(self, yaw):
        rx, ry, rz = self.root
        placements = []
        for horizontal, depth, row in self.profile.stance(yaw):
            x, z = world_xz(horizontal, depth)
            placements.append(Placement((rx+x, ry, rz+z), yaw, row))
        return tuple(placements)

    def _steps(self, pairs, lead):
        steps = []
        feet = self._placements(self.start_yaw)
        yaw = self.start_yaw
        origin = tuple((a+b)/2 for a, b in zip(feet[0].world, feet[1].world, strict=True))
        for pair in range(1, pairs+1):
            end = mix(self.start_yaw, self.end_yaw, pair/pairs)
            landings = self._placements(end)
            for side, finish in ((lead, (yaw+end)/2), (1-lead, end)):
                steps.append(Step(side, yaw, finish, feet, landings[side], origin))
                origin = feet[1-side].world
                feet = (landings[0], feet[1]) if side == 0 else (feet[0], landings[1])
                yaw = finish
        return tuple(steps), feet

    def _foot(self, i, anchor, landing, progress=None):
        if progress is None:
            return Foot(SIDES[i], "support", anchor.world, anchor.world, landing.world, anchor.yaw,
                        anchor.yaw, anchor.row, self._project(anchor.world, anchor.row))
        u = progress
        blend = ease(u)
        x, y, z = (mix(a, b, blend) for a, b in zip(anchor.world, landing.world, strict=True))
        world = x, y + self.profile.lift * 16*u*u*(1-u)*(1-u), z
        row = mix(anchor.row, landing.row, blend)
        return Foot(SIDES[i], "swing", anchor.world, world, landing.world, anchor.yaw,
                    mix(anchor.yaw, landing.yaw, blend), row, self._project(world, row))

    def _project(self, world, row):
        x, y = self.stage.project(world)
        return x, y + row*self.stage.body_height_px

    def sample(self, elapsed):
        at = min(self.duration, max(Fraction(), seconds(elapsed)))
        index, phase_time = divmod(at, self.profile.step)
        if index >= len(self.steps):
            feet = tuple(self._foot(i, pos, pos) for i, pos in enumerate(self.final_feet))
            start = self.steps[-1].feet[1-self.steps[-1].foot].world
            centre = tuple((a+b)/2 for a, b in
                           zip(feet[0].world, feet[1].world, strict=True))
            u = ease(float((at-self.profile.step*len(self.steps))/self.profile.settle))
            transfer = tuple(mix(a, b, u) for a, b in zip(start, centre, strict=True))
            return TurnPose(self.end_yaw, feet, self.root, transfer, "double", "settle", at == self.duration)
        step = self.steps[index]
        support = step.feet[1-step.foot].world
        if phase_time <= self.profile.transfer:
            u = ease(float(phase_time / self.profile.transfer))
            transfer = tuple(mix(a, b, u) for a, b in zip(step.transfer_from, support, strict=True))
            feet = tuple(self._foot(i, pos, step.landing if i == step.foot else pos)
                         for i, pos in enumerate(step.feet))
            return TurnPose(step.start_yaw, feet, self.root, transfer, "double", "transfer", False)
        u = float((phase_time-self.profile.transfer)/(self.profile.step-self.profile.transfer))
        feet = tuple(self._foot(i, pos, step.landing, u) if i == step.foot else self._foot(i, pos, pos)
                     for i, pos in enumerate(step.feet))
        yaw = mix(step.start_yaw, step.end_yaw, ease(u))
        return TurnPose(yaw, feet, self.root, support, SIDES[1-step.foot], "swing", False)
