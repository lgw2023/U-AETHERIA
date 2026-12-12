"""Stateless orthographic strip rasterizer. Positive z faces the camera."""

from dataclasses import dataclass
import numpy as np
from .multiview import strip_triangles, areas


@dataclass(frozen=True)
class Sheet:
    semantic: str
    side: str
    parent: str
    joint: tuple
    span: tuple
    limits: tuple
    source: str
    digest: str
    view: float
    uv: np.ndarray
    xyz: np.ndarray
    seams: tuple

    def contract(self):
        n, m, _ = self.xyz.shape
        return dict(
            id=self.semantic,
            side=self.side,
            parent=self.parent,
            joint=self.joint,
            range=self.span,
            areaRatios=self.limits,
            source=self.source,
            sha256=self.digest,
            view=self.view,
            uv=self.uv.tolist(),
            vertices=self.xyz.tolist(),
            shared=self.seams,
            triangles=strip_triangles(n, m).tolist(),
        )

    def project(self, xyz, yaw, x, y):
        """Interpolate native UV and z on the same indexed triangles."""
        if not self.span[0] <= yaw <= self.span[1]:
            raise ValueError("pose outside chart")
        n, m, _ = self.xyz.shape
        idx = strip_triangles(n, m)
        ratio = areas(xyz[..., :2].reshape(-1, 2), idx) / areas(self.xyz[..., :2].reshape(-1, 2), idx)
        if not (
            np.isfinite(xyz).all()
            and np.isfinite(self.uv).all()
            and (ratio >= self.limits[0]).all()
            and (ratio <= self.limits[1]).all()
            and (np.diff(xyz[..., 0], axis=1) > 0).all()
            and (np.diff(xyz[:, 0, 1]) > 0).all()
            and (xyz[..., 1] == xyz[:, :1, 1]).all()
        ):
            raise ValueError("invalid strip")
        return raster(xyz, np.dstack((self.uv, xyz[..., 2])), x, y)


def raster(xyz, attributes, x, y):
    """Horizontal scanlines, diagonal from upper left to lower right.
    Outside values clamp to boundary attributes and must be masked by caller.
    """
    ys = xyz[:, 0, 1]
    yy = y[:, 0]
    i = (np.searchsorted(ys, yy, side="right") - 1).clip(0, len(ys) - 2)
    f = ((yy - ys[i]) / (ys[i + 1] - ys[i])).clip(0, 1)[:, None]
    top, bot = xyz[i, :, 0], xyz[i + 1, :, 0]
    edges = top * (1 - f) + bot * f
    j = np.stack([np.searchsorted(e, row, side="right") for row, e in zip(x, edges, strict=True)]) - 1
    j = j.clip(0, edges.shape[1] - 2)
    r = np.arange(len(i))[:, None]
    diag = (1 - f) * top[r, j] + f * bot[r, j + 1]
    left = x < diag
    width = np.where(left, bot[r, j + 1] - bot[r, j], top[r, j + 1] - top[r, j])
    s = (f + (x - diag) / width).clip(0, 1)
    u = i[:, None]
    a = attributes[u, j]
    b = attributes[u + left, j + (~left)]
    c = attributes[u + 1, j + 1]
    field = (
        a * (1 - np.maximum(f, s))[..., None] + b * np.abs(f - s)[..., None] + c * np.minimum(f, s)[..., None]
    )
    inside = (x >= edges[:, :1] - 1e-6) & (x <= edges[:, -1:] + 1e-6) & (y >= ys[0]) & (y <= ys[-1])
    return field.astype("f"), inside


def depth_pair(a, za, b, zb, *, ids, footprint=0.0):
    """Opaque or translucent, premultiplied. Integrate two possible orders
    across one pixel at a crossing. Coplanar ties use a stable semantic id.
    """
    dz = np.asarray(za) - np.asarray(zb)
    if ids[0] == ids[1] or not np.isfinite(dz).all() or footprint < 0:
        raise ValueError("ambiguous depth pair")
    tie = np.abs(dz) <= 1.0e-6
    front = (0.5 + dz / footprint).clip(0, 1) if footprint else (dz > 0)
    front = np.where(tie, float(ids[0] < ids[1]), front).astype("f")
    fa = 1 - (1 - front) * b[..., 3] / 255
    fb = 1 - front * a[..., 3] / 255
    return a * fa[..., None] + b * fb[..., None], (a[..., 3] * fa, b[..., 3] * fb)
