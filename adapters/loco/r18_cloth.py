# Public history archive. Ellipses replace local character registration data.
"""C03-R18. Premultiplied surface evaluation. No threshold-based donor switches."""

import numpy as np
from . import r16_surfaces as s
from .r17_head import ramp


def material(a, b, t, interior):
    """Confidence belongs only to overlapping paint inside a registered panel.
    Missing paint stays missing. At exterior edges interpolate coverage directly.
    Independent layers are composed by the caller, never passed as this pair.
    """
    aa, bb = a[..., 3], b[..., 3]
    both = ramp(np.minimum(aa, bb), 208, 252)
    trust = interior * both
    wa = (1 - t) * (1 - trust * (1 - aa / 255))
    wb = t * (1 - trust * (1 - bb / 255))
    return s.resolved(a, b, (wb / (wa + wb))[..., None].astype("f"))


def collar(q, x):
    # Inner collar upper edge, same stage curve used for skin and cloth.
    v = ramp(q, 45, 72)
    front = np.interp(x, ..., ...)
    side = np.interp(x, ..., ...)
    return s.resolved(front, side, v).astype("f")


def garment(track, yaw, vertices, target, *, trace=None, early=None):
    dst, x, y, left, t = s.grid(track, yaw, vertices, target, (132, 382, 429, 591))
    k, v = track.locate(yaw)
    u = s.tracking_weight(v)
    a, b = panels(track, k)
    chart = s.Surface(s.resolved(a.rows, b.rows, u))
    cols = chart.sections(y[:, 0])
    interior = (
        ramp(x - cols[:, 3:4], 0, 4)
        * (1 - ramp(x - cols[:, 9:10], -4, 0))
        * ramp(y, 421, 425)
        * (1 - ramp(y, 549, 553))
    )
    colors = []
    for i, src in enumerate((a, b), k):
        sx, sy = src.inverse(chart, x, y)
        if k and i == 1:
            # Under the jaw the torso crop contains a second copy of the
            # chin line. Map its buried margin to the true G01 neck strip.
            neckline = np.interp(sx, ..., ...)
            zone = ramp(sx, 247, 257) * (1 - ramp(sx, 285, 293))
            sy = sy + zone * 0.85 * np.maximum(0, neckline - sy) * ramp(sy, 395, 405)
            # The far hood folds behind the clasp. Contract only the
            # painted half beyond the hinge, including its trim.
            inset = 0.76 * ramp(u, 0.09, 0.46) * (1 - ramp(y, 450, 480))
            sx += np.maximum(0, sx - 304) * inset / (1 - inset)
        if k and i == 2:
            # Keep the native size of the outer edge past the buckle.
            hinge = cols[:, 7:8]
            base = src.sections(sy[:, 0])[:, 7:8]
            sx = np.where(x > hinge, base + (x - hinge), sx)
        patch = track.patches[i]
        coords = s.uv(patch, sx, sy)
        if trace is not None:
            trace[f"coatUV{i}"] = np.stack(coords, axis=2) + patch.crop_origin
        pixels = s.sample(track.cloth[i], *coords)
        if k:
            # Nape tips in the old shoulder rectangle belong to the hair.
            # Trace the two painted shoulder edges in donor coordinates.
            if i == 2:
                rim = np.interp(sy, ..., ...)
                edge = np.minimum(sx - rim, np.interp(sy, [405, 415, 430, 440], [281, 286, 296, 308]) - sx)
            else:
                rim = np.interp(sy, ..., ...)
                edge = np.minimum(
                    sx - rim, np.interp(sy, ..., ...) - sx
                )
            pixels *= s.resolved(np.clip(edge + 0.5, 0, 1), 1, ramp(sy, 433, 445))[..., None]
        colors.append(pixels)
    w = early(u,x,y,colors) if not k and early else ramp(u, 0.38, 0.62)
    if k:
        w = folded(u, cols, x, y)
    part = material(*colors, w, interior)
    if k:
        q = float(np.interp(yaw, [45, 68.5, 90], [45, 67.5, 90]))
        lip = collar(q, x)
        part *= s.resolved(1, ramp(y - lip, -9, -7), ramp(x, 221, 235) * (1 - ramp(x, 284, 302)))[..., None]
    edge = ramp(min(u, 1 - u), 0, 1 / 24)
    if edge < 1 or not k:
        base = np.zeros_like(target)
        track.sample_into(base, yaw, vertices, 0)
        # At the endpoints the historical torso and head have complementary
        # ownership cuts. A separately interpolated torso cannot meet the
        # moving jaw. Keep the registered collar until it reaches the key.
        if k:
            throat = ramp(x, 217, 235) * (1 - ramp(x, 281, 295)) * (1 - ramp(y, 422, 439))
            mix = s.resolved(edge, 1, throat)
        else:
            mix = edge * ramp(y, 436, 462)
        part = s.resolved(
            base[t : t + len(y), left : left + x.shape[1]], part, np.asarray(mix, dtype="f")[..., None]
        )
    if trace is not None:
        # Ordered surfaces do not cross except at the socket. Positive
        # depth points toward the camera. Keep full UV maps for nonlinear
        # zones where just the panel triangles cannot reproduce sampling.
        trace.update(
            coatXYZ=depth_strip(chart.rows, np.linspace(4, 2, cols.shape[1])),
            coatX=x,
            coatY=y,
            coatA=colors[0],
            coatB=colors[1],
            coatWeight=np.broadcast_to(w, x.shape),
            interior=interior,
            coat=part,
            rows=chart.rows,
        )
    s.over(dst, part)
    return float(np.min(np.diff(chart.rows[:, 1:]) / np.diff(a.rows[:, 1:]))), (part[..., 3], left, t)


