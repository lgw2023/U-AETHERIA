# Public history archive. Ellipses replace local character registration data.
"""Registered C03 projections. These overrides only run on the R26 turn rig."""

from functools import partial

import cv2
import numpy as np

from . import r16_surfaces as s, r18_head, r25_art
from .r17_head import ramp
from .turn_parts import premultiply, unpremultiply


def wrist(x, y, u):
    # Quarter UV. Pin the R16 seam through the whole roll. The thumb
    # travels with the cuff. Let the long fingers trail the palm then
    # tuck under the existing rear hem, behind both legs and placket.
    lip = np.interp(x, [291, 305, 319, 332], [369.5, 360, 351.5, 345.5])
    hinge = ramp(y - lip, 0, 30) * ramp(x, 270, 295) * (1 - ramp(y, 409, 426))
    fingers = hinge * ramp(x, 308, 350) * 4 * u * (1 - u)
    return x + (0.48 - u) * 50 * fingers, y + 4 * fingers


def shaft(width, x, y, seat, bend):
    _, axis = r18_head.projection(width, x, y, seat, bend)
    return 1 - 0.56 * bend**2 + 0.083 * bend**6, axis


def ownership(head, track, original, k, u, xy, samples):
    if k or not 0.21 < u < 0.81:
        return original(k, u, xy, samples)
    x, y = (xy[0] + track.patches[0].crop_origin).T
    # An oblique material boundary travels across the two registered
    # interiors. Leave the signed outer contour and eye aperture alone.
    if head:
        star = ramp(x, 608, 654) * ramp(y, 176, 218) * (1 - ramp(y, 555, 590))
        bang = (
            ramp(x, 320, 395)
            * (1 - ramp(x, 695, 760))
            * ramp(y, 300, 360)
            * (1 - ramp(y, 475, 535))
        )
        mask = np.maximum(star, bang)
        phase = 0.54 - 0.135 * star + 0.012 * ramp(y, 300, 490)
    else:
        mask = ramp(y, 790, 822) * (1 - ramp(y, 905, 955))
        phase = 0.475 + 0.06 * ramp(x, 405, 695)
    same = ramp(np.minimum(*(a[:, 3] for a, d in samples)), 248, 255)
    weight = s.smooth(u)
    mix = mask * same * ramp(u, 0.21, 0.33) * (1 - ramp(u, 0.67, 0.81))
    side = weight + mix * (ramp(u - phase, -0.09, 0.09) - weight)
    return (1 - side[:, None]).astype("f"), side[:, None].astype("f")


def shoulder(u, x, y, colors):
    w = ramp(u, 0.38, 0.62)
    phase = 0.45 + 0.08 * ramp(x, 202, 354)
    both = ramp(np.minimum(*(a[..., 3] for a in colors)), 230, 255)
    mask = both * (1 - ramp(y, 471, 522))
    return w + mask * (ramp(u - phase, -0.065, 0.065) - w)


def side_plates(track):
    # S05 native crop (597,798). Trace the visible rim, not the
    # rectangular box. The side metal extends beyond the cloth. Only
    # the two narrow inboard strips that can be revealed need backing.
    tile = unpremultiply(track.cloth[2][32:170, 190:295])
    alpha = np.zeros(tile.shape[:2], "uint8")
    cv2.fillPoly(
        alpha,
        [
            np.array(
                ...
            )
        ],
        255,
        lineType=cv2.LINE_AA,
    )
    base = tile.copy()
    metal = tile.copy()
    metal[..., 3] = np.minimum(alpha, tile[..., 3])
    y, x = np.nonzero(alpha)
    edge = np.interp(y, ..., ...)
    # Registered S05 ivory folds immediately beside the pin and drop.
    # The contact at the collar remains fixed. Never reuse G01 here.
    sx = np.where(y < 86, 38, 53) - np.clip((edge - x).astype(int) // 5, 0, 4)
    base[y, x] = tile[y, sx]
    base[y, x, 3] = np.minimum(tile[y, x, 3], np.clip((edge - x + 0.5) * 255, 0, 255))
    return tuple(premultiply(a).astype("f") for a in (base, metal))


def side(x, y, u, old, plates):
    active = ramp(u, 0.49, 0.64) * (1 - ramp(u, 0.84, 1))
    if not active:
        return old
    x, y = x - 190, y - 32
    w = (x > 38) & (x < 99) & (y > 36) & (y < 135)
    a, b = x[w, None], y[w, None]
    pin = ramp(b, 44, 75)
    drop = np.maximum(b - 99, 0)
    dx = (0.038 * pin * (a - 65) - 0.095 * drop) * active
    cloth = s.sample(plates[0], a, b)
    s.over(cloth, s.sample(plates[1], a + dx, b))
    old[w] = s.resolved(old[w], cloth[:, 0], active)
    return old


def bind(rig, art):
    r25_art.bind(rig, True)
    tracks = rig.renderer.tracks
    tracks["forelock"].project = partial(s.arch, projection=shaft)
    tracks["far-lining"].project = partial(r25_art.lining, project_hand=wrist)
    for name in ("head", "torso"):
        t = tracks[name].track
        t.material_amounts = partial(ownership, name == "head", t, t.material_amounts)
    torso = tracks["torso"]
    torso.draw.args[0].project = partial(torso.draw.args[0].project, early=shoulder)
    plates = side_plates(torso)
    r25_art.separate(torso, art, side_read=partial(side, plates=plates))
    return rig
