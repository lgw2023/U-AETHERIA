# Public history archive. Ellipses replace local character registration data.
"""Opt-in art studies. No changes to the R19 oracle, default rig or atlas."""

import numpy as np

from . import r16_surfaces as s
from . import r18_cloth as c
from . import r19
from .r17_head import ramp

# y, left contour, highlight axis, right contour. The hinge, eyelet
# and hanging weight remain one connected structure. Units: stage px.
CLASP = np.array(
    ...,
    float,
)


def clasp(t, yaw, vertices, base, *, crossing=None):
    """Only the two painted visible faces. No hidden texels synthesized."""
    dst, x, y, l, top = s.grid(t, yaw, vertices, base, (265, 430, 320, 492))
    u = s.tracking_weight((yaw - 45) / 45)
    target = s.Surface(s.resolved(*CLASP, u))
    pins = target.sections(y[:, 0])
    sources = []
    for i, rows in enumerate(CLASP, 1):
        sx, sy = s.Surface(rows).inverse(target, x, y)
        sources.append(s.sample(t.cloth[i], *s.uv(t.patches[i], sx, sy)))
    # Roll the outer rim around the welded highlight. The cloth already
    # present behind the hinge owns uncovered samples. Back is unobserved.
    side = ramp((x - pins[:, 1:2]) * 0.28 + 36 * (u - 0.57), -1, 1)
    if crossing is not None:
        side = crossing(x - pins[:, 1:2], u)
    metal = c.material(*sources, side, 1.0)
    signed = np.minimum(x - pins[:, :1], pins[:, 2:3] - x)
    owner = np.clip(signed + 0.5, 0, 1) * np.clip(
        np.minimum(y - 438, 483 - y) + 0.5, 0, 1
    )
    owner *= ramp(min(u, 1 - u), 0, 0.10)
    before = dst.copy()
    z = np.full_like(x, 5.0)
    dst[:] = s.resolved(before, metal, owner[..., None])
    return dict(
        metal=metal,
        owner=owner,
        substrate=before,
        metalZ=z,
        metalWeight=side,
        rows=target.rows,
    )


def hand(t, yaw, vertices, target, *, bend=None):
    """Separate wrist/hand chart, rooted in the actual far cuff in R16."""
    u = (yaw - 45) / 45
    rows = r19.sleeve_pose(yaw)
    dst, x, y, l, top = s.grid(t, yaw, vertices, target, (220, 392, 410, 626))
    sx, sy = t.sheet.inverse(s.Surface(rows), x, y)
    # In the quarter-scale drawing the cuff seam runs from (287,378)
    # to (333,345). The hidden drape lies to the left of the wrist.
    d = sy - np.interp(
        sx, ..., ...
    )
    ownership = ramp(d, -2, 2) * ramp(sx, 274, 286) * (1 - ramp(sy, 410, 426))
    # Turn the fingers behind the wrist without moving the shared edge.
    weight = ramp(d, 0, 29) * np.sin(np.pi * u) ** 2
    wx = sx + (sx - 305) * 0.12 * weight
    wy = sy - 2.5 * weight
    if bend is not None:
        wx, wy = bend(sx, sy, weight)
    fingers = s.sample(t.hidden, 4 * wx, 4 * wy)
    sleeve = s.sample(t.hidden, 4 * sx, 4 * sy)
    socket = np.interp(u, [0, 0.5, 1], [425, 431, 440])
    z = -3 + 0.25 * ownership - 0.12 * weight
    underfold = -3 - 0.25 * (y - socket) - 0.045 * (x - rows[1, 3])
    visible = (
        np.clip(0.5 + z - underfold, 0, 1) * ramp(u, 0, 0.12) * (1 - ramp(u, 0.75, 1))
    )
    dst[:] = s.resolved(sleeve, fingers, ownership[..., None]) * visible[..., None]
    return dict(
        wristUV=np.dstack([wx, wy]) * 4,
        wristZ=z,
        fingerAlpha=fingers[..., 3],
        handOwner=ownership,
        exposed=visible * ownership * fingers[..., 3],
    )


def footprint(nape, x, y, q, head):
    """Four subpixel taps across the projected footprint, joint donor decision."""
    u = s.tracking_weight(q / 45)
    chart = s.Surface(s.resolved(*r19.NAPE, u))
    mid = s.Surface(r19.NAPE.mean(0))
    taps = []
    for dx in (-0.25, 0.25):
        for dy in (-0.25, 0.25):
            xx, yy = x + dx, y + dy
            mx, my = mid.inverse(chart, xx, yy)
            colors = []
            for i, (src, (tex, scale, a, b)) in enumerate(
                zip(nape.charts, nape.paint, strict=True)
            ):
                sx, sy = src.inverse(chart, xx, yy)
                flow = s.sample(nape.flow[i], mx - 110, my - 380) * (1 - u if i else u)
                colors.append(
                    s.sample(
                        tex,
                        (sx - flow[..., 0]) * scale + a,
                        (sy - flow[..., 1]) * scale + b,
                    )
                )
            # A single moving trim crossing instead of a long material
            # transition between unmatched outer edges.
            diff = np.abs(colors[0][..., 3] - colors[1][..., 3])
            phase = 0.41 + 0.10 * ramp(yy, 408, 443) + 0.03 * ramp(xx, 173, 217)
            w = s.resolved(
                ramp(u, 0.26, 0.74),
                ramp(u, phase - 0.06, phase + 0.06),
                ramp(diff, 40, 190),
            )
            taps.append(c.material(*colors, w, 1.0))
    trace = {}
    nape.sample(x, y, q, head, trace)
    return np.mean(taps, axis=0) * (trace["head"] == head)[..., None]
