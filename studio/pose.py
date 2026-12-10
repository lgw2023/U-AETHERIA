"""Renderer-neutral affine skinning and reference rasterization."""
from collections import defaultdict
from math import cos, radians, sin, tau

import numpy as np
from PIL import Image

from .recipe import require


def local_transform(channels, pivot):
    x, y = pivot
    angle = radians(channels.get("rotate", 0))
    c, s = cos(angle), sin(angle)
    sx = 1 + channels.get("scale_x", 0)
    sy = 1 + channels.get("scale_y", 0)
    linear = np.array([[c * sx, -s * sy], [s * sx, c * sy]])
    shift = np.array(pivot) - linear @ [x, y] + [channels.get("x", 0), channels.get("y", 0)]
    return np.array([[*linear[0], shift[0]], [*linear[1], shift[1]], [0, 0, 1]])


def transforms(recipe, order, parts, values):
    effects = defaultdict(lambda: defaultdict(float))
    for name, value in sorted(values.items()):
        param = recipe["parameters"][name]
        low, high = param["range"]
        require(low <= value <= high, f"value outside range: {name}")
        for effect in param["effects"]:
            effects[effect["target"]][effect["channel"]] += effect["gain"] * value
    joints = recipe["joints"]
    anchors = recipe["anchors"]
    world = {None: np.eye(3)}
    for name in order:
        joint = joints[name]
        local = local_transform(effects[name], anchors[joint["pivot"]]["point"])
        world[name] = world[joint["parent"]] @ local
    for part in parts:
        channels = effects[part["id"]]
        local = local_transform(channels, part["pivot_point"])
        blended = sum(world[joint] * weight for joint, weight in sorted(part["weights"].items()))
        yield blended @ local, min(1, max(0, part["neutral_opacity"] + channels.get("opacity", 0)))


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


def draw(recipe, order, parts, textures, values):
    size = tuple(recipe["canvas"]["size"])
    canvas = Image.new("RGBA", size)
    changes = []
    for part, (matrix, opacity) in zip(parts, transforms(recipe, order, parts, values)):
        image = textures[part["id"]]
        x, y, _, _ = part["bounds"]
        identity = np.allclose(matrix, np.eye(3), rtol=0, atol=1e-10)
        if not identity or abs(opacity - part["neutral_opacity"]) > 1e-10:
            changes.append(part["id"])
        if opacity == 0:
            continue
        if opacity != 1:
            image = image.copy()
            image.putalpha(image.getchannel("A").point([round(i * opacity) for i in range(256)]))
        if identity:
            canvas.alpha_composite(image, (x, y))
        elif abs(np.linalg.det(matrix)) >= 1e-8:
            # Bound the inverse sampling to the transformed extent of this layer.
            w, h = image.size
            vertices = matrix @ np.array([[x, x + w, x + w, x], [y, y, y + h, y + h], [1] * 4])
            left, top = np.maximum(0, np.floor(vertices[:2].min(axis=1) - 1)).astype(int)
            right, bottom = np.minimum(size, np.ceil(vertices[:2].max(axis=1) + 1)).astype(int)
            if left < right and top < bottom:
                inverse = np.linalg.inv(matrix) @ np.array([[1, 0, left], [0, 1, top], [0, 0, 1]])
                inverse[:2, 2] -= [x, y]
                sampled = image.transform((right - left, bottom - top), Image.Transform.AFFINE,
                                          tuple(inverse[:2].ravel()), Image.Resampling.BILINEAR)
                canvas.alpha_composite(sampled, (left, top))
    return canvas, changes
