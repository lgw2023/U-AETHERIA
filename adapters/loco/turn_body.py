"""Bind registered art to the R13 world-space turn pose."""

from dataclasses import dataclass
from math import sqrt

import numpy as np

from .multiview import tracking_weight


@dataclass(frozen=True)
class Binding:
    driver: str
    side: str


def knee_for_target(hip, neutral_knee, neutral_ankle, ankle, slack):
    """Solve a 3D two-link chain in calibrated camera coordinates.

    At the registered pose the bend pole comes from the source knee. During
    reach, allow the measured projection tolerance before flagging a failure.
    The displayed ankle always comes from the boot binding.
    """
    upper = np.linalg.norm(neutral_knee - hip)
    lower = np.linalg.norm(neutral_ankle - neutral_knee)
    axis = ankle - hip
    distance = np.linalg.norm(axis)
    if distance < 1e-8:
        raise ValueError("Coincident hip and ankle")
    rest_axis = neutral_ankle - hip
    rest_axis /= np.linalg.norm(rest_axis)
    direction = axis / distance
    pole = neutral_knee - hip
    pole = pole - np.dot(pole, rest_axis) * rest_axis
    pole = pole - np.dot(pole, direction) * direction
    if np.linalg.norm(pole) < 1e-8:
        reference = np.eye(3)[np.argmin(np.abs(direction))]
        pole = reference - reference.dot(direction) * direction
    pole /= np.linalg.norm(pole)
    ext = max(0.0, distance - upper - lower)
    comp = max(0.0, abs(upper - lower) - distance)
    # The measured projected contour can stretch by the configured tolerance.
    # Still report larger violations while keeping the actual ankle planted.
    upper, lower = (
        upper + ext / 2 + (comp if upper < lower else 0),
        lower + ext / 2 + (comp if lower < upper else 0),
    )
    along = (upper * upper - lower * lower + distance * distance) / (2 * distance)
    cross = sqrt(max(0.0, upper * upper - along * along))
    knee = hip + direction * along + pole * cross
    return knee, dict(
        reachExceeded=bool(max(ext, comp) > slack),
        extensionPx=float(ext),
        compressionPx=float(comp),
        knee=tuple(map(float, knee)),
        linkLengths=(float(upper), float(lower)),
    )


