# Public history archive. Ellipses replace local character registration data.
"""Build native mouth tiles once. Coordinates are in the C03 E02 chart."""

from io import BytesIO
from pathlib import Path
import numpy as np
from PIL import Image
from adapters.loco.r26_motion import checked
from . import r27

STUDY = "inputs/qiguang-c03-brow-mouth-study.psd"
ART = {
    STUDY: "f341491bdaf40eef950006ff66fb5e4c067af8b5d98be5a135216bb183fa5d27",
    "references/E03.png": "be0a55a5ea251fdadcd49e454c690d5a6232a2818e1d328b7d9c1947dbd23633",
    "references/E06.png": "71b3416bed735c042917bdab9bb709f00975031634fa40bd1a0fc79a52590972",
}
CROP = (514, 704, 594, 744)


def tiles(root: Path):
    from psd_tools import PSDImage
    import cv2

    for k, v in ART.items():
        if k != STUDY:
            checked(root / k, v)
    doc = PSDImage.open(BytesIO(checked(root / STUDY, ART[STUDY])))
    layers = {l.name: l for l in doc.descendants()}

    def plane(name):
        l = layers[name]
        tile = Image.new("RGBA", (80, 40))
        tile.paste(l.topil(), (l.left - 514, l.top - 704))
        return tile

    skin = plane("mouth-substrate")
    assert skin.getextrema()[3] == (255, 255)

    # Register the cavity and two independently painted rims by matching
    # their upper and lower silhouette per column. Keep the rim thickness
    # near closure. The warm floor is clipped by the cavity, never the skin.
    def source(key):
        cavity = plane(key + "-cavity")
        filled = Image.alpha_composite(cavity, plane(key + "-lower-fill"))
        filled.putalpha(cavity.getchannel("A"))
        image = Image.alpha_composite(skin, filled)
        for edge in ("upper-rim", "lower-rim"):
            rim = plane(key + "-" + edge)
            a = np.asarray(rim).copy()
            # PSD partially transparent edge pixels contain matte colour.
            # Re-sample the painted RGB under the rim, preserving its alpha.
            rgba = np.asarray(
                Image.open(root / ("references/" + key + ".png"))
                .convert("RGBA")
                .crop(CROP)
            )
            a[:, :, :3] = np.minimum(a[:, :, :3], rgba[:, :, :3])
            red = (
                (a[:, :, 0].astype(float) - a[:, :, 1] > 110)
                | (a[:, :, 0] < a[:, :, 1])
                | (a[:, :, 0] < a[:, :, 2])
            )
            a[red, :3] = rgba[red, :3]
            image.alpha_composite(Image.fromarray(a))
        mask = np.asarray(cavity)[:, :, 3] > 72
        cols = np.where(mask.any(0))[0]
        top = mask.argmax(0)
        bottom = 39 - mask[::-1].argmax(0)

        def smooth(line):
            v = line[cols].astype(float)
            line = np.interp(
                np.arange(80),
                cols,
                np.convolve(
                    np.pad(v, 2, mode="edge"), [0.08, 0.22, 0.4, 0.22, 0.08], "valid"
                ),
            )
            return line

        return np.asarray(image), cols[0], cols[-1], smooth(top), smooth(bottom)

    round_lip, wide = map(source, ("E03", "E06"))
    y, x = np.indices((120, 240), dtype="f") / 3 - 1 / 3
    backing = np.asarray(skin, dtype="f")
    for j in range(17):
        form = j / 8 - 1
        weight = np.clip(0.67 + 0.68 * form, 0, 1)
        for i in range(1, 17):
            amount = i / 16
            radius = 14.5 + 7 * weight + 6 * max(form, 0) + amount * (3 * weight - 1)
            u = (x - 39.6) / radius
            # The narrow key has a round crown. At the broad key the
            # corners lift and the lower lip takes more of the excursion.
            arc = np.maximum(0, 1 - u * u) ** (0.5 + 0.13 * weight)
            height = amount * (29 - 5 * weight) * arc
            seam = 20.5 - (2 + 4.1 * max(0, form)) * np.minimum(1, u * u) * weight
            top = seam - height * (0.47 - 0.08 * weight)
            bottom = top + height

            def paint(source):
                image, l, r, a, b = source
                sx = (l + r) / 2 + u * (r - l) / 2
                t = np.interp(sx, np.arange(80), a)
                h = np.interp(sx, np.arange(80), b) - t
                # Piecewise inverse map with a 1.6 px band at each rim.
                k = np.minimum(1.6, height * 0.42)
                z = y - top
                mid = (z - k) / np.maximum(0.001, height - 2 * k)
                sy = t + np.where(
                    z < k,
                    z,
                    np.where(y > bottom - k, h + y - bottom, k + mid * (h - 2 * k)),
                )
                return cv2.remap(
                    image,
                    sx.astype("f"),
                    sy.astype("f"),
                    cv2.INTER_LINEAR,
                    borderMode=cv2.BORDER_REPLICATE,
                )

            ink = paint(round_lip) * (1 - weight) + paint(wide) * weight
            mask = np.clip((1 - abs(u)) * radius + 1, 0, 1)[..., None]
            ink = cv2.resize(
                (ink * mask).astype("f"), (80, 40), interpolation=cv2.INTER_AREA
            )
            coverage = cv2.resize(mask, (80, 40), interpolation=cv2.INTER_AREA)
            yield i, j, np.rint(ink + backing * (1 - coverage[..., None]))


def atlas(root):
    original = r27.atlas(root)
    result = np.zeros(..., "f")
    result[:1608] = original
    for i, j, tile in tiles(root):
        x, y = ...
        result[y : y + 40, x : x + 80] = tile
    return result
