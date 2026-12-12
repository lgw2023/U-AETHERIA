"""Studio-only registered patch renderer in the LOCO stage coordinate system."""

from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite

import cv2
import numpy as np

from .registration_flow import prealign, sample_raster
from .turn_parts import premultiply, unpremultiply


def strip_triangles(rows, columns):
    return np.array(
        [
            triangle
            for r in range(rows - 1)
            for c in range(columns - 1)
            for i in (r * columns + c,)
            for triangle in (
                (i, i + 1, i + columns + 1),
                (i, i + columns + 1, i + columns),
            )
        ]
    )


def areas(points, triangles):
    a, b, c = points[triangles].transpose(1, 0, 2)
    b, c = b - a, c - a
    return b[:, 0] * c[:, 1] - b[:, 1] * c[:, 0]


def sort_out_alpha(alpha):
    solid = (alpha >= 128).astype(np.uint8)
    return cv2.distanceTransform(
        solid, cv2.DIST_L2, cv2.DIST_MASK_PRECISE
    ) - cv2.distanceTransform(1 - solid, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)


def smooth(u):
    return u * u * (3 - 2 * u)


def tracking_weight(u):
    # Ease across a small region near either view boundary.
    edge = 0.12
    if u > 1 - edge:
        return 1 - tracking_weight(1 - u)
    if u < edge:
        v = u / edge
        return edge * v * v * (2 - v)
    return u


@dataclass(frozen=True)
class View:
    yaw: float
    anchor: tuple
    height: float


@dataclass(frozen=True)
class Patch:
    view: View
    vertices: np.ndarray
    pixels: np.ndarray
    crop_origin: tuple
    opacity: float
    contour: bool
    backing: np.ndarray | None = None


