# Public history archive. Ellipses replace local character registration data.
"""Offline studies only. Use the original R16 paint, single centre tap."""

import numpy as np

from . import r18_cloth as cloth
from . import r20_art
from .r17_head import ramp


def footprint(nape, x, y, q, head):
    # Collect colour and coverage from the same two registered centre taps.
    trace = {}
    nape.sample(x, y, q, head, trace)
    samples = []
    for i, (tex, scale, dx, dy) in enumerate(nape.paint):
        sx, sy, _ = trace[str(i)].transpose(2, 0, 1)
        samples.append(r20_art.s.sample(tex, sx * scale + dx, sy * scale + dy))
    a, b = (p[..., 3] for p in samples)
    u = r20_art.s.tracking_weight(q / 45)
    # Limit the change to unmatched contours, keep interior ink intact.
    phase = 0.41 + 0.10 * ramp(y, 408, 443) + 0.03 * ramp(x, 173, 217)
    w = np.where(
        np.minimum(a, b) < 64,
        r20_art.s.resolved(
            ramp(u, 0.26, 0.74),
            ramp(u, phase - 0.06, phase + 0.06),
            ramp(abs(a - b), 40, 190),
        ),
        ramp(u, 0.26, 0.74),
    )
    return cloth.material(*samples, w, 1.0) * (trace["head"] == head)[..., None]


def fingers(x, y, bend):
    # Inverse offsets along the wrist, thumb, palm and finger arc.
    knots = ...
    dx = np.interp(x, knots, [0, -0.45, -0.8, 0, 0.45, 0.9, 0.65, 0])
    dy = np.interp(x, knots, [0, -0.25, -0.7, -1.25, -1.55, -1.0, -0.4, 0])
    return x + dx * bend, y + dy * bend


def hand(t, yaw, vertices, target):
    return r20_art.hand(t, yaw, vertices, target, bend=fingers)


def clasp(t, yaw, vertices, target):
    # Spread the roll across the visible face without inventing a back.
    def cross(offset, u):
        return ramp(offset * 0.14 + 10 * (u - 0.57), -1, 1)

    return r20_art.clasp(t, yaw, vertices, target, crossing=cross)
