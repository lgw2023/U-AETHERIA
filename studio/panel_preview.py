"""Stateless previews for the local two-view registration desk."""
from base64 import b64decode, b64encode
from io import BytesIO

import numpy as np
from PIL import Image

from .registration import audit, protect, register_views


def encode(pixels):
    stream = BytesIO()
    Image.fromarray(pixels).save(stream, format="PNG", compress_level=2)
    return b64encode(stream.getvalue()).decode("ascii")


def decode(value):
    if not isinstance(value, str) or len(value) > 1_600_000:
        raise ValueError("Expected a small PNG panel")
    with Image.open(BytesIO(b64decode(value, validate=True)), formats=["PNG"]) as im:
        if min(im.size) < 5 or max(im.size) > 512 or im.is_animated:
            raise ValueError("Use a static PNG with each dimension in 5..512")
        return np.asarray(im.convert("RGBA"))


def grid(value):
    if not isinstance(value, list) or not 3 <= len(value) <= 32:
        raise ValueError("Expected 3..32 grid rows")
    for row in value:
        if (not isinstance(row, list) or not 4 <= len(row) <= 32
                or any(type(n) not in (int, float) for n in row)):
            raise ValueError("Expected numbered landmarks in each row")
    return value


def preview(frame):
    """Return the composited PNG plus both unprotected and final witnesses."""
    if not isinstance(frame, dict):
        raise ValueError("Expected a frame object")
    first, second = decode(frame["a"]), decode(frame["b"])
    reference = decode(frame["reference"]) if "reference" in frame else first
    alpha = reference[..., 3]
    weight = (decode(frame["mask"])[..., 3] if "mask" in frame
              else np.full_like(alpha, 255))
    if reference.shape != first.shape or weight.shape != alpha.shape:
        raise ValueError("Mask and reference must match the panel")
    owner, guard = frame["owner"], frame["guard"]
    threshold = frame["threshold"]
    if owner not in ("a", "b") or type(guard) is not bool:
        raise ValueError("Invalid owner or protection")
    solid = frame.get("solid", 255)
    if type(solid) is not int or not 1 <= solid <= 255:
        raise ValueError("Invalid protection threshold")
    if type(threshold) is not int or not 1 <= threshold <= solid:
        raise ValueError("Invalid coverage threshold")
    a, b = register_views(first, second, grid(frame["gridA"]), grid(frame["gridB"]),
                          phase=frame["phase"])
    panel = a if owner == "a" else b
    # Interpolate coverage first. A masked-out or neutral texel stays byte exact.
    raw = reference.copy()
    edit = (weight > 0) & np.any(reference != panel, axis=2)
    t = weight[edit, None].astype(float) / 255
    old, new = reference[edit], panel[edit]
    left, right = old[:, 3:] * (1 - t), new[:, 3:] * t
    total = left + right
    raw[edit, 3] = np.rint(total[:, 0])
    raw[edit, :3] = np.rint((old[:, :3]*left + new[:, :3]*right) / np.where(total > 0, total, 1))
    output = protect(reference, raw, weight > 0, solid=solid) if guard else raw

    def inspect(image):
        report = audit(reference, image, threshold=threshold, solid=solid,
                       required=alpha >= solid, openings=alpha == 0)
        return {key: int(mask.sum()) for key, mask in vars(report).items()}, report

    before, _ = inspect(raw)
    after, witness = inspect(output)
    overlay = np.zeros_like(output)
    changed = np.any(reference != output, axis=2)
    overlay[changed] = [241, 187, 77, 145]
    overlay[witness.blocked] = [99, 183, 255, 240]
    overlay[witness.newly_enclosed | witness.solid_loss | witness.missing] = [255, 67, 84, 255]
    return dict(image=encode(output), overlay=encode(overlay), raw=before, final=after,
                changed=int(changed.sum()), protected=int(np.any(raw != output, axis=2).sum()))
