"""Bounded residual UV registration after the art-directed landmark warp."""

from dataclasses import dataclass

import cv2
import numpy as np


def sample_raster(pixels, xy):
    """Sample a registered texture with OpenCV's bounded subpixel remap."""
    blocks = []
    for start in range(0, len(xy), 16000):
        coords = np.asarray(xy[start : start + 16000], dtype=np.float32)[None, :, :]
        sampled = cv2.remap(
            pixels, coords, None, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE
        )
        blocks.append(sampled[0])
    return blocks[0] if len(blocks) == 1 else np.concatenate(blocks)


@dataclass(frozen=True)
class Residual:
    mid: np.ndarray
    maps: tuple
    flows: tuple
    max_gradient: float
    max_shift: float

    def sample(self, index, triangle, barycentric, weight):
        coords = barycentric @ self.mid[triangle]
        amount = weight if index == 0 else 1 - weight
        flow = self.flows[index]
        corrected = coords - amount * sample_raster(flow, coords)
        return sample_raster(self.maps[index], corrected)


def remap_vertices(vertices, triangles, uv):
    cols, rows = np.ceil(vertices.max(axis=0)).astype(int) + 2
    result = np.full((rows, cols, 2), -1, np.float32)
    covered = np.zeros((rows, cols), bool)
    for i in triangles:
        points = vertices[i]
        x0, y0 = np.floor(points.min(axis=0)).astype(int)
        x1, y1 = np.ceil(points.max(axis=0)).astype(int) + 1
        xx, yy = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1))
        uv_local = (np.stack((xx, yy), axis=-1) - points[0]) @ np.linalg.inv(
            (points[1:] - points[0]).T
        ).T
        active = (uv_local.min(axis=-1) >= -1e-8) & (uv_local.sum(axis=-1) <= 1 + 1e-8)
        bary = np.c_[1 - uv_local[active].sum(axis=1), uv_local[active]]
        result[y0:y1, x0:x1][active] = bary @ uv[i]
        covered[y0:y1, x0:x1] |= active
    if not covered.all():
        # Fill only the small UV halo needed for subpixel sampling at the rim.
        _, labels = cv2.distanceTransformWithLabels(
            (~covered).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
        )
        result[~covered] = result[covered][labels[~covered] - 1]
    return result, covered


def prealign(a, b, pairs, samples, triangles, max_shift):
    mid = (a + b) / 2
    mid -= np.floor(mid.min(axis=0)) - 2
    maps, coverage = zip(
        *(remap_vertices(mid, triangles, uv) for uv in pairs), strict=True
    )
    images = []
    for tex, uv in zip(samples, maps, strict=True):
        rgba = cv2.remap(tex[..., :4], uv, None, cv2.INTER_LINEAR)
        estimate = cv2.cvtColor(rgba[..., :3], cv2.COLOR_RGB2GRAY) + 172 * (
            1 - rgba[..., 3] / 255
        )
        images.append(np.clip(np.rint(estimate), 0, 255).astype(np.uint8))
    model = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    model.setFinestScale(0)
    model.setVariationalRefinementIterations(8)
    fields = tuple(model.calc(src, dst, None) for src, dst in (images, images[::-1]))
    yy, xx = np.indices(images[0].shape, dtype=np.float32)
    xy = np.dstack((xx, yy))
    guard = np.clip(
        cv2.distanceTransform(coverage[0].astype(np.uint8), cv2.DIST_L2, 5) / 36, 0, 1
    )
    bounds = []
    for i, flow in enumerate(fields):
        backward = cv2.remap(fields[1 - i], xy + flow, None, cv2.INTER_LINEAR)
        uncertainty = np.linalg.norm(flow + backward, axis=-1)
        confidence = np.clip(1 - uncertainty / 36, 0.45, 1)
        correction = cv2.GaussianBlur(flow * confidence[..., None], (0, 0), 11)
        step = np.linalg.norm(correction, axis=-1)
        correction *= (np.minimum(1, max_shift / np.maximum(step, 1e-6)) * guard)[
            ..., None
        ]
        gradients = np.stack(np.gradient(correction, axis=(0, 1)), axis=-1)
        # The Frobenius norm bounds directional change. Its limit keeps the
        # sub-triangle UV warp locally orientation-preserving.
        gradient = float(np.linalg.norm(gradients, axis=(-1, -2)).max())
        correction *= min(1, 0.65 / max(gradient, 1e-8))
        bounds.append(
            (
                correction,
                min(0.65, gradient),
                float(np.linalg.norm(correction, axis=-1).max()),
            )
        )
    return Residual(
        mid,
        maps,
        tuple(b[0] for b in bounds),
        max(b[1] for b in bounds),
        max(b[2] for b in bounds),
    )
