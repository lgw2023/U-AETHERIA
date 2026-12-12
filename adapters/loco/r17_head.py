# Public history archive. Ellipses replace local character registration data.
"""Opt-in C03 right-turn test. Reference stage and pixel centres match R16.
Depth units are local ordering coordinates, not anatomical measurements.
"""

from hashlib import sha256
from time import perf_counter
import cv2
import numpy as np
from . import r16_surfaces as s
from .multiview import smooth
from .r17_depth import Sheet, depth_pair, raster

# Each row is y, backdrop, bob, ear, temple, outer lash, iris left,
# pupil, iris right, inner lash, bridge, far iris left/centre/right,
# far temple, silhouette, backdrop. Columns are shared, including the
# far aperture seam. S05 behind the bridge has no far-eye texture.

# fmt: off
GUIDES=np.array(...,dtype=float)
# fmt: on

# Indexed submeshes. Edges are references into the same vertex buffer.
PARTS = {
    "bob.R": ("R", 0, 11, 0, 3),
    "ear.R": ("R", 4, 10, 1, 3),
    "fringe": ("C", 0, 4, 3, 13),
    "lid.R": ("R", 3, 5, 3, 8),
    "iris.R": ("R", 4, 6, 5, 7),
    "bridge": ("C", 4, 7, 8, 10),
    "cheek.R": ("R", 6, 10, 3, 10),
    "lid.L": ("L", 3, 5, 9, 13),
    "iris.L": ("L", 4, 6, 10, 12),
    "temple.L": ("L", 4, 11, 13, 15),
    "star.L": ("L", 0, 3, 13, 15),
    "profile": ("C", 4, 10, 9, 15),
}
KEYS = ("G01", "G03", "S05")
ANGLES = (45, 67.5, 90)
Z = [-4, -3, -2, 2, 1, 1, 1, 1, 1, 2, 0, 0, 0, -1, -3, -4]


def chart(i):
    a = GUIDES[i]
    return np.stack(
        (a[:, 1:], np.broadcast_to(a[:, :1], a[:, 1:].shape), np.broadcast_to(Z, a[:, 1:].shape)), 2
    )


def texture(track, i):
    if i == 1:
        return track.g03, 1 / 0.196, np.array([-73, -42]) / 0.196, np.zeros(2)
    j = 1 if i == 0 else 2
    p = track.patches[j]
    scale = p.view.height / s.HEIGHT
    return (
        track.samples[j][..., :4],
        scale,
        np.asarray(p.view.anchor) - s.ORIGIN * scale,
        np.array(p.crop_origin),
    )


def ramp(x, lo, hi):
    return smooth(np.clip((x - lo) / (hi - lo), 0, 1))


def uvflow(a, b):
    """Paired registration in common chart space. Never filter the artwork."""
    model = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    model.setFinestScale(0)
    model.setVariationalRefinementIterations(8)

    def luma(im):
        g = cv2.cvtColor(im[..., :3], cv2.COLOR_RGB2GRAY) + 162 * (1 - im[..., 3] / 255)
        return g.clip(0, 255).astype("uint8")

    p, q = luma(a), luma(b)
    f = model.calc(p, q, None)
    g = model.calc(q, p, None)
    y, x = np.indices(p.shape, "f")

    def correct(f, g):
        err = np.linalg.norm(f + s.sample(g, x + f[..., 0], y + f[..., 1]), axis=2)
        conf = 1 - ramp(err, 0.5, 3)
        v = cv2.GaussianBlur(f * conf[..., None], (0, 0), 2.2)
        return v * np.minimum(1, 7 / np.maximum(np.linalg.norm(v, axis=2), 0.001))[..., None]

    return correct(f, g), correct(g, f)


