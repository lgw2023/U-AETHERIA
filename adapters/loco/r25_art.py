# Public history archive. Ellipses replace local character registration data.
"""Opt-in C03 surfaces. All landmarks use the R21 stage or R16 quarter-UV."""

from functools import partial
from types import SimpleNamespace

import numpy as np

from . import r16_surfaces as s, r19, r21_art
from .r17_head import ramp

# Native left silhouette at ten pixel intervals in G01, G03 and S05.
# The contact above row 154 belongs exclusively to the existing crown.
EDGES = np.array(
    ...,
    float,
)


def arc(yaw, q):
    k = int(q >= 67.5)
    u = r19.Strands.progress(k, (q - 45) / 22.5 - k)
    y = np.arange(150, 271, 10)
    a, b = EDGES[k : k + 2]
    top = s.resolved(EDGES[0], EDGES[2], (yaw - 45) / 45)
    edge = s.resolved(top, s.resolved(a, b, u), ramp(y, 155, 250))

    def rows(line):
        return np.column_stack([y, line - 56, line, line + 10, np.full_like(y, 205)])

    return k, u, tuple(map(rows, (edge, a, b)))


def wrist(x, y, u):
    # The actual R16 cuff lip, between (1164,1478) and (1328,1382).
    # Pin the seam. The thumb remains outside the receding palm plane.
    lip = np.interp(x, [291, 305, 319, 332], [369.5, 360, 351.5, 345.5])
    palm = ramp(y - lip, 0, 27) * ramp(x, 278, 292) * (1 - ramp(y, 412, 430))
    roll = palm * ramp(x, 311, 338) * (4 * u * (1 - u))
    return x + (x - 320) * 0.095 * roll, y - (x - 320) * 0.055 * roll


def lining(t, yaw, vertices, target, *, project_hand=wrist, **_):
    if not 45 < yaw < 90:
        return 1.0, None
    u = (yaw - 45) / 45
    rows = r19.sleeve_pose(yaw)
    dst, x, y, left, top = s.grid(t, yaw, vertices, target, (220, 392, 410, 626))
    a, b = t.sheet.inverse(s.Surface(rows), x, y)
    sx, sy = project_hand(a, b, u)
    rgba = s.sample(t.hidden, 4 * sx, 4 * sy)
    socket = np.interp(u, [0, 0.5, 1], [425, 431, 440])
    dz = (y - socket) * 0.25 + (x - rows[1, 3]) * 0.045
    gain = ramp(u, 0, 0.12) * (1 - ramp(u, 0.75, 1)) * np.clip(0.5 + dz, 0, 1)
    part = rgba * gain[..., None]
    s.over(dst, part)
    return 1.0, (part[..., 3], left, top)


def crown(proxy, original, yaw, vertices, stage, mode):
    original(yaw, vertices, stage, mode)
    q = np.interp(yaw, proxy.track.curve[:, 1], proxy.track.curve[:, 0])
    if not 45 < q < 90:
        return
    k, u, (dst, a, b) = arc(yaw, q)
    region, x, y, _, _ = s.grid(proxy.track, yaw, vertices, stage, (70, 154, 205, 270))
    chart = s.Surface(dst)
    samples = []
    for i, rows in enumerate((a, b), k):
        sx, sy = s.Surface(rows).inverse(chart, x, y)
        samples.append(proxy.read(i, np.dstack([sx, sy])))
    w = ramp(y, 154, 165) * (1 - ramp(y, 242, 269)) * (1 - ramp(x, 160, 201))
    region[:] = s.resolved(region, s.resolved(*samples, u), w[..., None])


def bind(rig, study=False):
    tracks = rig.renderer.tracks
    head = tracks["head"]
    nape = head.draw.func.__self__
    original = SimpleNamespace(sample=nape.sample, paint=nape.paint)
    nape.sample = partial(r21_art.footprint, original)
    if study:
        head.proxy.render = partial(crown, head.proxy, head.proxy.render)
        tracks["far-lining"].project = lining
    return rig


ORDER = "QIGUANG-C03-R25-CHEST-ORNAMENT-G01-R01"
SHA = "c6da400855649071fc9dd9f092945eb6531ba8f1fc5f49784faebdfcf6f38af7"


def ornament(track, root):
    """Split G01 hardware along its painted border. Keep the side silhouette intact."""
    import cv2
    from PIL import Image
    from hashlib import sha256
    from .turn_parts import premultiply, unpremultiply

    file = root / (ORDER + ".jpeg")
    if sha256(file.read_bytes()).hexdigest() != SHA:
        raise ValueError("Unregistered garment")
    with Image.open(file) as im:
        if im.size != (1952, 2085) or im.format != "JPEG":
            raise ValueError("Wrong chest crop")
        cloth = np.asarray(
            im.convert("RGBA").resize((204, 218), Image.Resampling.LANCZOS)
        )
    x, y = np.array([478, 791]) - track.patches[1].crop_origin
    tile = unpremultiply(track.cloth[1][y : y + 218, x : x + 204])
    outline = ...
    alpha = np.zeros(tile.shape[:2], "uint8")
    cv2.fillPoly(alpha, [np.array(outline)], 255, lineType=cv2.LINE_AA)
    exposed = cv2.dilate(alpha, np.ones((7, 7), "uint8"))
    exposed[:51] = 0
    base = tile.copy()
    base[exposed > 0] = cloth[exposed > 0]
    metal = tile.copy()
    metal[..., 3] = alpha
    return tuple(premultiply(im).astype("f") for im in (base, metal))


def pendant(x, y, u, old, plates):
    # Differential foreshortening about the top pin, and a hinged
    # drop below the small ring. Resolve before the side coat crosses.
    x, y = x - 478, y - 791
    active = ramp(u, 0.04, 0.21) * (1 - ramp(u, 0.54, 0.69))
    if not active:
        return old
    w = (x > 80) & (x < 157) & (y > 45) & (y < 148)
    px, py = x[w], y[w]
    dx = (px - 121) * 0.095 * ramp(u, 0.14, 0.62) + np.maximum(py - 110, 0) * 0.112
    under = s.sample(plates[0], px[:, None], py[:, None])[:, 0]
    gold = s.sample(plates[1], (px + dx)[:, None], py[:, None])[:, 0]
    s.over(under, gold)
    old[w] = s.resolved(old[w], under, active)
    return old


def separate(track, root, *, side_read=None):
    from .r19_panels import Coat

    class Jewelled(Coat):
        def __call__(self, track, yaw, *args, **kw):
            u = s.tracking_weight((yaw - 45) / 45)
            self.turn = u + 0.047 * np.sin(2 * np.pi * u)
            return super().__call__(track, yaw, *args, **kw)

        def read(self, i, x, y):
            old = super().read(i, x, y)
            if i and side_read and hasattr(self, "turn"):
                return side_read(*s.uv(self.track.patches[2], x, y), self.turn, old)
            if i or not hasattr(self, "turn"):
                return old
            a, b = s.uv(self.track.patches[1], x, y)
            ox, oy = self.track.patches[1].crop_origin
            return pendant(a + ox, b + oy, self.turn, old, self.plates)

    # Reuse the registered residuals. Recomputing them after the split
    # would let the dangling metal move the button and collar field.
    old = track.late.project
    new = Jewelled.__new__(Jewelled)
    new.__dict__.update(vars(old))
    new.plates = ornament(old.track, root)
    track.late.project = new
    return new.plates
