"""Registered texture patches for the isolated Studio turn witness."""
from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite

import numpy as np

from .turn import ease


def signed_area(vertices):
    a, b = vertices[1] - vertices[0], vertices[2] - vertices[0]
    return a[0]*b[1] - a[1]*b[0]


@dataclass(frozen=True)
class PartView:
    yaw: float
    pixels: np.ndarray
    source_origin: tuple
    contact_xy: tuple
    body_height: float
    vertices: np.ndarray


class PartTrack:
    """A single anatomical/material ID with corresponding meshes in monotone yaw."""

    def __init__(self, part_id, side, views, triangles):
        self.id, self.side = part_id, side
        self.views = tuple(sorted(views, key=lambda view: view.yaw))
        self.yaws = tuple(view.yaw for view in self.views)
        if len(self.yaws) < 2 or len(set(self.yaws)) != len(self.yaws) or not all(map(isfinite, self.yaws)):
            raise ValueError("Part track requires distinct registered views")
        self.triangles = np.asarray(triangles, dtype=int)
        count = len(self.views[0].vertices)
        if (self.triangles.ndim != 2 or self.triangles.shape[1] != 3 or
                self.triangles.min() < 0 or self.triangles.max() >= count):
            raise ValueError("Invalid triangle indices")
        for view in self.views:
            if (view.vertices.shape != (count, 2) or not np.isfinite(view.vertices).all() or
                    not isfinite(view.body_height) or view.body_height <= 0 or
                    not all(map(isfinite, (*view.source_origin, *view.contact_xy))) or
                    any(signed_area(view.vertices[t]) <= 0 for t in self.triangles)):
                raise ValueError("Incomplete or folded registered triangle mesh")
        self.local = tuple((v.vertices - v.contact_xy)/v.body_height for v in self.views)
        self.textures = tuple(premultiply(v.pixels) for v in self.views)
        self.contours = tuple(signed_coverage(v.pixels[..., 3])[..., None] for v in self.views)

    def raster(self, yaw, anchor, height, size):
        if not (self.yaws[0] <= yaw <= self.yaws[-1]):
            raise ValueError("No registered materials at this yaw")
        left = min(bisect_right(self.yaws, yaw)-1, len(self.yaws)-2)
        right = left+1
        weight = ease((yaw-self.yaws[left])/(self.yaws[right]-self.yaws[left]))
        stage = (self.local[left]*(1-weight) + self.local[right]*weight)*height + anchor
        width, rows = size
        result = np.zeros((rows, width, 4), dtype=np.float64)
        assigned = np.zeros((rows, width), dtype=bool)
        for ids in self.triangles:
            dst = stage[ids]
            area = signed_area(dst)
            if area <= 1e-7:
                raise ValueError(f"Folded {self.id} mesh at {yaw} degrees")
            x0, y0 = np.maximum(0, np.floor(dst.min(axis=0)).astype(int))
            x1, y1 = np.minimum((width, rows), np.ceil(dst.max(axis=0)).astype(int)+1)
            if x0 >= x1 or y0 >= y1:
                continue
            yy, xx = np.mgrid[y0:y1, x0:x1]
            basis = np.stack((dst[1]-dst[0], dst[2]-dst[0]), axis=1)
            uv = (np.stack((xx, yy), axis=-1)-dst[0]) @ np.linalg.inv(basis).T
            bary = np.concatenate((1-uv.sum(axis=-1, keepdims=True), uv), axis=-1)
            inside = (bary >= -1e-9).all(axis=-1) & ~assigned[y0:y1, x0:x1]
            bary = bary[inside]
            if not len(bary):
                continue
            pixels = np.zeros((len(bary), 4), dtype=np.float64)
            coverage = np.zeros((len(bary), 1), dtype=np.float64)
            for index, amount in ((left, 1-weight), (right, weight)):
                if amount:
                    view = self.views[index]
                    sample_xy = bary @ (view.vertices[ids] - view.source_origin)
                    pixels += amount * bilinear(self.textures[index], sample_xy)
                    if 0 < weight < 1:
                        coverage += amount * bilinear(self.contours[index], sample_xy)
            # Material colors are blended only after registering this part's
            # triangles. A common signed contour supplies its output alpha.
            if 0 < weight < 1:
                contour_alpha = np.clip(coverage + .5, 0, 1)*255
                amount = ease(min(1, 10*min(weight, 1-weight)))
                alpha = pixels[:, 3:]*(1-amount) + contour_alpha*amount
                scale = np.divide(alpha, pixels[:, 3:], out=np.zeros_like(alpha), where=pixels[:, 3:] > 0)
                pixels[:, :3] *= scale
                pixels[:, 3:] = np.where(pixels[:, 3:] > 0, alpha, 0)
            result[y0:y1, x0:x1][inside] = pixels
            assigned[y0:y1, x0:x1] |= inside
        return unpremultiply(result)


def signed_coverage(alpha):
    """Signed distance to the single source A128 contour."""
    solid = alpha >= 128
    tx = np.argwhere(solid[:, :-1] != solid[:, 1:]) + [0, .5]
    ty = np.argwhere(solid[:-1] != solid[1:]) + [.5, 0]
    edges = np.concatenate((tx, ty))
    if not len(edges):
        raise ValueError("Part texture has no silhouette boundary")
    result = np.empty(alpha.shape, dtype=np.float64)
    # Bound the temporary pixel-to-edge array.
    block = max(1, min(16, 2_000_000 // (alpha.shape[1]*len(edges))))
    for start in range(0, len(alpha), block):
        y, x = np.mgrid[start:min(start+block, len(alpha)), :alpha.shape[1]]
        distance = np.min((y[..., None]-edges[:, 0])**2 + (x[..., None]-edges[:, 1])**2, axis=-1)**.5
        result[y, x] = np.where(solid[y, x], distance, -distance)
    return result


def premultiply(pixels):
    if pixels.ndim != 3 or pixels.shape[-1] != 4 or not all(pixels.shape[:2]) or pixels.dtype != np.uint8:
        raise ValueError("Expected nonempty RGBA8 source texture")
    channels = pixels.astype(np.float64)
    channels[..., :3] *= channels[..., 3:] / 255
    return channels


def unpremultiply(pixels):
    alpha = pixels[..., 3:]
    rgb = np.divide(pixels[..., :3]*255, alpha, out=np.zeros_like(pixels[..., :3]), where=alpha > 0)
    output = np.concatenate((rgb, alpha), axis=-1)
    return np.clip(np.rint(output), 0, 255).astype(np.uint8)


def bilinear(pixels, xy):
    xy = np.clip(xy, 0, np.array(pixels.shape[1::-1])-1)
    origin = np.floor(xy).astype(int)
    x, y = origin.T
    x1, y1 = np.minimum(origin+1, np.array(pixels.shape[1::-1])-1).T
    dx, dy = (xy-origin).T[:, :, None]
    top = pixels[y, x]*(1-dx) + pixels[y, x1]*dx
    bottom = pixels[y1, x]*(1-dx) + pixels[y1, x1]*dx
    return top*(1-dy) + bottom*dy
