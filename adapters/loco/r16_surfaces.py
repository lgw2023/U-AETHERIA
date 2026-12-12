# Public history archive. Ellipses replace local character registration data.
"""Offline R16 surface coordinates. Landmarks use the 620px reference stage."""

from hashlib import sha256

import cv2
import numpy as np
from PIL import Image

from .multiview import smooth, tracking_weight
from .turn_parts import premultiply

ORIGIN = np.array((282.0, 680.0))
HEIGHT = 620.0
REFERENCES = {
    "HEAD-R67-G03": "770a53181ee454941f748f0df9df912bf63805162987bd6d9aff63651e946a3e",
    "FAR-SLEEVE-G01": "8e5c2c761e5530c7ffbc59e37799908071fdeecd7ec3bd7be6097881d665c689",
}


def original(directory, name):
    path = directory / f"QIGUANG-C03-R16-{name}-R01.png"
    if sha256(path.read_bytes()).hexdigest() != REFERENCES[name]:
        raise ValueError(f"Unregistered R16 bytes for {name}")
    with Image.open(path) as image:
        if image.mode != "RGBA" or image.size != (1752, 2336) or image.getextrema()[3] != (0, 255):
            raise ValueError("Expected transparent Gemini PNG")
        return np.asarray(image)


def grid(track, yaw, vertices, target, box):
    """Recover stage transform from the shared attachment, including the moving root."""
    unit = track.points(yaw, ORIGIN, HEIGHT)
    scale = np.ptp(vertices[:, 1]) / np.ptp(unit[:, 1])
    shift = vertices[0] - scale * unit[0]
    a, b = np.asarray(box).reshape(2, 2) * scale + shift
    x, y = np.maximum(0, np.floor(a).astype(int))
    r, s = np.minimum(target.shape[1::-1], np.ceil(b).astype(int))
    yy, xx = np.mgrid[y:s, x:r].astype(np.float32)
    return (target[y:s, x:r], (xx - shift[0]) / scale, (yy - shift[1]) / scale, int(x), int(y))


def over(dst, src):
    dst *= 1 - src[..., 3:] / 255
    dst += src


def sample(tex, u, v):
    return cv2.remap(tex, u.astype(np.float32), v.astype(np.float32), cv2.INTER_LINEAR)


def uv(patch, xx, yy):
    scale = patch.view.height / HEIGHT
    x, y = np.asarray(patch.view.anchor) - patch.crop_origin - ORIGIN * scale
    return xx * scale + x, yy * scale + y


# Crown seats (center of the buried root) and the bend's stem axis, in source px.
# The arch changes projection parity. Keep its two painted sides on separate
# sheets through the edge-on pose instead of interpolating opposite silhouettes.
STEM = ...
SEATS = np.array(((535, 198), (610, 216)))


def crown_seat(u):
    # Calibrated G01 and G02 source anchors projected on the same stage.
    seats = ORIGIN + (SEATS - [[576, 1326], [605.5, 1324]]) * HEIGHT / 1241
    return (1 - u) * seats[0] + u * seats[1] + [0.0, 12 * u * (1 - u)]


