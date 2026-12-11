"""One-step transitions over the frozen LOCO-R02-B native evaluators."""
from collections.abc import Mapping
from dataclasses import dataclass, replace
from fractions import Fraction
from math import pi, sin

from loco2.gait_curve import cumulative_ramp, ease, unit
from loco2.plan import FootState, Plan, Reach, SIDES, WalkPose


@dataclass(frozen=True)
class Candidate:
    base: Reach
    lead: str = "R"
    transition_window: tuple = (0., 1.)
    steady_window: tuple = (70 / 145, 74 / 145)
    lifts: tuple = (6., 7., 9.)
    near_swing_bias: float = 0.
    near_clearance: float = 0.
    profile_id: str = "S04-R03-A-D16-candidate"
    facing: str = "left"
    stride_px: int = 16
    early_stop: bool = False
    periods: Mapping[str, Fraction] | None = None

    def __post_init__(self):
        if (self.facing not in ("left", "right") or self.lead not in SIDES
                or self.base.facing != self.facing or self.base.stride_px != 16
                or self.stride_px <= 0 or self.stride_px % 4):
            raise ValueError("candidate needs a matching D16 source, anatomical lead and integral quarter-stride")
        for start, end in (self.transition_window, self.steady_window):
            if not 0 <= start < end <= 1:
                raise ValueError("invalid swing window")
        if not -.25 <= self.near_swing_bias <= .25:
            raise ValueError("invalid near-foot horizontal swing bias")
        if not 0 <= self.near_clearance <= 4:
            raise ValueError("invalid near-foot clearance increment")
        if len(self.lifts) != 3 or not all(0 < lift <= 12 for lift in self.lifts):
            raise ValueError("invalid candidate clearance")

    @property
    def steady_periods(self):
        return self.base.steady_periods if self.periods is None else self.periods

    def speed(self, tier):
        return self.stride_px / self.steady_periods[tier]

    @property
    def transition_stride_px(self):
        return self.stride_px // 2

    def sample(self, mode, u):
        transition = self.transition_stride_px
        if mode == "start":
            root, slope = transition * cumulative_ramp(u), transition * ease(u)
        elif mode == "brake":
            root, slope = transition * (u - cumulative_ramp(u)), transition * (1 - ease(u))
        else:
            root, slope = self.stride_px * u, self.stride_px
        lift = self.lifts[("start", "steady", "brake").index(mode)]
        feet = {}
        for side in SIDES:
            leading = side == self.lead
            offset = (transition // 2 if leading else -(transition // 2)) if mode != "start" else 0
            if (mode == "start" and not leading) or (mode == "brake" and leading):
                feet[side] = (offset, offset, offset, 0., None)
                continue
            if mode == "steady":
                first_end, last_start = self.steady_window
                lo, hi = (last_start, 1) if leading else (0, first_end)
                distance = self.stride_px
            else:
                lo, hi = self.transition_window
                distance = transition
            p = unit((u - lo) / (hi - lo))
            ground = offset + (distance if p == 1 else 0)
            airborne = 0 < p < 1
            advance_phase = p
            clearance = lift * sin(pi * p) ** 2 if airborne else 0.
            near = "L" if self.facing == "left" else "R"
            if mode == "steady" and side == near and airborne:
                advance_phase += self.near_swing_bias * sin(pi * p) ** 2
                # Smooth local clearance over the measured rear-hem seam.
                seam_rise = ease((u - .22) / .035)
                seam_fall = ease((.39 - u) / .065)
                clearance += self.near_clearance * seam_rise * seam_fall
            feet[side] = (ground, offset + distance, offset + distance * ease(advance_phase),
                          clearance, p if airborne else None)
        return root, slope, feet


class StaggeredPlan(Plan):
    def play(self, now, requested_stride_px=None):
        if not super().play(now, requested_stride_px):
            return False
        if isinstance(self.reach, Candidate):
            self.cycle = replace(self.cycle, nominal_stride_px=self.reach.transition_stride_px)
        return True

    def _finish_or_advance(self):
        super()._finish_or_advance()
        if isinstance(self.reach, Candidate) and self.cycle and self.cycle.mode == "brake":
            self.cycle = replace(self.cycle, nominal_stride_px=self.reach.transition_stride_px)

    def _snapshot(self, status, cycle, phase, root_px, actual_velocity, curves=None):
        if cycle is None or not isinstance(self.reach, Candidate):
            return super()._snapshot(status, cycle, phase, root_px, actual_velocity)
        # This block projects only current planner-owned native-pixel targets.
        root = (0., 0., self.sign * root_px / self.scale)
        feet = []
        for side in SIDES:
            anchor, landing, target, lift, swing = curves[side]
            base = float(cycle.origin_px) + self.rest_delta[side]
            anchor_world = (0., 0., self.sign * (base + anchor) / self.scale)
            landing_world = (0., 0., self.sign * (base + landing) / self.scale)
            world = (0., lift / self.scale, self.sign * (base + target) / self.scale)
            local = (self.sign * (float(cycle.origin_px) + target - root_px), -lift)
            x, y = self.source[side]
            feet.append(FootState(side, "support" if swing is None else "swing", anchor_world,
                                  landing_world, world, (x + local[0], y + local[1]), local, swing))
        intent = self.reach.speed(self.tier) if not self.stop_requested else Fraction(0)
        return WalkPose(status, self.now, self.active_s, phase, cycle.number, cycle.mode,
                        root, self.stage.project(root), self.stage, tuple(feet), intent, cycle.new_rate_px_s,
                        actual_velocity, cycle.duration, cycle.travel, self.stop_requested,
                        self.constraints, self.facing, self.source_anchor, self.reach.profile_id)


def movement_states(pose):
    if pose.status == "Idle":
        return "DoubleSupport", "Neutral", "Idle"
    support = sum(foot.contact == "support" for foot in pose.feet)
    contact = "DoubleSupport" if support == 2 else "SingleSupport"
    staggered = support == 2 and any(abs(foot.chain_px[0]) > 1e-9 for foot in pose.feet)
    return contact, "Staggered" if staggered else ("Neutral" if support == 2 else "Transition"), pose.status
