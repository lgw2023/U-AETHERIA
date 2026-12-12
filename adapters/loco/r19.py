# Public history archive. Ellipses replace local character registration data.
"""Opt-in R19 binding. No dependency from the live renderer or the R18 binding."""

from functools import partial
import numpy as np

from . import r16_surfaces as s, r18_head, r18_cloth
from .r17_head import ramp, uvflow
from .turn_parts import premultiply

# y, outer fork, split, rear spine, rear trim, hood lip, inner lock, root.
# Two different painted tips terminate at y443 and y436. Continue the
# registered cross-section into the empty gap and the painted shoulder.
NAPE = np.array(
    ...,
    float,
)


FORK = np.array(
    ...,
    float,
)


class Nape:
    def __init__(self, refs, head, curve):
        self.curve = curve
        self.head = head
        self.charts = [s.Surface(m) for m in NAPE]
        self.paint = []
        self.fork = []
        for p, key in zip(head.patches[:2], ("E02", "G01"), strict=True):
            # The rectangular ownership partition crosses the downward
            # fork. Retrieve its free contour from the uncut artwork.
            a, b = np.floor(s.uv(p, 300, 375) + np.array(p.crop_origin)).astype(int)
            self.fork.append(
                (
                    premultiply(refs[key][b : b + 170, a : a + 330]).astype("f"),
                    np.array(p.crop_origin) - [a, b],
                )
            )
            # Take one uninterrupted native sample across the ownership cut.
            ox, oy = np.floor(s.uv(p, 110, 380) + np.array(p.crop_origin)).astype(int)
            u, v = s.uv(p, 0, 0) + np.array(p.crop_origin)
            self.paint.append(
                (
                    premultiply(refs[key][oy : oy + 180, ox : ox + 300]).astype("f"),
                    p.view.height / 620,
                    u - ox,
                    v - oy,
                )
            )

        yy, xx = np.mgrid[380:466, 110:255].astype("f")
        mid = s.Surface(NAPE.mean(0))
        paint = []
        for src, (tex, scale, dx, dy) in zip(self.charts, self.paint, strict=True):
            sx, sy = src.inverse(mid, xx, yy)
            paint.append(s.sample(tex, sx * scale + dx, sy * scale + dy))
        self.flow = uvflow(*paint)

    def sample(self, x, y, q, head, trace=None):
        u = s.tracking_weight(q / 45)
        chart = s.Surface(s.resolved(*NAPE, u))
        samples = []
        for i, (src, (tex, scale, dx, dy)) in enumerate(
            zip(self.charts, self.paint, strict=True)
        ):
            sx, sy = src.inverse(chart, x, y)
            mx, my = s.Surface(NAPE.mean(0)).inverse(chart, x, y)
            f = s.sample(self.flow[i], mx - 110, my - 380) * (1 - u if i else u)
            sx = sx - f[..., 0]
            sy = sy - f[..., 1]
            samples.append(s.sample(tex, sx * scale + dx, sy * scale + dy))
            if trace is not None:
                trace[str(i)] = np.dstack([sx, sy, samples[-1][..., 3]])
        # The right edge of the rear fork is free. The inner lock lies
        # on the hood. Both tracks use one cut on the projected contour.
        rim = s.resolved(
            np.interp(
                x, ..., ...
            ),
            np.interp(
                x, ..., ...
            ),
            u,
        )
        owner = y < rim
        if trace is not None:
            trace.update(rim=rim, head=owner, rows=chart.rows)
        return (
            r18_cloth.material(*samples, ramp(u, 0.26, 0.74), 1.0)
            * (owner == head)[..., None]
        )

    def draw(self, bound, head, yaw, vertices, target):
        q = yaw if head else np.interp(yaw, self.curve[:, 1], self.curve[:, 0])
        layer = np.zeros_like(target)
        ratio, _ = bound.sample_into(layer, yaw, vertices, 0)
        dst, x, y, l, t = s.grid(bound, yaw, vertices, target, (116, 386, 249, 460))
        w = (
            ramp(x, 116, 145)
            * (1 - ramp(x, 222, 249))
            * ramp(y, 386, 414)
            * (1 - ramp(y, 449, 460))
        )
        # Ease back to the unmodified neutral bindings.
        w *= ramp(min(q, 45 - q), 0, 3)
        part = layer[t : t + len(y), l : l + x.shape[1]]
        part[:] = s.resolved(part, self.sample(x, y, q, head), w[..., None])
        if head:
            # The opposite fork shares the same root/trim/spine contract.
            # Its curled tip is offset by twenty pixels between keys.
            _, x, y, l, t = s.grid(bound, yaw, vertices, target, (315, 382, 448, 451))
            u = s.tracking_weight(q / 45)
            chart = s.Surface(s.resolved(*FORK, u))
            pins = chart.sections(y[:, 0])
            samples = []
            for i, rows in enumerate(FORK):
                sx, sy = s.Surface(rows).inverse(chart, x, y)
                tex, offset = self.fork[i]
                if i:
                    # G01 already terminates inside the nape partition.
                    tex, offset = self.head.samples[i][..., :4], (0, 0)
                a, b = s.uv(self.head.patches[i], sx, sy)
                a, b = a + offset[0], b + offset[1]
                # Integrate the two native samples per projected pixel on
                # the narrow free end, including the interior return.
                ink = s.sample(tex, a, b)
                sub = (
                    sum(
                        s.sample(tex, a + dx, b + dy)
                        for dx in (-0.5, 0.5)
                        for dy in (-0.5, 0.5)
                    )
                    / 4
                )
                samples.append(s.resolved(ink, sub, ramp(y, 416, 428)[..., None]))
            take = (
                ramp(y, 382, 419)
                * ramp(x - pins[:, 1:2], -4, 4)
                * (1 - ramp(x - pins[:, 5:6], -8, 9))
            )
            take *= ramp(min(q, 45 - q), 0, 3)
            region = layer[t : t + len(y), l : l + x.shape[1]]
            region[:] = s.resolved(
                region, s.resolved(*samples, ramp(u, 0.28, 0.72)), take[..., None]
            )
        s.over(target, layer)
        return ratio, (layer[..., 3], 0, 0)