class PatchTrack:
    def __init__(self, part_id, patches, triangles, residual_px=0):
        self.id = part_id
        self.patches = tuple(patches)
        self.yaws = tuple(p.view.yaw for p in patches)
        self.triangles = np.asarray(triangles, dtype=int)
        if len(self.yaws) < 2 or any(a >= b for a, b in zip(self.yaws, self.yaws[1:])):
            raise ValueError(f"{part_id} needs ordered calibrated views")
        self.local = tuple(
            (p.vertices - p.view.anchor) / p.view.height for p in patches
        )
        self.uv = tuple(p.vertices - p.crop_origin for p in patches)
        self.samples = tuple(self._channels(p) for p in patches)
        self.backing = tuple(
            None if p.backing is None else premultiply(p.backing).astype(np.float32)
            for p in patches
        )
        if any(np.min(areas(v, self.triangles)) <= 0 for v in self.local):
            raise ValueError(f"{part_id} contains a folded source triangle")
        self.residuals = tuple(
            prealign(
                a.vertices - a.view.anchor,
                b.vertices - b.view.anchor,
                self.uv[i : i + 2],
                self.samples[i : i + 2],
                self.triangles,
                residual_px,
            )
            if residual_px and a.opacity == b.opacity == 1
            else None
            for i, (a, b) in enumerate(zip(patches, patches[1:]))
        )

    @staticmethod
    def _channels(patch):
        rgba = premultiply(patch.pixels).astype(np.float32)
        if patch.contour:
            coverage = sort_out_alpha(patch.pixels[..., 3])
            rgba = np.dstack((rgba, coverage))
        return rgba

    def locate(self, yaw):
        if not isfinite(yaw) or not self.yaws[0] <= yaw <= self.yaws[-1]:
            raise ValueError(f"{self.id} has no mesh for {yaw}°")
        k = min(bisect_right(self.yaws, yaw) - 1, len(self.yaws) - 2)
        u = (yaw - self.yaws[k]) / (self.yaws[k + 1] - self.yaws[k])
        return k, u

    def points(self, yaw, origin, height):
        k, u = self.locate(yaw)
        match = tracking_weight(u)
        return (
            self.local[k] * (1 - match) + self.local[k + 1] * match
        ) * height + origin

    def material_amounts(self, interval, u, xy, samples):
        """Per-source contribution after continuous view registration."""
        return None

    def sample_into(self, target, yaw, vertices, backing_amount=0):
        k, u = self.locate(yaw)
        amounts = (1 - smooth(u), smooth(u))
        residual = self.residuals[k] if 0 < u < 1 else None
        triangle_areas = areas(vertices, self.triangles)
        if np.min(triangle_areas) <= 1e-6:
            raise ValueError(f"{self.id} mesh folded at {yaw:.4f}°")
        min_ratio = np.min(
            triangle_areas
            / (
                areas(self.patches[k].vertices, self.triangles) * (1 - u)
                + areas(self.patches[k + 1].vertices, self.triangles) * u
            )
        )
        cols, rows = target.shape[1::-1]
        x0, y0 = np.maximum(0, np.floor(vertices.min(axis=0)).astype(int))
        x1, y1 = np.minimum((cols, rows), np.ceil(vertices.max(axis=0)).astype(int) + 1)
        if x0 >= x1 or y0 >= y1:
            return float(min_ratio), None
        part = np.zeros((y1 - y0, x1 - x0, 4), dtype=np.float32)
        assigned = np.zeros(part.shape[:2], dtype=bool)
        coverage_frame = (
            self.patches[k].contour and self.patches[k + 1].contour and 0 < u < 1
        )
        using_backing = backing_amount and any(
            item is not None for item in self.backing[k : k + 2]
        )
        for tri in self.triangles:
            dst = vertices[tri]
            lo = np.maximum((x0, y0), np.floor(dst.min(axis=0)).astype(int))
            hi = np.minimum((x1, y1), np.ceil(dst.max(axis=0)).astype(int) + 1)
            if np.any(lo >= hi):
                continue
            xx, yy = np.meshgrid(np.arange(lo[0], hi[0]), np.arange(lo[1], hi[1]))
            ul, vl = lo - [x0, y0]
            ur, vr = hi - [x0, y0]
            tile = part[vl:vr, ul:ur]
            mark = assigned[vl:vr, ul:ur]
            basis = (dst[1:] - dst[0]).T
            uv = (np.stack((xx, yy), axis=-1) - dst[0]) @ np.linalg.inv(basis).T
            inside = (uv.min(axis=-1) >= -1e-8) & (uv.sum(axis=-1) <= 1 + 1e-8) & ~mark
            if not np.any(inside):
                continue
            uv = uv[inside]
            weights = np.column_stack((1 - uv.sum(axis=-1), uv))
            colors = np.zeros((len(uv), 4), dtype=np.float32)
            coverage = np.zeros((len(uv), 1), dtype=np.float32)
            registered = []
            source_uv = []
            for i, amount in zip((k, k + 1), amounts, strict=True):
                patch = self.patches[i]
                if amount == 0 or patch.opacity == 0:
                    continue
                if residual is None:
                    xy = weights @ self.uv[i][tri]
                else:
                    corrected = residual.sample(i - k, tri, weights, tracking_weight(u))
                    raw = weights @ self.uv[i][tri]
                    # Return to exact source UV as the adjacent key is reached.
                    influence = smooth(min(1, 12 * min(u, 1 - u)))
                    xy = raw + influence * (corrected - raw)
                source_uv.append(xy)
                value = sample_raster(self.samples[i], xy)
                layer = value[:, :4]
                backing = self.backing[i]
                if backing_amount and backing is not None:
                    under = sample_raster(backing, xy)
                    layer = layer + under * backing_amount * (1 - layer[:, 3:4] / 255)
                colors += amount * patch.opacity * layer
                if coverage_frame:
                    depth = value[:, 4:5]
                    coverage += amount * depth
                    registered.append((layer, depth))
            if coverage_frame and not using_backing:
                amounts_here = self.material_amounts(k, u, source_uv, registered)
                if amounts_here is None:
                    amounts_here = amounts
                else:
                    coverage = sum(w * d for w, (_, d) in zip(amounts_here, registered, strict=True))
                # A sample near its source outline can otherwise leave a line
                # in the interior of the paired surface. Prefer the sample
                # whose distance to its native edge fits the output contour.
                effective = [
                    w / (1 + ((d - coverage) / 3) ** 2)
                    for w, (layer, d) in zip(amounts_here, registered, strict=True)
                ]
                total = effective[0] + effective[1]
                colors = (
                    registered[0][0] * effective[0] + registered[1][0] * effective[1]
                ) / np.maximum(total, 1e-7)
                alpha = colors[:, 3:]
                edge_alpha = np.clip(coverage + 0.5, 0, 1) * 255
                strength = min(1, min(amounts) * 10)
                common = (1 - strength) * alpha + strength * edge_alpha
                factor = np.divide(
                    common, alpha, out=np.zeros_like(alpha), where=alpha > 1e-6
                )
                colors *= factor
            tile[inside] = colors
            mark[inside] = True
        crop = target[y0:y1, x0:x1]
        crop *= 1 - part[..., 3:4] / 255
        crop += part
        return float(min_ratio), (part[..., 3], x0, y0)


class Renderer:
    """Composite a single patch per draw group. The caller supplies pose bindings."""

    def __init__(self, tracks, size):
        self.tracks = dict(tracks)
        self.size = tuple(size)

    def draw(self, ordered_parts):
        pixels = np.zeros((*self.size[::-1], 4), dtype=np.float32)
        measures = {}
        for part_id, yaw, vertices, backing_amount in ordered_parts:
            ratio, coverage = self.tracks[part_id].sample_into(
                pixels, yaw, vertices, backing_amount
            )
            bottom = None
            if coverage is not None:
                alpha, _, y = coverage
                solid_rows = np.where((alpha >= 128).any(axis=1))[0]
                if solid_rows.size:
                    bottom = int(solid_rows[-1]) + int(y)
            measures[part_id] = dict(minimumAreaRatio=ratio, solidBottom=bottom)
        return unpremultiply(pixels), measures