class Head:
    profile_min = 285

    @staticmethod
    def progress(k, v):
        return (0.74 * v + 0.26 * v**3.35) if k else v + 0.38 * v * (1 - v)

    def finish(self, k, u, q, x, y, rgb, weight):
        return rgb, weight

    def __init__(self, bound):
        self.track = bound.track
        self.keys = [chart(i) for i in range(3)]
        self.textures = [texture(self.track, i) for i in range(3)]
        self.sheets = []
        for i, (tex, scale, offset, _) in enumerate(self.textures):
            xyz = self.keys[i]
            self.sheets.append(
                Sheet(
                    "head",
                    "C",
                    "neck",
                    (282, 408),
                    (45, 90),
                    (0.06, 16),
                    KEYS[i],
                    sha256(tex.tobytes()).hexdigest(),
                    ANGLES[i],
                    xyz[..., :2] * scale + offset,
                    xyz,
                    tuple(PARTS),
                )
            )
        self.flows = [self.register(k) for k in (0, 1)]

    def contract(self):
        result = []
        for i, key in enumerate(self.sheets):
            from dataclasses import replace

            for name, (side, r, b, left, h) in PARTS.items():
                if (i == 2 and name in ("lid.L", "iris.L", "temple.L", "star.L")) or (
                    i != 2 and name == "profile"
                ):
                    continue
                part = np.s_[r : b + 1, left : h + 1]
                sub = replace(
                    key,
                    semantic=name,
                    side=side,
                    parent="head",
                    joint=tuple(key.xyz[r, left, :2]),
                    span=(45, 67.5) if i == 0 else (67.5, 90) if i == 2 else (45, 90),
                    xyz=key.xyz[part],
                    uv=key.uv[part],
                    seams=np.arange(192).reshape(12, 16)[part].tolist(),
                )
                result.append(sub.contract())
        return result

    def read(self, i, xy):
        tex, scale, offset, crop = self.textures[i]
        uv = xy * scale + (offset - crop).astype("f")
        return s.sample(tex, uv[..., 0], uv[..., 1])

    def register(self, k):
        yy, xx = np.mgrid[148:449, 25:471].astype("f")
        mid = (self.keys[k] + self.keys[k + 1]) / 2
        images = [self.read(i, raster(mid, self.keys[i][..., :2], xx, yy)[0]) for i in (k, k + 1)]
        return uvflow(*images)

    def registered(self, k, u, mesh, x, y):
        # One lattice evaluation, native UV per source, independent residuals.
        attrs = np.dstack([v[..., :2] for v in self.keys[k : k + 2]])
        begin = perf_counter()
        pair, _ = raster(mesh, attrs, x, y)
        self.timing["vertices"] += perf_counter() - begin
        xy = (pair[..., :2] + pair[..., 2:]) / 2
        samples = []
        for i, h in enumerate((u, 1 - u)):
            flow = s.sample(self.flows[k][i], xy[..., 0] - 25, xy[..., 1] - 148)
            uv = pair[..., 2 * i : 2 * i + 2]
            # Differential of stage-to-source UV for the residual warp.
            dy, dx = np.gradient(uv, axis=(0, 1))
            adjust = dx * flow[..., 0:1] + dy * flow[..., 1:]
            samples.append(self.read(k + i, uv - h * adjust))
        # Material time belongs to local charts. Iris and lid share landmarks.
        line = np.stack([np.interp(y[:, 0], mesh[:, 0, 1], col) for col in mesh[:, :, 0].T], axis=1)

        def edge(j):
            return line[:, j : j + 1]

        eye = (x >= edge(3)) & (x < edge(8)) & (y > mesh[3, 0, 1] - 5) & (y < mesh[6, 0, 1] + 5)
        far = (x >= edge(9)) & (x < edge(13)) & (y >= mesh[3, 0, 1]) & (y < mesh[6, 0, 1] + 5)
        phase = np.where(
            x < edge(3),
            0.30 + 0.14 * ramp(y, 220, 410),
            np.where(y < mesh[3, 0, 1], 0.36 + 0.25 * ramp(x, 190, 355), 0.64),
        )
        phase = np.where(eye, 0.51, np.where(far, 0.57, phase))
        # Registered like surfaces resolve premultiplied coverage just once.
        weight = ramp(u, phase - 0.20, phase + 0.20).astype("f")
        if not k:
            # The far eyebrow in G01 is occluded by G03 fringe. It has no
            # paint correspondence. Move that boundary over the lid instead
            # of superimposing a second lash across the highlight.
            segment = ramp(x, edge(8), edge(9)) * (1 - ramp(x, edge(13), edge(14)))
            fringe = ramp(y, 234, 268) * (1 - ramp(y, mesh[5, 0, 1] - 4, mesh[5, 0, 1] + 1))
            bound = edge(14) - (edge(14) - edge(8)) * (u * 1.38 - 0.18)
            entering = ramp(x - bound, -3, 3)
            weight = s.resolved(weight, entering, segment * fringe).astype("f")
        # Disagreeing outlines cannot share optical coverage. At a disocclusion
        # advance the trim in chart space over a short interval. Never
        # average two displaced external silhouettes over a wide time window.
        aa, bb = (p[..., 3] for p in samples)
        trim = ramp(np.abs(aa - bb), 45, 190)
        sweep = 0.22 + 0.34 * ramp(y, 215, 430) + 0.07 * ramp(x, 200, 385)
        weight = s.resolved(weight, ramp(u, sweep - 0.025, sweep + 0.025), trim)
        color = s.resolved(*samples, weight[..., None])
        return color

    def occlusion(self, u, mesh, x, y):
        """Far G03 sheet rolls behind the S05 profile and fringe.
        The near eye is outside the overlap. No S05 far eye or star.
        """
        start = mesh[:, 9, 0]
        yy = mesh[:, 0, 1]
        # Differential parallax along the temple and jaw. The far iris
        # retains its dimensions even as the visible aperture disappears.
        sweep = np.array(...)
        far = self.keys[1].copy()
        far[:, :, 1] = mesh[:, :, 1]
        far[:, :, 0] += (start - self.keys[1][:, 9, 0] - u * sweep)[:, None]
        far[:, :, 2] = 0
        near = self.keys[2].copy()
        near[:, :, 1] = mesh[:, :, 1]
        near[:, :, 0] += (start - self.keys[2][:, 9, 0])[:, None]
        # Signed separations at vertices. Eyelid and cheek meet the fringe
        # at different depths. One local pixel is the crossing footprint.
        travel = np.array(...)
        front = start + u * travel
        near[:, :, 2] = front[:, None] - near[:, :, 0]
        timer = perf_counter()
        a, ok = self.sheets[1].project(far, 67.5 + 22.5 * u, x, y)
        b, cover = self.sheets[2].project(near, 67.5 + 22.5 * u, x, y)
        self.timing["vertices"] += perf_counter() - timer
        timer = perf_counter()
        f = s.sample(self.textures[1][0], a[..., 0], a[..., 1]) * ok[..., None]
        a[..., :2] = a[..., :2] * 0.196 + [73, 42]
        ox, oy = self.textures[2][3]
        n = s.sample(self.textures[2][0], b[..., 0] - ox, b[..., 1] - oy) * cover[..., None]
        self.timing["sample"] += perf_counter() - timer
        timer = perf_counter()
        # The profile is a new surface, initially outside the visible cut.
        # Its underside must not fill the native holes of the far bob.
        n *= np.clip(b[..., 2:3] + 0.5, 0, 1)
        rgb, (vf, vn) = depth_pair(f, a[..., 2], n, b[..., 2], ids=("far", "profile"), footprint=1)
        seam = np.interp(y[:, 0], yy, start)[:, None]
        own = np.clip(x - seam + 0.5, 0, 1)

        aperture = (a[..., 0] >= 343) & (a[..., 0] <= 357) & (a[..., 1] >= 320) & (a[..., 1] <= 350)
        star = (a[..., 0] >= 364) & (a[..., 1] < 295) & (f[..., 0] > 155) & (f[..., 0] > 1.35 * f[..., 2])
        self.visibility = dict(
            far=float((vf * own).sum() / 255),
            profile=float((vn * own).sum() / 255),
            farEye=float((vf * own * aperture).sum() / 255),
            starGold=float((vf * own * star).sum() / 255),
            behindNose=float(((f[..., 3] - vf) * aperture * own).sum() / 255),
        )
        self.timing["depth"] += perf_counter() - timer
        self.projected = (far, near)
        return rgb, own.astype("f")

    def render(self, yaw, vertices, stage, mode):
        """B overlays only the local crossing on R16. C replaces the
        corresponding interior UV evaluation, keeping the same crossing."""
        self.visibility = {}
        self.timing = dict(vertices=0.0, depth=0.0, sample=0.0)
        self.projected = None
        dst, x, y, left, top = s.grid(self.track, yaw, vertices, stage, (26, 149, 468, 448))
        q = float(np.interp(yaw, self.track.curve[:, 1], self.track.curve[:, 0]))
        k = int(q >= 67.5)
        v = (q - 45) / 22.5 - k
        # Decelerate the orbit as projected lateral travel decreases.
        u = self.progress(k, v)
        mesh = (1 - u) * self.keys[k] + u * self.keys[k + 1]
        self.mesh = mesh
        if q <= 45 or q >= 90:
            return
        if mode == "C":
            timer = perf_counter()
            rgb = self.registered(k, u, mesh, x, y)
            self.timing["sample"] += perf_counter() - timer - self.timing["vertices"]
        else:
            rgb = dst.copy()
        if k:
            region = np.s_[:, int(np.searchsorted(x[0], self.profile_min)) :]
            pixels, own = self.occlusion(u, mesh, x[region], y[region])
            rgb[region] = s.resolved(rgb[region], pixels, own[..., None])
        # Keep the frozen crown and the existing collar ownership partition.
        bands = self.track.charts
        neckRows = (1 - u) * bands[k].rows + u * bands[k + 1].rows
        cuts = s.Surface(neckRows).sections(y[:, 0])
        neck = (x >= cuts[:, 2:3] + 16) & (x < cuts[:, 10:11])
        w = (
            ramp(y, 155, 205 - 40 * ramp(x, 327, 359))
            * (1 - ramp(y, 437, 449))
            * np.where(neck, 1 - ramp(y, 410, 416), 1)
        )
        rgb, w = self.finish(k, u, q, x, y, rgb, w)
        dst[:] = s.resolved(dst, rgb, w.astype("f")[..., None])


class Candidate:
    """Bind only on private offline rigs. Crown, sleeve, feet and planner untouched."""

    def __init__(self, bound):
        self.bound = bound
        self.proxy = Head(bound)

    def __getattr__(self, key):
        return getattr(self.bound, key)

    def sample_into(self, target, yaw, vertices, backing_amount=0):
        if not 45 < yaw < 90:
            return self.bound.sample_into(target, yaw, vertices, backing_amount)
        layer = np.zeros_like(target)
        ratio, _ = self.bound.sample_into(layer, yaw, vertices, backing_amount)
        self.proxy.render(yaw, vertices, layer, "C")
        s.over(target, layer)
        return ratio, (layer[..., 3], 0, 0)
