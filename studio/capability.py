"""CPU capability evidence, evaluated against visible semantic targets."""
from math import sqrt

import numpy as np

from .pose import changed, compose, physics_pose, raster_layer, raster_layers, transforms


KINDS = {
    "head": {"head", "hair", "skin"}, "gaze": {"iris"}, "blink": {"lid"},
    "breath": {"torso", "clothing"}, "lip_sync": {"mouth"},
    "physics": {"hair", "clothing", "accessory"},
    "expression": {"lid", "brow", "mouth", "overlay"},
    "action": {"torso", "head", "limb", "foot", "accessory"}, "embodied": {"limb", "foot"},
}
SIDES = ("left", "right")
SAMPLE_SEGMENTS = 16


def alpha_plane(size, rasters):
    return np.asarray(compose(size, rasters).getchannel("A"), dtype=np.float32) / 255


def pixels_changed(a, b):
    return np.any(np.asarray(a) != np.asarray(b), axis=2)


class Probe:
    def __init__(self, recipe, order, parts, textures):
        self.recipe, self.order, self.parts, self.textures = recipe, order, parts, textures
        self.size = tuple(recipe["canvas"]["size"])
        self.neutral_states, self.neutral_joints, self.neutral_rasters, self.neutral = self.sample({})
        self.eyes = {}
        for side in SIDES:
            irises = self.indices({"iris"}, side)
            sclera = self.indices({"sclera"}, side)
            lids = self.indices({"lid"}, side)
            eyeball = alpha_plane(self.size, [self.neutral_rasters[i] for i in irises])
            aperture = alpha_plane(self.size, [self.neutral_rasters[i] for i in sclera + irises])
            self.eyes[side] = (irises, sclera, lids, eyeball, aperture)

    def indices(self, semantics, side=None):
        return [i for i, part in enumerate(self.parts)
                if part["semantic"] in semantics and part["occupied_pixels"]
                and (side is None or side == part["side"])]

    def sample(self, values):
        joints = {}
        states = list(transforms(self.recipe, self.order, self.parts, values, joints_out=joints))
        rasters = raster_layers(self.size, self.parts, self.textures, states)
        return states, joints, rasters, compose(self.size, rasters)

    def contribution(self, sample, indices):
        return pixels_changed(sample[3], compose(self.size, sample[2], indices))

    def blink(self, sample, side):
        irises, whites, lids, eyeball, eye_region = self.eyes[side]
        if not irises or not lids:
            return 0.0
        # The lid must appear in the composited frame over the registered open eye.
        top_of_eye = max(irises + whites)
        closing = [i for i in lids if i > top_of_eye and
                   self.neutral_states[i][1] < sample[0][i][1]]
        if not closing:
            return 0.0
        effective = self.contribution(sample, closing) & pixels_changed(sample[3], self.neutral)
        lid_coverage = np.zeros_like(eyeball)
        transmission = np.ones_like(eyeball)
        for i in reversed(range(top_of_eye + 1, len(self.parts))):
            if sample[2][i] is None:
                continue
            plane = alpha_plane(self.size, [sample[2][i]])
            if i in closing:
                lid_coverage += plane * transmission
            transmission *= 1 - plane
        coverage = float((lid_coverage * eyeball).sum() / max(1, eyeball.sum()))
        if np.count_nonzero(effective & (eye_region > .5)) < .2 * eyeball.sum():
            return 0.0
        return coverage

    def gaze(self, sample, side):
        irises, whites, _, _, aperture = self.eyes[side]
        if not irises:
            return False, False
        states, joints, _, _ = sample
        sockets = [i for i in whites if self.neutral_states[i][1] > 0]
        local_motion = False
        valid = True
        for i in irises:
            part = self.parts[i]
            # Eye whites anchor the eye socket. A declared aperture can use the iris parent as frame.
            socket = states[sockets[0]][0] if sockets else joints[part["parent"]]
            matrix, opacity = states[i]
            relative = np.linalg.solve(socket, matrix)
            x, y, right, bottom = part["bounds"]
            center = [(x + right) / 2, (y + bottom) / 2, 1]
            local_motion |= np.linalg.norm((relative @ center)[:2] - center[:2]) > .15
            raster = raster_layer(self.size, part, self.textures[part["id"]], (relative, opacity))
            alpha = alpha_plane(self.size, [raster])
            if "gaze_bounds" in part:
                x, y, right, bottom = part["gaze_bounds"]
                inside = alpha[y:bottom, x:right].sum()
            elif sockets:
                inside = alpha[aperture > .05].sum()
            else:
                return False, False
            mass = float(alpha.sum())
            valid &= mass >= .9 * np.asarray(self.textures[part["id"]].getchannel("A")).sum() / 255
            valid &= mass - inside <= max(.5, .015 * mass)
        visible = np.any(self.contribution(sample, irises) & pixels_changed(sample[3], self.neutral))
        return bool(local_motion and visible), bool(valid)

    def breath(self, sample, targets):
        states, joints, rasters, _ = sample
        deformed = False
        for i in targets:
            part = self.parts[i]
            matrix, opacity = states[i]
            relative = np.linalg.solve(joints[part["parent"]], matrix)
            scale = np.linalg.svd(relative[:2, :2], compute_uv=False)
            area = (0 if rasters[i] is None else np.asarray(rasters[i][0].getchannel("A")).sum())
            original = np.asarray(self.textures[part["id"]].getchannel("A")).sum()
            if opacity < .95 or min(scale) < .8 or max(scale) > 1.2 or not .8 * original <= area <= 1.2 * original:
                return False, False
            deformed |= np.max(np.abs(scale - 1)) >= .005
        visible = np.any(self.contribution(sample, targets) & pixels_changed(sample[3], self.neutral))
        return bool(deformed and visible), bool(targets)

    def evidence(self, sample, kind, side):
        states = sample[0]
        targets = [i for i in self.indices(KINDS[kind]) if changed(self.parts[i], states[i])]
        if kind == "blink":
            scores = {side: self.blink(sample, side) for side in SIDES}
            expected = SIDES if side == "both" else (side,)
            other_open = all(scores[eye] <= .02 for eye in SIDES if eye not in expected)
            if side != "both":
                opposite = next(eye for eye in SIDES if eye != side)
                _, _, _, _, eye_region = self.eyes[opposite]
                other_open &= not np.any(pixels_changed(sample[3], self.neutral) & (eye_region > .5))
            return all(scores[eye] >= .95 for eye in expected) and other_open, other_open, scores
        if kind == "gaze":
            measurements = {eye: self.gaze(sample, eye) for eye in SIDES}
            expected = SIDES if side == "both" else (side,)
            other_still = all(not measurements[eye][0] for eye in SIDES if eye not in expected)
            valid = all(bound for _, bound in measurements.values()) and other_still
            return all(measurements[eye][0] for eye in expected) and valid, valid, {}
        if kind == "breath":
            active, valid = self.breath(sample, targets)
            return active, valid or not targets, {}
        visible = bool(targets) and np.any(self.contribution(sample, targets) & pixels_changed(sample[3], self.neutral))
        return bool(visible and kind != "embodied"), True, {}

    def action(self, action):
        kind, probe = action["kind"], action["probe"]
        side = action.get("side", "both")
        endpoint = physics_pose(self.recipe, probe) if kind == "physics" else probe
        sample = self.sample(endpoint)
        static, _, scores = self.evidence(sample, kind, side)
        if kind == "physics":
            static &= bool(np.any(pixels_changed(sample[3], self.sample(probe)[3])))
        continuous = False
        checks = 0
        if static:
            paths = [probe]
            if kind in ("gaze", "breath"):
                # Check each driven parameter's authored travel in both directions.
                opposite = {name: self.recipe["parameters"][name]["range"][int(value < 0)] for name, value in probe.items()}
                extreme = {name: self.recipe["parameters"][name]["range"][int(value > 0)] for name, value in probe.items()}
                paths = [extreme] + ([opposite] if any(opposite.values()) else [])
            continuous = True
            for path in paths:
                intermediate = False
                last_scores = dict.fromkeys(SIDES, 0)
                previous = self.neutral_states
                for step in range(1, SAMPLE_SEGMENTS + 1):
                    phase = step / SAMPLE_SEGMENTS
                    values = {name: value * phase for name, value in path.items()}
                    if kind == "physics":
                        values = physics_pose(self.recipe, values)
                    posed = self.sample(values)
                    active, safe, coverage = self.evidence(posed, kind, side)
                    if coverage:
                        safe &= all(coverage[eye] + .02 >= last_scores[eye] for eye in SIDES)
                        last_scores = coverage
                    safe &= self.step_is_bounded(previous, posed[0])
                    previous = posed[0]
                    continuous &= safe
                    if kind == "blink":
                        selected = SIDES if side == "both" else (side,)
                        intermediate |= all(.05 < coverage[eye] < .95 for eye in selected)
                    elif kind in ("gaze", "breath"):
                        intermediate |= active and step < SAMPLE_SEGMENTS
                    else:
                        intermediate |= step < SAMPLE_SEGMENTS and bool(np.any(
                            pixels_changed(posed[3], self.neutral) & pixels_changed(posed[3], sample[3])))
                    checks += 1
                continuous &= intermediate and active
        return sample[3], dict(kind=kind, side=side,
                               changed_pixels=int(pixels_changed(sample[3], self.neutral).sum()),
                               affected_parts=[p["id"] for p, state in zip(self.parts, sample[0]) if changed(p, state)],
                               static_pose_passed=static, continuous_motion_passed=continuous, samples=checks,
                               renderer_passed=None, platform_passed=None, verified=static,
                               **({"lid_coverage": scores} if scores else {}))

    def step_is_bounded(self, previous, current):
        limit = max(1, sqrt(self.size[0] ** 2 + self.size[1] ** 2) * .035)
        for part, (before, alpha_before), (after, alpha_after) in zip(self.parts, previous, current):
            x, y, r, b = part["bounds"]
            points = np.array([[x, y, 1], [x, b, 1], [r, y, 1], [r, b, 1]])
            displacement = points @ (after - before)[:2].T
            if np.max(np.linalg.norm(displacement, axis=1)) > limit or abs(alpha_after - alpha_before) > .25:
                return False
        return True