def arch(track, yaw, vertices, target, *, projection=None):
    dst, x, y, left, top = grid(track, yaw, vertices, target, (201, 48, 353, 150))
    u = tracking_weight((yaw - 45) / 22.5)
    pivots = [
        ORIGIN + (p - patch.view.anchor) * HEIGHT / patch.view.height
        for p, patch in zip(SEATS, track.patches[1:3], strict=True)
    ]
    seat = crown_seat(u)
    # Seat follows the crown, with a deeper insertion during foreshortening.
    bend = 4 * u * (1 - u)

    width = 1 - 0.74 * bend**2
    if projection is not None:
        width, x = projection(width, x, y, seat, bend)
    part = np.zeros_like(dst)
    side = smooth(np.clip((u - 0.483) / 0.034, 0, 1))
    for i, amount in enumerate((1 - side, side)):
        if not amount:
            continue
        patch = track.patches[i + 1]
        scale = patch.view.height / HEIGHT
        top_y = pivots[i][1] + ([85, 84][i] - SEATS[i, 1]) / scale
        top_dst = (1 - u) * 61 + u * 62
        row = SEATS[i, 1] + (y - seat[1]) * scale * (pivots[i][1] - top_y) / (seat[1] - top_dst)
        # Align the two stem center lines before the narrow tip turns behind it.
        axis = np.interp(row[:, 0], *np.asarray(STEM[i]).T)[:, None]
        center = SEATS[i, 0] + (1 - bend**3) * (axis - SEATS[i, 0])
        col = axis + ((x - seat[0]) * scale - (center - SEATS[i, 0])) / width
        # Integrate native texels across the projected pixel footprint.
        # A single center tap aliases the foreshortened one-pixel tip.
        taps = (np.arange(5) + 0.5) / 5 - 0.5
        footprint = smooth(min(1, bend * 4)) * scale / width
        ink = sum(
            sample(
                track.samples[i + 1][..., :4],
                col - patch.crop_origin[0] + offset * footprint,
                row - patch.crop_origin[1],
            )
            for offset in taps
        ) / len(taps)
        tip = np.clip(0.5 + (4 + 91 * (1 - bend**6) - np.abs(x - seat[0])) / 2, 0, 1)
        # Foreshortening hides the free tip behind the bend. Restrict
        # visibility along the tip (never the stem) in native coordinates.
        lateral = (col - axis) * (1 - 2 * i)
        exposed = smooth(np.clip((0.93 - bend) / 0.23, 0, 1))
        lip = 108 + exposed * 40
        occlusion = smooth(np.clip((row - lip) / 9, 0, 1)) * smooth(np.clip((lateral - 39) / 27, 0, 1))
        part += amount * ink * (tip * (1 - occlusion))[..., None]
    over(dst, part)
    return width * (np.ptp(vertices[:, 1]) / np.ptp(track.patches[1].vertices[:, 1])) ** 2, (
        part[..., 3],
        left,
        top,
    )


class Surface:
    """Welded row strip with its own interior UVs, independent of the coarse mesh."""

    def __init__(self, rows):
        self.rows = np.asarray(rows, float)
        if (np.diff(self.rows[:, 0]) <= 0).any() or (np.diff(self.rows[:, 1:]) <= 0).any():
            raise ValueError("Surface folded")

    def sections(self, ys):
        return np.stack([np.interp(ys, self.rows[:, 0], x) for x in self.rows[:, 1:].T], axis=1)

    def inverse(self, target, x, y):
        sy = np.interp(y[:, 0], target.rows[:, 0], self.rows[:, 0])
        src = self.sections(sy)
        dst = target.sections(y[:, 0])
        sx = np.stack([np.interp(x[0], d, s) for d, s in zip(dst, src, strict=True)])
        return sx, np.broadcast_to(sy[:, None], x.shape)


def resolved(a, b, t):
    """Resolve mutually exclusive coverage once, before source-over with other layers."""
    return a * (1 - t) + b * t


# Stage-space columns follow the nape, ear, fringe, near eyelid / iris,
# nasal bridge, far aperture, cheek and far hair. Rows mark brow, upper and
# lower lid, nose, lip and jaw. G03 coordinates use 28% of native resolution.
FACE = ...


def head_charts():
    g, mid, side = map(lambda rows: np.array(rows, float), FACE)
    mid[:, 1] = -10
    mid[:, 0] = 42 + 0.70 * mid[:, 0]
    mid[:, 1:] = 73 + 0.70 * mid[:, 1:]
    return [Surface(rows) for rows in (g, mid, side)]


# Each domain owns its interior subdivisions. Adjacent edges are shared by index.
DOMAINS = {
    "rear-hair": (0, 3),
    "fringe": (3, 12),
    "eye.R": (3, 7),
    "nose-mouth": (6, 8),
    "eye.L": (8, 11),
    "profile": (12, 13),
}


