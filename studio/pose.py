"""Renderer-neutral affine skinning and reference rasterization."""
from collections import defaultdict
from math import cos, isfinite, radians, sin, tau

import numpy as np
from PIL import Image

from .recipe import MIN_SCALE, require

MAX_AFFINE = 1e7
IDENTITY = np.eye(3)


def local_transform(channels, pivot):
    angle = radians(channels.get("rotate", 0))
    c, s = cos(angle), sin(angle)
    sx = 1 + channels.get("scale_x", 0)
    sy = 1 + channels.get("scale_y", 0)
    require(sx >= MIN_SCALE and sy >= MIN_SCALE, "singular or folded local transform")
    linear = np.array([[c * sx, -s * sy], [s * sx, c * sy]])
    shift = np.array(pivot) - linear @ pivot + [channels.get("x", 0), channels.get("y", 0)]
    return np.array([[*linear[0], shift[0]], [*linear[1], shift[1]], [0, 0, 1]])


def checked(matrix, name):
    require(np.max(np.abs(matrix)) <= MAX_AFFINE, f"non-finite or excessive transform: {name}")
    a, b, c, d = matrix[:2, :2].ravel()
    determinant = a * d - b * c
    # det / largest singular value bounds the minimum singular value from below using the Frobenius norm.
    require(determinant > 0 and determinant >= MIN_SCALE * np.hypot(np.hypot(a, b), np.hypot(c, d)),
            f"singular or folded transform: {name}")
    return matrix


def runtime_value(value, name):
    require(type(value) in (float, int) and -MAX_AFFINE <= value <= MAX_AFFINE and isfinite(value),
            f"invalid runtime value: {name}")


def transforms(recipe, order, parts, values, *, mute_parts=(), joints_out=None, locals_out=None):
    effects = defaultdict(lambda: defaultdict(float))
    for name, value in sorted(values.items()):
        require(name in recipe["parameters"], f"unknown runtime parameter: {name}")
        runtime_value(value, name)
        param = recipe["parameters"][name]
        low, high = param["range"]
        require(low <= value <= high, f"value outside range: {name}")
        for effect in param["effects"]:
            if effect["target"] not in mute_parts:
                effects[effect["target"]][effect["channel"]] += effect["gain"] * value
    joints = recipe["joints"]
    anchors = recipe["anchors"]
    world = {None: IDENTITY}
    for name in order:
        joint = joints[name]
        local = local_transform(effects[name], anchors[joint["pivot"]]["point"])
        world[name] = checked(world[joint["parent"]] @ local, name)
    if joints_out is not None:
        joints_out.update({name: world[name] for name in order})
    for part in parts:
        channels = effects[part["id"]]
        local = local_transform(channels, part["pivot_point"])
        if locals_out is not None and "deformation" in part:
            locals_out[part["id"]] = local
        blended = sum(world[joint] * weight for joint, weight in sorted(part["weights"].items()))
        yield checked(blended @ local, part["id"]), min(1, max(0, part["neutral_opacity"] + channels.get("opacity", 0)))


def transform_points(matrix, points):
    return np.asarray(points) @ matrix[:2, :2].T + matrix[:2, 2]


def deform_points(part, matrix, local, joints, values):
    geometry = part["geometry"]
    deformation = part["deformation"]
    rest = np.array(geometry["vertices"])
    offsets = np.zeros_like(rest)
    for name, points in sorted(deformation.get("controls", {}).items()):
        for point in points:
            offsets[point["vertex"]] += np.asarray(point["offset"]) * values.get(name, 0)
    if "vertex_weights" in deformation:
        local_points = transform_points(local, rest + offsets)
        vertices = np.array([
            sum(transform_points(joints[joint], point) * weight for joint, weight in sorted(weights.items()))
            for point, weights in zip(local_points, deformation["vertex_weights"], strict=True)
        ])
    else:
        vertices = transform_points(matrix, rest + offsets)
    limit = deformation["max_offset_px"]
    require(np.max(np.linalg.norm(offsets, axis=1)) <= limit and
            np.max(np.linalg.norm(vertices - transform_points(matrix, rest), axis=1)) <= limit,
            f"mesh exceeds displacement limit: {part['id']}")
    return vertices.tolist()


