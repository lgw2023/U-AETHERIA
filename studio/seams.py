"""Narrow vertical joint backing for registered, isolated straight RGBA layers."""
import numpy as np


def seam_backing(upper, lower, allowed, *, max_gap, threshold=192, min_run=3):
    """Return a backing layer for an explicitly paired joint, behind both surfaces.

    Pass a tight crop containing one joint. The bottom edge of the upper
    surface and the top edge of the lower must both have sustained coverage.
    Do not give this function an entire character silhouette or a contact shadow.
    """
    if (upper.ndim != 3 or upper.shape[-1] != 4 or lower.shape != upper.shape
            or upper.dtype != np.uint8 or lower.dtype != np.uint8
            or allowed.shape != upper.shape[:2] or allowed.dtype != np.bool_):
        raise ValueError("Expected equal RGBA8 layers and a matching boolean region")
    if (any(type(n) is not int or n < 1 for n in (max_gap, threshold, min_run))
            or threshold > 255):
        raise ValueError("Expected positive integer settings and an 8-bit threshold")

    result = np.zeros_like(upper)
    height, width = allowed.shape
    if height < 2 * min_run + 1 or width < 2:
        return result
    x = np.arange(width)
    a = upper[..., 3] >= threshold
    b = lower[..., 3] >= threshold
    top = height - 1 - np.argmax(a[::-1], axis=0)
    bottom = np.argmax(b, axis=0)
    gap = bottom - top - 1
    valid = (gap > 0) & (gap <= max_gap) & (top >= min_run-1) & (bottom <= height-min_run)
    for offset in range(min_run):
        valid &= a[np.maximum(0, top-offset), x] & b[np.minimum(height-1, bottom+offset), x]
    y = np.arange(height)[:, None]
    span = (y > top) & (y < bottom)
    valid &= ~(span & ~allowed).any(axis=0)
    # Require a horizontally adjacent span with at least one shared row.
    adjacent = valid[1:] & valid[:-1] & (
        np.maximum(top[1:], top[:-1]) + 1 < np.minimum(bottom[1:], bottom[:-1]))
    valid &= np.r_[False, adjacent] | np.r_[adjacent, False]
    rows, cols = np.nonzero(span & valid)
    result[rows, cols] = lower[bottom[cols], cols]
    return result