def face_maps(charts, k, u, x, y):
    a, b = charts[k : k + 2]
    rows = (1 - u) * a.rows + u * b.rows
    # At the profile the bridge advances in front of the far lid. Its *visible*
    # strip shrinks to a subpixel before the S05 cheek takes ownership.
    if k:
        v = smooth(min(1, u / 0.56)) * smooth(min(1, (1 - u) / 0.44))
        aperture = rows[3:8, 9:13]
        edge = rows[3:8, 9:10].copy()
        aperture[:] = aperture * (1 - v) + v * (edge + np.array([0, 1, 2, 6]))
    target = Surface(rows)
    # Independent vertex subsets share only perimeter landmarks. The upper
    # portion is a separate hair surface and terminates on the lash line.
    charts_uv = []
    for source in (a, b):
        sx, sy = source.inverse(target, x, y)
        for name, (start, end) in DOMAINS.items():
            band = {
                "rear-hair": slice(0, 11),
                "fringe": slice(0, 4),
                "profile": slice(3, 11),
                "nose-mouth": slice(3, 11),
            }.get(name, slice(3, 9))
            cols = [0, *range(start + 1, end + 2)]
            src = source.rows[band, cols].copy()
            dst = rows[band, cols].copy()
            turn = np.sin(np.pi * u)
            if name == "rear-hair":
                dst[1:-1, 2] -= 3 * turn
            if name == "fringe":
                dst[2, 3:-1] += 1.5 * turn
            if name == "nose-mouth":
                # The nose projects forward while the cheek turns away.
                dst[3:6, 2] += np.minimum(1.2 * turn, (dst[3:6, 3] - dst[3:6, 2]) * 0.35)
            if name == "eye.L" and k and source is a:
                # Clip in source space too: the opposite side of the iris
                # passes behind the face instead of squeezing it to a line.
                src[1:4, 2:-1] -= (src[1:4, 2:-1] - src[1:4, 1:2]) * v * 0.32
            if name == "eye.R":
                # Preserve the pupil center as the near eyelid foreshortens.
                dst[1:4, 3] += np.sin(np.pi * u) * 0.7
            section = Surface(dst)
            active = (y[:, 0] >= dst[0, 0]) & (y[:, 0] < dst[-1, 0])
            if not active.any():
                continue
            edge_x = section.sections(y[active, 0])
            owned = (x[active] >= edge_x[:, :1]) & (x[active] < edge_x[:, -1:])
            projected, _ = Surface(src).inverse(section, x[active], y[active])
            sx[active] = np.where(owned, projected, sx[active])
        charts_uv.append((sx, sy))
    return target, charts_uv


def paint_head(track, yaw, vertices, target):
    # R15 upper crown is authoritative, including its exact G02 connection.
    base = np.zeros_like(target)
    ratio, _ = track.sample_into(base, yaw, vertices, 0)
    dst, x, y, left, t = grid(track, yaw, vertices, target, (30, 48, 469, 462))
    old = base[t : t + len(y), left : left + x.shape[1]]
    yaw = float(np.interp(yaw, track.curve[:, 1], track.curve[:, 0]))
    if yaw < 45:
        # The exclusive E02 tuft cut also owns a one-pixel crown arc.
        # Underlay the *actual* FringeCrown seat throughout this interval.
        u = tracking_weight(yaw / 45)
        strength = smooth(min(1, u * 12, (1 - u) * 12))
        dx = x - 268 - 6 * u
        strip = sample(track.early, 107 + 2 * dx, 2 * (y - 115.5 - 0.6 * u))
        old += (
            strip
            * (1 - old[..., 3:] / 255)
            * (
                strength * smooth(np.clip((19 - np.abs(dx)) / 6, 0, 1)) * smooth(np.clip((131 - y) / 6, 0, 1))
            )[..., None]
        )
        # Seat the shaft on the neighboring intact arc, including the
        # left rim of the E02 cut. Underpaint stays behind both pieces.
        offset = x - (236 + 25 * u)
        arc = sample(track.crown, 135 + 5 * offset, 43 + 5 * (y - 118))
        old += (
            arc
            * (1 - old[..., 3:] / 255)
            * (
                strength
                * smooth(np.clip((20 - np.abs(offset)) / 6, 0, 1))
                * smooth(np.clip((132 - y) / 6, 0, 1))
            )[..., None]
        )
        over(dst, old)
        return ratio, (old[..., 3], left, t)
    if yaw < 67.5:
        u = tracking_weight((yaw - 45) / 22.5)
        # Same seat curve as the independent tuft. The donor is below
        # the actual hair, and never covers any visible landmark paint.
        crown_x = crown_seat(u)[0] - (6.5 + 12.75 * u)
        reveal = smooth(min(1, 8 * u, 8 * (1 - u)))
        arc = sample(track.crown, (x - crown_x) * 4 + 135, (y - (118 + 2 * u)) * 5 + 43)
        arc *= (reveal * smooth(np.clip((138 - y) / 7, 0, 1)))[..., None]
        old += (
            arc * (1 - old[..., 3:] / 255) * smooth(np.clip((31 - np.abs(x - crown_x)) / 9, 0, 1))[..., None]
        )
    k = int(yaw >= 67.5)
    u = tracking_weight((yaw - 45) / 22.5 - k)
    chart, maps = face_maps(track.charts, k, u, x, y)
    colors = []
    for index, (sx, sy) in enumerate(maps, k):
        if index == 1:
            colors.append(sample(track.g03, (sx - 73) / 0.196, (sy - 42) / 0.196))
        else:
            i = 1 if index == 0 else 2
            colors.append(sample(track.samples[i][..., :4], *uv(track.patches[i], sx, sy)))
    a, b = colors
    cuts = chart.sections(y[:, 0])
    # A single active texture within each eye. The neighboring painted
    # hair, skin and jaw enter through the same moving silhouette.
    near = (x >= cuts[:, 3:4]) & (x < cuts[:, 7:8])
    face = (y >= chart.rows[2, 0] - 12) & (y <= chart.rows[9, 0] + 8)
    gate = smooth(np.clip((u - 0.40) / 0.20, 0, 1))
    # Move the cut along the cheek, outside the near iris.
    threshold = np.where(near, 0.5, 0.5 + 0.025 * np.clip((x - cuts[:, 7:8]) / 30, -1, 1))
    ownership = (u >= threshold).astype(np.float32)
    # One piece of paint per aperture. Outside the eyes use the paired
    # registration for the surrounding skin and hair.
    skin = (
        (x >= cuts[:, 3:4]) & (x < cuts[:, 11:12]) & (y >= chart.rows[3, 0] - 2) & (y <= chart.rows[6, 0] + 2)
    )
    if k:
        # The whole bridge, jaw and far silhouette share the profile boundary.
        skin |= (x >= cuts[:, 6:7]) & face
        ownership = np.where(x >= cuts[:, 6:7], float(u >= 0.49), ownership)
    else:
        skin |= (x >= cuts[:, 7:8]) & (x < cuts[:, 11:12]) & face
    amount = np.where(skin, ownership, gate)[..., None].astype(np.float32)
    pixels = resolved(a, b, amount)
    # Clip the donor neck to the registered collar; no skin over the coat.
    neckline = smooth(np.clip((416 - y) / 6, 0, 1))
    under_chin = (x >= cuts[:, 2:3] + 16) & (x < cuts[:, 10:11]) & (y > 403)
    blend = smooth(np.clip((y - 155) / 50, 0, 1)) * np.where(under_chin, neckline, 1)
    blend *= smooth(np.clip((449 - y) / 12, 0, 1))
    blend *= smooth(min(1, (90 - yaw) * 2, (yaw - 45) * 2))
    pixels = resolved(old, pixels, blend[..., None].astype(np.float32))
    over(dst, pixels)
    return ratio, (pixels[..., 3], left, t)


