# Public history archive. Ellipses replace local character registration data.
"""Offline C03-R18 fan, temple and neckline. Coordinates refer to the 620 px stage."""

from functools import partial
from time import perf_counter
import numpy as np
from . import r16_surfaces as s
from .r16_assets import Bound
from .r17_depth import depth_pair
from .r17_head import Head, Candidate, ramp
from .r18_cloth import collar

# Root to tip. Each row is y, left trim, spine, right trim. Transparent
# intervals inside the outer loop come from native coverage, never a hull.
LOCKS = ...


def projection(width, x, y, seat, bend):
    # Projected stem has a finite transverse radius even edge-on. Keep
    # the insertion and tip sorting from R16. Curve only the free shaft.
    height = np.clip((seat[1] - y) / 58, 0, 1)
    bow = 8 * bend**5 * np.sin(1.18 * np.pi * height) * height
    return width + 0.083 * bend**6, x - bow


def tuft(bound):
    return Bound(bound.track, partial(s.arch, projection=projection), bound.interval)


def vertices(name):
    index, z, rows = LOCKS[name]
    a = np.array(rows, float)
    return np.stack((a[:, 1:], np.broadcast_to(a[:, :1], a[:, 1:].shape), np.full_like(a[:, 1:], z)), 2)


def fan_pose(i, u):
    # Project about the buried roots. The split G01 tips go up behind
    # the shorter G03 fan. No surface pair at the two free ends.
    xyz = vertices(("fan.long.L", "fan.short.L")[i])
    x, y = xyz[..., 0], xyz[..., 1]
    if i == 0:
        x -= u * (52 + 0.30 * (x - 390) + 0.38 * (y - 370))
        y -= u * (10 + 0.49 * (y - 370))
    else:
        x += (1 - u) * (49 + 0.13 * (x - 367))
        y -= (1 - u) * (0.45 * (y - 380) + 36 * (1 - u) ** 2 + 6)
    return xyz


def line(y, points):
    return np.interp(y, *np.array(points).T).astype("f")


def temple_shift(u, y):
    # Additional parallax outside the far lid. The visible outer contour
    # clears the bridge before the upper fringe and star leave the frame.
    return line(y, ...) * ramp(
        u, 0, 0.55
    )


