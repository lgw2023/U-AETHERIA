# Public history archive. Ellipses replace local character registration data.
"""R19 registered sleeve and fastenings. Stage pixels. Near = anatomical R."""

import numpy as np
from . import r16_surfaces as s, r18_cloth as c
from .r17_head import ramp, uvflow

# Each section pairs the same physical pins. The side-view thumb is
# nearer the index finger. The two rightmost pins track the far fold,
# never the fingertips of the independently drawn left hand.
# y, outside, outer sleeve, wrist axis, inseam, near button, gold,
# pendant left, centre, right, far binding, far trim, outside
# fmt: off
PINS=np.array(...,float)
# fmt: on


class Coat:
    def __init__(self, track):
        self.track = track
        self.sources = [s.Surface(a) for a in PINS]
        self.mid = s.Surface(PINS.mean(0))
        yy, xx = np.mgrid[382:592, 132:430].astype("f")
        self.flow = uvflow(
            *[
                self.read(i, *src.inverse(self.mid, xx, yy))
                for i, src in enumerate(self.sources)
            ]
        )

    def read(self, i, x, y):
        return s.sample(self.track.cloth[i + 1], *s.uv(self.track.patches[i + 1], x, y))

    def __call__(self, track, yaw, vertices, target, *, trace=None):
        dst, x, y, l, t = s.grid(track, yaw, vertices, target, (132, 382, 429, 591))
        u = s.tracking_weight((yaw - 45) / 45)
        # Foreshortening about the sleeve pivot. Angular speed of the
        # contour falls as it reaches the side of the torso.
        u += 0.047 * np.sin(2 * np.pi * u)
        chart = s.Surface(s.resolved(*PINS, u))
        pins = chart.sections(y[:, 0])
        wrist, button, axis, edge = [pins[:, j : j + 1] for j in (3, 4, 7, 8)]
        mx, my = self.mid.inverse(chart, x, y)
        colors = []
        for i, src in enumerate(self.sources):
            sx, sy = src.inverse(chart, x, y)
            # The front hem rises only a few pixels between views.
            # Wrist travel must not stretch the lower placket with it.
            hem = ramp(x - wrist, -1, 19) * ramp(y, 515, 549)
            sy = s.resolved(sy, y + (1 - u if i else -u) * 2.5, hem)
            flow = s.sample(self.flow[i], mx - 132, my - 382)
            # Anchor the clasp, eyelet and buttons before correcting
            # smaller painted offsets. Never advect the free far sleeve.
            gain = (1 - u if i else u) * (1 - ramp(x - edge, 0, 12))
            sx = sx - gain * flow[..., 0]
            sy = sy - gain * flow[..., 1]
            if i:
                # S05 extends only as far as its own side silhouette.
                sx = np.where(
                    x > edge,
                    src.sections(np.interp(y[:, 0], chart.rows[:, 0], src.rows[:, 0]))[
                        :, 8:9
                    ]
                    + x
                    - edge,
                    sx,
                )
                rim = np.interp(
                    sy, ..., ...
                )
                outside = np.interp(sy, [405, 415, 430, 440], [281, 286, 296, 308])
            else:
                # Fold around the outer edge of the pendant, not its centre.
                turn = 0.79 * ramp(u, 0.1, 0.56) * (1 - ramp(y, 450, 485))
                sx += (
                    np.maximum(
                        0,
                        sx
                        - src.sections(
                            np.interp(y[:, 0], chart.rows[:, 0], src.rows[:, 0])
                        )[:, 8:9],
                    )
                    * turn
                    / (1 - turn)
                )
                rim = np.interp(
                    sy, ..., ...
                )
                outside = np.interp(
                    sy, ..., ...
                )
            pixels = self.read(i, sx, sy)
            trim = np.minimum(sx - rim, outside - sx)
            pixels *= s.resolved(np.clip(trim + 0.5, 0, 1), 1, ramp(sy, 433, 445))[
                ..., None
            ]
            colors.append(pixels)
            if trace is not None:
                trace[f"xy{i}"] = np.dstack([sx, sy])
        far = ramp(x - edge, 0, 7) * ramp(y, 442, 473)
        sleeve = (1 - ramp(x - wrist, -4, 6)) * ramp(y, 472, 505)
        phase = 0.475 - 0.08 * ramp(axis - x, 15, 80) + 0.15 * sleeve
        w = s.resolved(
            ramp(u, phase - 0.16, phase + 0.16), 1, far * ramp(u, 0.06, 0.19)
        )
        part = c.material(*colors, w, ramp(y, 421, 425) * (1 - ramp(y, 549, 553)))

        # Subcharts cover fasteners and their contiguous supporting paint.
        # At a silhouette turn one registration replaces the other along
        # the rolling edge. No transparent double exposure of the hardware.
        def patch(left, right, top, bottom):
            return (
                ramp(x - left, -3, 0)
                * (1 - ramp(x - right, 0, 3))
                * ramp(y, top - 3, top)
                * (1 - ramp(y, bottom, bottom + 3))
            )

        gem = patch(pins[:, 6:7] - 1, edge + 1, 438, 482)
        studs = patch(button - 7, button + 7, 493, 517)
        cuff = patch(135, wrist + 1, 526 + 7 * u, 575 + 10 * u)
        hood = patch(135, wrist + 2, 424, 481)
        # A single source pixel owns both the embedded fastener and
        # its fabric. Resolve ownership in local depth before sampling
        # this paint once. Unseen cloth behind the clasp is unknown.
        coverage = np.stack([hood, studs, gem, cuff])
        depths = np.array([3.5, 4.0, 5.0, 6.0])[:, None, None]
        z = np.where(coverage > 0, depths, 3.0)
        winner = z.argmax(axis=0, keepdims=True)
        front = np.take_along_axis(coverage, winner, axis=0)[0]
        z = z.max(axis=0)
        roll = s.resolved(axis, button, studs)
        roll = s.resolved(roll, pins[:, 2:3], np.maximum(cuff, hood))
        side = ramp(48 * (u - 0.62) + (x - roll) * 0.30, -2, 2)
        surf = c.material(*colors, side, 1.0)
        part = s.resolved(part, surf, front[..., None])
        q = np.interp(yaw, [45, 68.5, 90], [45, 67.5, 90])
        lip = c.collar(q, x)
        part *= s.resolved(
            1, ramp(y - lip, -9, -7), ramp(x, 221, 235) * (1 - ramp(x, 284, 302))
        )[..., None]
        k = ramp(min(u, 1 - u), 0, 1 / 24)
        if k < 1:
            base = np.zeros_like(target)
            track.sample_into(base, yaw, vertices, 0)
            throat = (
                ramp(x, 217, 235) * (1 - ramp(x, 281, 295)) * (1 - ramp(y, 422, 439))
            )
            part = s.resolved(
                base[t : t + len(y), l : l + x.shape[1]],
                part,
                s.resolved(k, 1, throat)[..., None],
            )
        # Keep R18's shared shoulder socket and upper collar. Switch
        # coordinates on the fabric under the fold, below the hair cut.
        collar_layer = np.zeros_like(target)
        c.garment(track, yaw, vertices, collar_layer)
        part = s.resolved(
            collar_layer[t : t + len(y), l : l + x.shape[1]],
            part,
            ramp(y, 426, 439)[..., None],
        )
        if trace is not None:
            trace.update(
                rows=chart.rows,
                weight=w,
                roll=side,
                gem=gem,
                studs=studs,
                cuff=cuff,
                coat=part,
                depth=z,
                first=colors[0],
                second=colors[1],
            )
        s.over(dst, part)
        return float(np.min(np.diff(chart.rows[:, 1:]) / np.diff(PINS[0, :, 1:]))), (
            part[..., 3],
            l,
            t,
        )