class BodyTurn:
    def __init__(
        self, renderer, bindings, order, chains, neutral_feet, head_yaws, slack,
        *, visual_yaw=None, register_cuff=False,
    ):
        self.renderer = renderer
        self.bindings = bindings
        self.order = tuple(order)
        self.chains = chains
        self.neutral_feet = neutral_feet
        self.head_yaws = head_yaws
        self.slack = slack
        self.visual_yaw = {} if visual_yaw is None else visual_yaw
        self.register_cuff = register_cuff

    def view_yaw(self, part, yaw):
        curve = self.visual_yaw.get(part)
        return yaw if curve is None else float(np.interp(yaw, curve[:, 0], curve[:, 1]))

    def _series(self, track, yaw, values):
        i, u = track.locate(yaw)
        amount = tracking_weight(u)
        return values[i] * (1 - amount) + values[i + 1] * amount

    def pose_parts(
        self, yaw, origin, height, *, feet=None, root_depth=0, head_local_yaw=None
    ):
        feet = {} if feet is None else {f.side: f for f in feet}
        boot_draw = {}
        chain_targets = {}
        for side, (boot, leg, source_chain, cuff_offsets) in self.chains.items():
            track = self.renderer.tracks[boot]
            desired = feet.get(side)
            basis = self._series(track, yaw, self.neutral_feet[side])
            sole = origin + height * basis[:2]
            foot_yaw = yaw
            depth = basis[2]
            if desired is not None:
                sole = np.asarray(desired.stage_xy)
                foot_yaw = desired.yaw
                depth = desired.world[0] - root_depth
            points = track.points(foot_yaw, sole, height)
            neutral_boot = track.points(yaw, origin + height * basis[:2], height)
            _, u = track.locate(foot_yaw)
            motion = np.linalg.norm(points - neutral_boot, axis=1).max()
            boot_draw[boot] = (
                foot_yaw,
                points,
                max(4 * u * (1 - u), min(1.0, motion / (0.025 * height))),
            )
            leg_yaw = self.view_yaw("leg", yaw)
            chain = self._series(self.renderer.tracks[leg], leg_yaw, source_chain) * height
            chain[:, :2] += origin
            hip, old_knee, ankle = chain
            neutral_sole = origin + height * basis[:2]
            actual_cuff = sole + height * self._series(track, foot_yaw, cuff_offsets)
            expected_cuff = neutral_sole + height * self._series(
                track, yaw, cuff_offsets
            )
            delta = np.r_[actual_cuff - expected_cuff, height * (depth - basis[2])]
            target = ankle + delta
            knee, diagnostics = knee_for_target(
                hip, old_knee, ankle, target, self.slack * height
            )
            chain_targets[leg] = (
                chain,
                np.stack((hip, knee, target)) - chain,
                diagnostics,
                (points[4, 0] - points[0, 0]) / (neutral_boot[4, 0] - neutral_boot[0, 0])
                if self.register_cuff else 1.0,
            )

        ordered = []
        output = {}
        for part in self.order:
            binding = self.bindings[part]
            track = self.renderer.tracks[part]
            material_yaw = self.view_yaw("leg" if binding.driver == "leg" else part, yaw)
            backing = 0.0
            if binding.driver == "boot":
                material_yaw, points, backing = boot_draw[part]
                output[part] = dict(
                    materialYaw=float(material_yaw), backing=float(backing)
                )
            else:
                if binding.driver == "head":
                    # The calibration relates world head yaw to each painted view.
                    local = (
                        np.interp(yaw, self.head_yaws[:, 0], self.head_yaws[:, 1])
                        if head_local_yaw is None
                        else head_local_yaw
                    )
                    world = yaw + local
                    material_yaw = np.interp(
                        world, self.head_yaws.sum(axis=1), self.head_yaws[:, 0]
                    )
                    material_yaw = self.view_yaw(part, material_yaw)
                    output[part] = dict(
                        localYaw=float(local),
                        worldYaw=float(world),
                        materialYaw=float(material_yaw),
                    )
                points = track.points(material_yaw, origin, height)
                if binding.driver == "leg":
                    chain, offsets, diagnostics, cuff_scale = chain_targets[part]
                    rows = points[:, 1].copy()
                    for column in range(2):
                        points[:, column] += np.interp(
                            rows, chain[:, 1], offsets[:, column]
                        )
                    if self.register_cuff:
                        cuff_start = (chain[1, 1] + chain[2, 1]) / 2
                        weight = np.clip((rows - cuff_start) / (chain[2, 1] - cuff_start), 0, 1)
                        cuff_x = chain[2, 0] + offsets[2, 0]
                        points[:, 0] += (points[:, 0] - cuff_x) * weight * (cuff_scale - 1)
                        diagnostics["cuffWidthScale"] = float(cuff_scale)
                    motion = float(np.linalg.norm(offsets[2, :2]))
                    _, u = track.locate(material_yaw)
                    backing = max(4 * u * (1 - u), min(1.0, motion / (0.015 * height)))
                    diagnostics["ankleTarget"] = tuple(
                        map(float, chain[-1] + offsets[-1])
                    )
                    diagnostics["cuffJoinShiftPx"] = motion
                    output[part] = diagnostics
                elif binding.driver == "body":
                    # Registered underpaint engages between art keys. It is
                    # behind the foreground and excluded from neutral identity.
                    _, u = track.locate(material_yaw)
                    backing = 4 * u * (1 - u)
            ordered.append((part, material_yaw, points, backing))
        return ordered, output

    def draw(self, yaw, origin, height, **pose):
        ordered, output = self.pose_parts(yaw, origin, height, **pose)
        pixels, stats = self.renderer.draw(ordered)
        for part, info in stats.items():
            output.setdefault(part, {}).update(info)
        return pixels, output