def pose_frame(recipe, order, parts, values, *, time=0, mesh_targets=False):
    """Prepare one pose without owning any textures or renderer state."""
    runtime_value(time, "time")
    require(time >= 0, "negative pose time")
    targets = []
    flexible = any("deformation" in part for part in parts)
    locals_out, joints = ({}, {}) if flexible else (None, None)
    states = transforms(recipe, order, parts, values, joints_out=joints, locals_out=locals_out)
    for part, (matrix, opacity) in zip(parts, states):
        target = dict(id=part["id"], matrix=matrix[:2].ravel().tolist(), opacity=opacity)
        if "deformation" in part:
            target["vertices"] = deform_points(part, matrix, locals_out[part["id"]], joints, values)
        elif mesh_targets:
            target["vertices"] = transform_points(matrix, part["geometry"]["vertices"]).tolist()
        targets.append(target)
    return dict(time=time, canvas=recipe["canvas"]["size"], parts=targets)


def physics_pose(recipe, probe):
    """Sample a fixed 125 ms step response for a deterministic review pose."""
    result = dict(probe)
    dt = 1 / 240
    for chain in recipe.get("physics", []):
        target = probe.get(chain["driver"], 0)
        if target == 0:
            continue
        omega = tau * chain["frequency_hz"]
        position = velocity = 0.0
        for _ in range(30):
            acceleration = omega**2 * (target - position) - 2 * chain["damping"] * omega * velocity
            velocity += dt * acceleration
            position += dt * velocity
        low, high = recipe["parameters"][chain["output"]]["range"]
        result[chain["output"]] = min(high, max(low, position))
    return result


def changed(part, state):
    matrix, opacity = state
    return (not np.allclose(matrix, IDENTITY, rtol=0, atol=1e-10)
            or abs(opacity - part["neutral_opacity"]) > 1e-10)


def raster_layer(size, part, image, state):
    matrix, opacity = state
    if opacity == 0:
        return None
    x, y, right, bottom = part["bounds"]
    if opacity != 1:
        image = image.copy()
        image.putalpha(image.getchannel("A").point([round(i * opacity) for i in range(256)]))
    if np.allclose(matrix, IDENTITY, rtol=0, atol=1e-10):
        return image, (x, y)
    vertices = transform_points(matrix, [[x, y], [right, y], [right, bottom], [x, bottom]])
    left, top = np.maximum(0, np.floor(vertices.min(axis=0) - 1)).astype(int)
    right, bottom = np.minimum(size, np.ceil(vertices.max(axis=0) + 1)).astype(int)
    if left >= right or top >= bottom:
        return None
    inverse = np.linalg.inv(matrix) @ np.array([[1, 0, left], [0, 1, top], [0, 0, 1]])
    inverse[:2, 2] -= [x, y]
    sampled = image.transform((right - left, bottom - top), Image.Transform.AFFINE,
                              tuple(inverse[:2].ravel()), Image.Resampling.BILINEAR)
    return sampled, (left, top)


def raster_layers(size, parts, textures, states):
    return [raster_layer(size, part, textures[part["id"]], state)
            for part, state in zip(parts, states)]


def compose(size, rasters, omit=()):
    canvas = Image.new("RGBA", size)
    for index, raster in enumerate(rasters):
        if raster is not None and index not in omit:
            canvas.alpha_composite(*raster)
    return canvas


def draw(recipe, order, parts, textures, values):
    size = tuple(recipe["canvas"]["size"])
    states = list(transforms(recipe, order, parts, values))
    return (compose(size, raster_layers(size, parts, textures, states)),
            [part["id"] for part, state in zip(parts, states) if changed(part, state)])