class Strands(r18_head.Strands):
    @staticmethod
    def progress(k, v):
        base = r18_head.Strands.progress(k, v)
        if k:
            return base + 0.18 * v**3 * (1 - v)
        return base - 0.022 * v * (1 - v) * np.sin(2 * np.pi * (v - 0.30))

    def fan(self, u, x, y):
        # Ease the rotation about the buried root before the tips roll
        # behind the cheek. Keep the same terminal poses and exit contract.
        return super().fan(u - 0.27 * u * (1 - u) ** 2, x, y)


def sleeve_pose(yaw):
    # Carry the cuff with the same angular match as the garment. Preserve
    # the socket depth, wrist identity, vertical motion and both endpoints.
    u = (yaw - 45) / 45
    v = min(1, u / 0.83)
    rows = r18_cloth.pose_lining(yaw)
    travel = 0.85 * (s.tracking_weight(v) - s.smooth(v))
    # R16's last two sections are also the rear drape behind leg.L.
    # Rotate about the cuff, preserving both backing sections exactly.
    rows[:5, 1:] -= travel * np.array(...)[:, None]
    return rows


def bind(rig, refs):
    tr = rig.renderer.tracks
    head, coat = tr["head"], tr["torso"]
    nape = Nape(refs, head, rig.visual_yaw["torso"])
    r18_head.bind(rig)
    from .r19_panels import Coat

    from .r16_assets import Bound

    # Capture the continuous R18 material before installing the late
    # garment. The original rig still points to the R16 alpha selector.
    early_coat = tr["torso"]
    tr["torso"] = Bound(coat.track, Coat(coat.track), early_coat.interval)
    tr["far-lining"].project = partial(r18_cloth.lining, pose=sleeve_pose)
    tr["head"].proxy = Strands(head)
    for name, bound in (("head", head), ("torso", early_coat)):
        tr[name] = Early(tr[name], partial(nape.draw, bound, name == "head"))
    return rig


class Early:
    def __init__(self, late, draw):
        self.late = late
        self.draw = draw

    def __getattr__(self, key):
        return getattr(self.late, key)

    def sample_into(self, target, yaw, vertices, backing_amount=0):
        if 0 < yaw < 45:
            return self.draw(yaw, vertices, target)
        return self.late.sample_into(target, yaw, vertices, backing_amount)