# Shared subdivisions at hood, shoulder flap, near/far sleeve roots, placket,
# pairs of gold fasteners, waist and split hem. All panels read one source.
COAT = ...


def cloth_sources(track, refs, owners):
    from .r14_assets import ART_IDS, OWN_ORDER

    result = []
    for key, patch in zip(ART_IDS, track.patches, strict=True):
        ox, oy = patch.crop_origin
        h, w = patch.pixels.shape[:2]
        rows, cols = np.mgrid[oy : oy + h, ox : ox + w]
        sx = (cols - patch.view.anchor[0]) * HEIGHT / patch.view.height + ORIGIN[0]
        sy = (rows - patch.view.anchor[1]) * HEIGHT / patch.view.height + ORIGIN[1]
        # Let actual source color span the ownership cut into the shorts,
        # sleeve cuffs and collar. Keep the leg band and lining in depth order.
        own = owners[key][oy : oy + h, ox : ox + w]
        front = np.isin(own, [OWN_ORDER.index(n) + 1 for n in ("torso", "sleeve.L", "sleeve.R")])
        if key == "G01":
            base = np.interp(
                sx, ..., ...
            )
            front |= (sy > 520) & (sy <= base)
        else:
            front |= (sy > 518) & (sy < 564) & (sx > 228) & (sx < 321)
        # Exclude the neighboring hair tufts assigned to the rectangular
        # shoulder crop. They follow the head motion, not the buckle.
        front &= (sy > 445) | ((sx > 183) & (sx < (354 if key != "S05" else 318)))
        if key == "G01":
            front &= ~((sx > 343) & (sy < 441))
        front |= (sy >= 405) & (sy <= 450) & (sx >= 218) & (sx < (324 if key != "S05" else 309))
        if key == "G01":
            front |= (sx < 207) & (sy > 530) & (sy < 571)
            front |= (sx > 324) & (sx < 351) & (sy > 524) & (sy < 560)
        rgba = np.where(front[..., None], refs[key][oy : oy + h, ox : ox + w], 0)
        result.append(premultiply(rgba).astype(np.float32))
    return result