# y, outside, near contour, sleeve median, inseam, buckle, gold stripe,
# clasp, far stripe, fold, outer edge, outside. S05 has no far hand.
# fmt: off
CUTS=np.array(...,float)
# fmt: on


def panels(track, k):
    if not k:
        return track.panels[:2]
    g, side = CUTS.copy()
    # The two columns beyond the far stripe are the G01 arm. Leave
    # enough off-silhouette space in the S05 chart for the real lining.
    side[:, -3] = np.maximum(side[:, -3], side[:, -4] + 12)
    side[:, -2] = side[:, -3] + 34
    return [s.Surface(g), s.Surface(side)]


def folded(u, cols, x, y):
    # The far sleeve is a separate interval. Its angular width contracts
    # as it passes behind the side, independently of the chest highlights.
    axis = cols[:, 7:8]
    far = ramp(x - axis, 1, 7)
    shoulder = 1 - ramp(y, 450, 485)
    phase = 0.49 - 0.08 * shoulder - 0.055 * ramp(axis - x, 20, 80)
    w = ramp(u, phase - 0.09, phase + 0.09)
    return s.resolved(w, 1, far * ramp(u, 0.05, 0.32) * ramp(y, 441, 473))


def pose_lining(yaw):
    u = (yaw - 45) / 45
    rows = np.array(s.SLEEVE_TARGET, float)
    rows[:, 1:] -= s.smooth(min(1, u / 0.83)) * np.array(...)[:, None]
    rows[3:6, 0] += 6 * u
    return rows


def depth_strip(rows, z):
    a = rows[:, 1:]
    return np.stack([a, np.broadcast_to(rows[:, :1], a.shape), np.broadcast_to(z, a.shape)], 2)


def lining(track, yaw, vertices, target, *, trace=None, pose=pose_lining):
    if not 45 < yaw < 90:
        return 1.0, None
    u = (yaw - 45) / 45
    rows = pose(yaw)
    dst, x, y, left, t = s.grid(track, yaw, vertices, target, (220, 392, 410, 626))
    sx, sy = track.sheet.inverse(s.Surface(rows), x, y)
    rgba = s.sample(track.hidden, 4 * sx, 4 * sy)
    # Shoulder socket crosses the coat's underfold. Positive z toward
    # camera. Resolve the cut before the legs and front panel are drawn.
    socket = np.interp(u, [0, 0.5, 1], [425, 431, 440])

    # Lining at -3, hem at -2, leg at 0, coat at 2..4.
    # The return of the shoulder fold is a slanted plane at the root.
    def return_depth(x, y):
        return -3 - (y - socket) * 0.25 - (x - rows[1, 3]) * 0.045

    dz = -3 - return_depth(x, y)
    reveal = ramp(u, 0, 0.12) * (1 - ramp(u, 0.75, 1))
    part = rgba * (reveal * np.clip(0.5 + dz, 0, 1))[..., None].astype("f")
    if trace is not None:
        trace.update(
            liningXYZ=depth_strip(rows, -3),
            socketXYZ=depth_strip(rows, return_depth(rows[:, 1:], rows[:, :1])),
            liningUV=np.dstack([4 * sx, 4 * sy]),
            liningRaw=rgba[..., 3],
            liningZ=dz,
            liningVisible=part[..., 3],
            liningRows=rows,
            liningX=x,
            liningY=y,
        )
    s.over(dst, part)
    return 1.0, (part[..., 3], left, t)


class Hem:
    """Project the existing backing seam under the near thigh."""

    def __init__(self, bound):
        self.bound = bound

    def __getattr__(self, key):
        return getattr(self.bound, key)

    def sample_into(self, target, yaw, vertices, backing_amount=0):
        v = vertices.copy()
        if 45 < yaw < 90:
            unit = self.points(yaw, s.ORIGIN, 620)
            scale = np.ptp(v[:, 1]) / np.ptp(unit[:, 1])
            # Two inner columns on the hip seam, taper at both endpoints.
            dx = 7 * ramp(yaw, 62, 85) * (1 - ramp(yaw, 88, 90))
            v[:, 0] += (
                dx
                * scale
                * ramp(unit[:, 0], 213, 242)
                * ramp(unit[:, 1], 521, 558)
                * (1 - ramp(unit[:, 1], 586, 618))
            )
        self.projected = v
        return self.bound.sample_into(target, yaw, v, backing_amount)
