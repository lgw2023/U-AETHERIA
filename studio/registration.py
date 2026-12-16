"""Offline registration and occlusion checks for tightly cropped straight RGBA8 panels."""
from collections import deque
from dataclasses import dataclass

import numpy as np


def _rgba(image):
    if (not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[-1] != 4
            or image.dtype != np.uint8 or 0 in image.shape):
        raise ValueError("Expected nonempty straight RGBA8 image")


def _pair(a, b):
    _rgba(a)
    _rgba(b)
    if a.shape != b.shape:
        raise ValueError("Different crop sizes")


def _mask(mask, shape):
    if not isinstance(mask, np.ndarray) or mask.dtype != np.bool_ or mask.shape != shape:
        raise ValueError("Expected boolean mask matching the crop")


def _level(value):
    if type(value) is not int or not 1 <= value <= 255:
        raise ValueError("Expected integer alpha level in 1..255")


def _grid(rows, height, width):
    # Each row is [y, left, x1, ..., right]. Both boundaries are pinned.
    g = np.asarray(rows, dtype=float)
    if (g.ndim != 2 or g.shape[0] < 2 or g.shape[1] < 3 or not np.isfinite(g).all()
            or g[0, 0] != 0 or g[-1, 0] != height - 1 or (g[:, 1] != 0).any()
            or (g[:, -1] != width - 1).any() or (np.diff(g[:, 0]) <= 0).any()
            or (np.diff(g[:, 1:], axis=1) <= 0).any()):
        raise ValueError("Grids must span the crop and increase strictly in x and y")
    return g


def register(image, source, target):
    """Move corresponding landmarks to a common grid without folding the material.

    Both grids use pixel centres in the same local coordinate system. Each strip
    has horizontal row boundaries and linearly interpolated column boundaries.
    Sample the inverse map with bilinear filtering in premultiplied alpha.
    """
    _rgba(image)
    h, w = image.shape[:2]
    a, b = (_grid(rows, h, w) for rows in (source, target))
    if a.shape != b.shape:
        raise ValueError("Grid landmark counts differ")
    if np.array_equal(a, b):
        return image.copy()
    y = np.arange(h)
    sy = np.interp(y, b[:, 0], a[:, 0])

    def columns(grid, scan):
        return np.stack([np.interp(scan, grid[:, 0], col) for col in grid[:, 1:].T], axis=1)

    x = np.arange(w)
    sx = np.stack([np.interp(x, dst, src) for src, dst in zip(columns(a, sy), columns(b, y))])
    ix, iy = sx.astype(int), sy.astype(int)[:, None]
    dx, dy = (sx - ix)[..., None], (sy[:, None] - iy)[..., None]
    pixels = image.astype(float)
    pixels[..., :3] *= pixels[..., 3:]

    def sample(row):
        return pixels[row, ix] * (1 - dx) + pixels[row, np.minimum(ix + 1, w - 1)] * dx

    out = sample(iy) * (1 - dy) + sample(np.minimum(iy + 1, h - 1)) * dy
    alpha = out[..., 3:]
    np.divide(out[..., :3], alpha, out=out[..., :3], where=alpha > 0)
    result = np.rint(out).clip(0, 255).astype(np.uint8)
    result[result[..., 3] == 0] = 0
    return result


def protect(reference, candidate, allowed, *, solid=255):
    """Restrict edits and back only lost solid samples with same-pose material.

    The reference must be the matching registered render. Exclude intentional
    apertures from allowed. A missing candidate retains the original pixel.
    """
    _pair(reference, candidate)
    _mask(allowed, reference.shape[:2])
    _level(solid)
    out = reference.copy()
    out[allowed] = candidate[allowed]
    old, new = reference[..., 3], out[..., 3]
    loss = allowed & (old >= solid) & (new < old)
    alpha = new[loss, None].astype(float) / old[loss, None]
    out[loss, :3] = np.rint(out[loss, :3] * alpha + reference[loss, :3] * (1 - alpha))
    out[loss, 3] = old[loss]
    return out


def _enclosed(clear):
    # Label horizontal runs reachable from an exterior border, including diagonals.
    h, w = clear.shape
    padded = np.pad(clear, 1, constant_values=True)
    todo = deque([(0, 0)])
    while todo:
        y, x = todo.popleft()
        row = padded[y]
        if not row[x]:
            continue
        left = x - int(row[:x][::-1].argmin()) if not row[:x].all() else 0
        right = x + int(row[x:].argmin()) if not row[x:].all() else w + 2
        row[left:right] = False
        for k in (y - 1, y + 1):
            if 0 <= k < h + 2:
                start = max(0, left - 1)
                span = padded[k, start:right + 1]
                for index in np.flatnonzero(span & ~np.r_[False, span[:-1]]):
                    todo.append((k, start + index))
    return padded[1:-1, 1:-1]


@dataclass(frozen=True)
class Coverage:
    lost: np.ndarray
    gained: np.ndarray
    solid_loss: np.ndarray
    newly_enclosed: np.ndarray
    missing: np.ndarray
    blocked: np.ndarray


def audit(reference, candidate, *, threshold=128, solid=255, required=None, openings=None):
    """Return per-pixel witnesses. Use the full frame for exterior connectivity.

    Required and opening masks are optional authored constraints. A lost pixel
    can be exterior, and a new enclosure can arise with no solid loss.
    """
    _pair(reference, candidate)
    _level(threshold)
    _level(solid)
    old, new = reference[..., 3], candidate[..., 3]
    a, b = old < threshold, new < threshold
    if required is None:
        required = np.zeros_like(a)
    if openings is None:
        openings = np.zeros_like(a)
    _mask(required, a.shape)
    _mask(openings, a.shape)
    if (required & openings).any():
        raise ValueError("Contradictory visibility constraints")
    return Coverage(~a & b, a & ~b, (old >= solid) & (new < old),
                    _enclosed(b) & ~_enclosed(a), required & b, openings & ~b)


def register_views(first, second, first_grid, second_grid, *, phase):
    """Return both registered views at an intermediate pose, before compositing.

    Keep both images separate so the caller can decide which material owns a
    visible seam. This does not infer a hidden surface from missing samples.
    """
    _pair(first, second)
    if (isinstance(phase, (bool, np.bool_)) or not isinstance(phase, (int, float, np.number))
            or not np.isrealobj(phase) or not 0 <= phase <= 1):
        raise ValueError("Expected finite phase in 0..1")
    a, b = (_grid(g, *first.shape[:2]) for g in (first_grid, second_grid))
    if a.shape != b.shape:
        raise ValueError("Grid landmark counts differ")
    target = a * (1 - float(phase)) + b * float(phase)
    target[:, -1] = first.shape[1] - 1
    target[-1, 0] = first.shape[0] - 1
    return register(first, a, target), register(second, b, target)