def garment(track, yaw, vertices, target):
    dst, x, y, left, t = grid(track, yaw, vertices, target, (132, 382, 429, 591))
    k, v = track.locate(yaw)
    u = tracking_weight(v)
    a, b = track.panels[k : k + 2]
    rows = (1 - u) * a.rows + u * b.rows
    chart = Surface(rows)
    colors = []
    for j, src in enumerate((a, b), k):
        sx, sy = src.inverse(chart, x, y)
        colors.append(sample(track.cloth[j], *uv(track.patches[j], sx, sy)))
    # Retire the far-arm region from the common surface only once the
    # underdrawing is in place. The shared shoulder target remains continuous.
    w = smooth(np.clip((u - 0.38) / 0.24, 0, 1))
    if k:
        seam = chart.sections(y[:, 0])[:, 9:10] + np.clip((460 - y) / 3, 0, 12)
        far = smooth(np.clip((x - seam + 3) / 7, 0, 1))
        w = w + (1 - w) * smooth(min(1, u / 0.29)) * far
    part = resolved(*colors, np.asarray(w, dtype=np.float32)[..., None])
    # No hard vertical cut in front of the far sleeve. The original
    # G01 flap and the S05 side share the same shoulder landmarks.
    if k:
        high = smooth(np.clip((480 - y) / 35, 0, 1))[..., None]
        part = resolved(part, resolved(*colors, smooth(np.clip((u - 0.38) / 0.24, 0, 1))), high)
        # Project the far shoulder under the top fold instead of retaining
        # its outer contour when the camera reaches the side.
        wside = smooth(np.clip((u - 0.425) / 0.15, 0, 1))
        part = resolved(part, colors[1], wside)
    # Preserve the independently tracked R15 shoulder seam above the new
    # placket where the strip would clip the adjoining hair ownership.
    if not k:
        base = np.zeros_like(target)
        track.sample_into(base, yaw, vertices, 0)
        cap = smooth(np.clip((462 - y) / 26, 0, 1))[..., None]
        part = resolved(part, base[t : t + len(y), left : left + x.shape[1]], cap)
    # Inside the opaque coat use the registered source surface that
    # reaches the seam. Do not source-over fractional complements.
    middle = (
        (x > chart.sections(y[:, 0])[:, 3:4]) & (x < chart.sections(y[:, 0])[:, 9:10]) & (y > 421) & (y < 553)
    )
    opaque = np.where(colors[0][..., 3:] >= colors[1][..., 3:], colors[0], colors[1])
    part = np.where(
        middle[..., None]
        & (part[..., 3:] < 254)
        & (opaque[..., 3:] > 254)
        & (colors[0][..., 3:] > 128)
        & (colors[1][..., 3:] > 128),
        opaque,
        part,
    )
    edge = smooth(min(1.0, u * 24, (1 - u) * 24))
    if edge < 1:
        base = np.zeros_like(target)
        track.sample_into(base, yaw, vertices, 0)
        part = resolved(base[t : t + len(y), left : left + x.shape[1]], part, edge)
    over(dst, part)
    return float(np.min(np.diff(rows[:, 1:]) / np.diff(a.rows[:, 1:]))), (part[..., 3], left, t)


# G01-R01 is a single continuous far panel. Coordinates are on a 1:4 proof.
# Only the hidden surface is behind the coat and legs. No near-side substitution.
SLEEVE_UV = ...
SLEEVE_TARGET = ...


def sleeve(track, yaw, vertices, target):
    if not 45 < yaw < 90:
        return 1.0, None
    dst, x, y, left, t = grid(track, yaw, vertices, target, (220, 392, 410, 626))
    u = (yaw - 45) / 45
    rows = np.array(SLEEVE_TARGET, float)
    # Project the shoulder toward the spine; the distal sleeve travels farther.
    rows[:, 1:] -= smooth(min(1, u / 0.83)) * np.array(...)[:, None]
    rows[3:6, 0] += 6 * u
    sx, sy = track.sheet.inverse(Surface(rows), x, y)
    part = sample(track.hidden, 4 * sx, 4 * sy)
    # The inner part lies behind the body, the outer fold behind the near coat.
    reveal = smooth(min(1, u / 0.12)) * smooth(min(1, (1 - u) / 0.25))
    part *= reveal * smooth(np.clip((y - 424) / 12, 0, 1))[..., None]
    over(dst, part)
    return 1.0, (part[..., 3], left, t)