class Strands(Head):
    profile_min = 265

    def __init__(self, bound, neck=True):
        super().__init__(bound)
        self.neck = neck
        self.fields = {}

    @staticmethod
    def progress(k, v):
        u = Head.progress(k, v)
        if k:
            return 0.581 * v + 0.419 * v**3.95 + 0.035 * np.sin(2 * np.pi * v) * v * (1 - v)
        return u + 0.37 * v * (v - 0.5) * (v - 1) - 0.027 * v * (1 - v) - 0.012 * np.sin(np.pi * v) ** 2

    def contract(self):
        from dataclasses import replace

        result = super().contract()
        for name, (i, z, _) in LOCKS.items():
            xyz = vertices(name)
            _, scale, offset, _ = self.textures[i]
            span = (45, 67.5) if not i else (45, 90)
            sub = replace(
                self.sheets[i],
                semantic=name,
                side="L",
                parent="bob",
                joint=tuple(xyz[0, 1, :2]),
                xyz=xyz,
                uv=xyz[..., :2] * scale + offset,
                span=span,
                seams=(
                    "fringe",
                    "jaw",
                    "neck",
                    "hood",
                    "temple.edge.L" if name.startswith("fan") else "fan.short.L",
                ),
            )
            result.append(
                dict(
                    **sub.contract(),
                    axisColumn=1,
                    tip=xyz[-1, 1].tolist(),
                    blockedBy=["jaw", "profile", "neck", "hood"] + (["fan.short.L"] if not i else []),
                )
            )
        return result

    def fan(self, u, x, y):
        # Affine extension through the root, clipped to the source jaw by
        # the shared depth cut below. Native alpha owns the free contour.
        out = []
        self.fans = []
        for i in range(2):
            pose = fan_pose(i, u)
            self.fans.append(pose)
            src = vertices(("fan.long.L", "fan.short.L")[i])
            dy = (src[-1, 1, 1] - src[0, 1, 1]) / (pose[-1, 1, 1] - pose[0, 1, 1])
            sy = src[0, 1, 1] + (y - pose[0, 1, 1]) * dy
            sx = (
                390 + (x - 390 + u * (52 + 0.38 * (sy - 370))) / (1 - 0.30 * u)
                if not i
                else 367 + (x - 367 - 49 * (1 - u)) / (1 + 0.13 * (1 - u))
            )
            rgba = self.read(i, np.stack((sx, sy), -1))
            # G03's throat flares below the collar. Never assign it to hair.
            if i:
                rgba *= ramp(sx, 296, 298)[..., None]
                rgba *= (1 - ramp(sy, 425, 427))[..., None]
            out.append(rgba)
            self.fields[f"fan{i}XY"] = np.stack((sx, sy), -1)
        color, (va, vb) = depth_pair(out[0], -3, out[1], -2, ids=("long", "short"))
        self.fields.update(longRaw=out[0][..., 3], shortRaw=out[1][..., 3], longVisible=va, shortVisible=vb)
        return color

    def occlusion(self, u, mesh, x, y):
        # The G03 painted far face retains R17's eye registration. Beyond
        # its rim the separate temple strip turns faster into the profile.
        start = mesh[:, 9, 0]
        sweep = np.array(...)
        far = self.keys[1].copy()
        far[:, :, 0] += (start - far[:, 9, 0] - u * sweep)[:, None]
        far[:, :, 2] = 0
        near = self.keys[2].copy()
        near[:, :, 0] += (start - near[:, 9, 0])[:, None]
        travel = np.array(...)
        near[:, :, 2] = (start + u * travel)[:, None] - near[:, :, 0]
        t = perf_counter()
        a, ok = self.sheets[1].project(far, 67.5 + 22.5 * u, x, y)
        b, cover = self.sheets[2].project(near, 67.5 + 22.5 * u, x, y)
        self.timing["vertices"] += perf_counter() - t
        t = perf_counter()
        sx, sy = a[..., 0] * 0.196 + 73, a[..., 1] * 0.196 + 42
        seam = np.interp(y[:, 0], mesh[:, 0, 1], start)[:, None]
        # Inverse of the projected temple. The near half-space protects
        # the iris. Below the jaw, lift the short bob behind the profile.
        extra = temple_shift(u, y)
        axis = line(y, ...)
        dx = extra * ramp(sx, axis - extra - 6, axis + 6)
        lower = ramp(y, 382, 405)
        ly = 25 * ramp(u, 0, 0.68) * lower
        # One uninterrupted lower chart. Project the remaining short fan
        # all the way to the throat, across the former R17 neck partition.
        seam = s.resolved(seam, 291 - 15 * ramp(u, 0.08, 0.64), lower)
        sx = s.resolved(sx + dx, x + 36 * u, lower)
        sy = sy + ly
        f = self.read(1, np.dstack((sx, sy))) * ok[..., None]
        ox, oy = self.textures[2][3]
        n = s.sample(self.textures[2][0], b[..., 0] - ox, b[..., 1] - oy) * cover[..., None]
        self.timing["sample"] += perf_counter() - t
        t = perf_counter()
        za = -ramp(sx, axis - 1, axis + 2)
        zb = b[..., 2]
        native_x = x - np.interp(y, mesh[:, 0, 1], start - self.keys[2][:, 9, 0])
        slot = line(
            y,
            ...,
        )
        fine = (native_x > slot) & (y >= 272) & (y < 319)
        # Integrate the fine stroke across a projected pixel. The tip can
        # be narrower than the spacing of adjacent fragment centres.
        band = np.s_[
            np.searchsorted(y[:, 0], 270) : np.searchsorted(y[:, 0], 321),
            np.searchsorted(x[0], 335) : np.searchsorted(x[0], 395),
        ]
        uv = b[band]
        scale = self.textures[2][1]
        taps = (-1 / 3, 0, 1 / 3)
        ink = (
            sum(
                s.sample(self.textures[2][0], uv[..., 0] - ox + i * scale, uv[..., 1] - oy + j * scale)
                for i in taps
                for j in taps
            )
            / 9
        )
        n[band] = np.where(fine[band][..., None], ink, n[band])
        n0 = n[..., 3].copy()
        # Positive z advances from the root at 272 to the tip at 317.
        # The blank space between the two strokes is native alpha.
        zb = np.where(fine, np.minimum(zb, 272 + (u - 0.49) * 220 - y), zb)
        n *= np.clip(zb[..., None] + 0.5, 0, 1)
        rgb, (vf, vn) = depth_pair(f, za, n, zb, ids=("far", "profile"), footprint=1)
        own = np.clip(x - seam + 0.5, 0, 1).astype("f")
        eye = (sx >= 343) & (sx <= 357) & (sy >= 320) & (sy <= 350)
        star = (sx >= 364) & (sy < 295) & (f[..., 0] > 155) & (f[..., 0] > 1.35 * f[..., 2])
        self.visibility = dict(
            far=float((vf * own).sum() / 255),
            profile=float((vn * own).sum() / 255),
            farEye=float((vf * own * eye).sum() / 255),
            starGold=float((vf * own * star).sum() / 255),
            behindNose=float(((f[..., 3] - vf) * eye * own).sum() / 255),
        )
        self.fields.update(
            x=x,
            y=y,
            own=own,
            farXY=np.dstack((sx, sy)),
            farZ=za,
            profileZ=zb,
            profileUV=b[..., :2],
            farRaw=f[..., 3],
            profileRaw=n0,
            farVisible=vf * own,
            profileVisible=vn * own,
            temple=(sx >= axis) & (y >= 320) & (y < 410),
        )
        self.projected = (far, near)
        self.timing["depth"] += perf_counter() - t
        return rgb, own

    def finish(self, k, u, q, x, y, rgb, w):
        # Lower edge of the cheek shared by both fan roots. Above the
        # insertion retain R17 registration, including the near eye.
        if not k:
            sl = np.s_[np.searchsorted(y[:, 0], 365) :, np.searchsorted(x[0], 287) :]
            xx, yy = x[sl], y[sl]
            fan = self.fan(u, xx, yy)
            jaw0 = line(xx, ...)
            jaw1 = line(xx, ...)
            jaw = s.resolved(jaw0, jaw1, u)
            inside = s.resolved(322, 296, u)
            take = ramp(yy - jaw, 0, 4) * ramp(xx, inside, inside + 5) * ramp(yy, 365, 387)
            self.fields.update(fanX=xx, fanY=yy, fanOwnership=take)
            rgb[sl] = s.resolved(rgb[sl], fan, take[..., None])
        if self.neck:
            boundary = collar(q, x)
            # Front collar occludes skin, rear hair continues behind it.
            extent = 293 - 15 * ramp(u, 0.08, 0.64) if k else 293
            keep = 1 - ramp(y - boundary, -0.5, 0.5) * ramp(x, 216, 232) * (1 - ramp(x, extent, extent + 2))
            # Side art already includes the top black rim; preserve that
            # actual contour as the hood reaches its neutral pose.
            keep = s.resolved(keep, 1, ramp(q, 80, 88))
            if k:
                # The visible neck stops on the same rim as the fan. The
                # lower flared skin of G03 never lies in front of the bib.
                neck = ramp(x, 218, 231) * (1 - ramp(x, extent + 2, extent + 6))
                keep = s.resolved(keep, 1 - ramp(y - boundary, -0.5, 0.5), neck * (1 - ramp(q, 80, 87)))
            self.fields.update(collar=boundary, neckKeep=keep)
            rgb *= keep[..., None]
        share = 1 if self.neck else ramp(x, 294, 318)
        weight = s.resolved(w, 1, ramp(y, 398, 410) * share)
        self.fields["resolveWeight"] = weight
        if not k:
            for key in ("longVisible", "shortVisible"):
                self.fields[key] *= take * weight[sl]
        else:
            for key in ("farVisible", "profileVisible"):
                self.fields[key] *= (keep if self.neck else np.ones_like(x))[
                    :, -self.fields[key].shape[1] :
                ] * weight[:, -self.fields[key].shape[1] :]
        return rgb, weight

    def render(self, yaw, vertices, stage, mode="E"):
        self.fields = {}
        self.fans = []
        super().render(yaw, vertices, stage, "C")


class HeadTrack(Candidate):
    def __init__(self, bound, neck=True):
        self.bound = bound
        self.proxy = Strands(bound, neck)


def bind(rig):
    from .r18_cloth import garment, lining, Hem

    tr = rig.renderer.tracks
    tr["head"] = HeadTrack(tr["head"])
    tr["forelock"] = tuft(tr["forelock"])
    for n, fn in [("torso", garment), ("far-lining", lining)]:
        tr[n] = Bound(tr[n].track, fn, tr[n].interval)
    tr["rear-hem"] = Hem(tr["rear-hem"])
    return rig
