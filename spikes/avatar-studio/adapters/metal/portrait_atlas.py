"""Pack the registered P0 layers in source coordinates. No art in the repo."""
import hashlib
import io
import json
from zipfile import ZipFile
from pathlib import Path

import numpy as np
from PIL import Image
from psd_tools import PSDImage

# Ordered 61 layer PNGs followed by the E1 PSD containing two group masks.
REGISTRATION = "5fc959b62385d8ca45c9c76df41cd1c08b2a11a1a8884493450abf71c3a4fe7c"
EYES = (348, 384, 732, 576)
MOUTH = (498, 564, 594, 628)


def stack(*layers):
    result = layers[0]
    for layer in layers[1:]:
        result = Image.alpha_composite(result, layer)
    return result


def centerline(layer):
    # Per-column alpha centers keep lashes single even halfway between keys.
    a = np.array(layer.getchannel("A"), dtype=float)
    y = np.arange(len(a)) + .5
    line = []
    for half in np.hsplit(a, 2):
        mass = half.sum(axis=0)
        valid = np.flatnonzero(mass > 95)
        centers = (y @ half[:, valid]) / mass[valid]
        raw = np.interp(np.arange(half.shape[1]), valid, centers)
        # Regularize the displacement at split lash tips, not the ink.
        kernel = np.hanning(13)
        line.extend(np.convolve(np.pad(raw, 6, mode="edge"), kernel/kernel.sum(), mode="valid"))
    return np.array(line)


def build_atlas(root: Path):
    files = sorted(root.glob("*/layers/*.png"))
    psd = root / "E1/layers/P0-E1-Eyes.psd"
    data = {f.stem: f.read_bytes() for f in [*files, psd]}
    registration = hashlib.sha256(b"".join(hashlib.sha256(b).digest() for b in data.values()))
    if registration.hexdigest() != REGISTRATION:
        raise ValueError("unregistered portrait layers")
    atlas = Image.new("RGBA", (1152, 1152))

    def tile(i, img):
        atlas.paste(img, (384 * (i % 3), 192 * (i // 3)))

    def load(name, box=EYES):
        with Image.open(io.BytesIO(data.pop("P0-" + name))) as img:
            return img.crop(box)

    def both(pattern):
        return stack(*(load(pattern.format(side)) for side in "LR"))

    def eye(name):
        return both("E1-{}-" + name)

    tile(0, stack(eye("01-Skin"), eye("07-Fringe")))
    tile(1, eye("02-Sclera"))
    tile(2, eye("03-Iris"))
    tile(15, eye("04-Brow"))
    aperture = Image.new("L", (1086, 1448))
    document = PSDImage.open(io.BytesIO(data.pop(psd.stem)))
    masks = [g.mask for g in document.descendants() if g.has_mask()]
    if len(masks) != 2:
        raise ValueError("missing aperture masks")
    for mask in masks:
        layer = mask.topil()
        aperture.paste(255, mask.bbox, layer)
    opened = Image.new("RGBA", (384, 192))
    opened.putalpha(aperture.crop(EYES))
    keys = []
    for k, name in enumerate(("open", "C33", "C67", "C100")):
        if not k:
            upper, lower, mask = eye("05-UpperLid"), eye("06-LowerLid"), opened
        else:
            upper, lower, mask = (both(f"E2-{name}-{{}}-{tag}")
                                  for tag in ("UpperLid", "LowerLid", "ApertureMask"))
        keys.append((upper, lower, mask))
    put_lids(tile, keys)

    # Tile 17 contains the M1 skin and seven lip stacks. Keep the blank
    # channels in the input contract. Never bake a mouth into the skin.
    mouths = Image.new("RGBA", (384, 192))
    mouths.paste(load("M1-00-无嘴肤底", MOUTH), (0, 0))
    for k, prefix in enumerate(("M1-闭口", "M1-微开", "M2-A", "M3-I", "M4-U", "M3-E", "M4-O")):
        if k < 2:
            parts = [f"M1-{4*k+j:02}-{prefix[3:]}-{tag}"
                     for j, tag in ((2, "口腔"), (4, "舌"), (3, "牙"), (1, "唇线"))]
        else:
            suffix = {2: ("02-Cavity", "04-Tongue", "03-Teeth", "01-LipLine"),
                      3: ("OralCavity", "Tongue", "Teeth", "LipLine"),
                      4: ("MouthInterior", "Tongue", "Teeth", "LipLine")}[int(prefix[1])]
            parts = [prefix + "-" + tag for tag in suffix]
        lip = stack(*(load(part, MOUTH) for part in parts))
        mouths.paste(lip, (96 * ((k+1) % 4), 64 * ((k+1) // 4)))
    tile(17, mouths)
    if data:
        raise ValueError("unconsumed portrait layers")
    return atlas


def put_lids(tile, keys):
    controls = Image.new("RGBA", (384, 192))
    for k, (upper, lower, mask) in enumerate(keys):
        for j, img in enumerate((upper, lower, mask)):
            tile(3 + k * 3 + j, img)
        # Alpha carries geometry without colour-space conversion. The final
        # aperture collapses to the closed lash, not to the edge of the tile.
        top, bottom = centerline(upper), centerline(lower)
        if k == 3:
            bottom = top
        for j, curve in enumerate((top, bottom)):
            values = np.rint(curve).astype(np.uint8)
            for x, v in enumerate(values):
                controls.putpixel((x, 2*k+j), (0, 0, 0, int(v)))
    tile(16, controls)


# Pin the accepted external archive before reading any member. Never extract paths.
R01 = "5d8b91aa1684b468455983d6e4fe608596ee476cda7bfe4ffb7979eee85a501a"


def expression_atlases(archive, assets, faces, neutral):
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != R01:
        raise ValueError("unregistered eye archive")
    with ZipFile(io.BytesIO(data)) as source:
        for face in faces:
            tag = face.split("/")[-1]
            meta = json.loads(source.read(f"{tag}/manifest.json"))
            if meta["expression"] != tag or meta["masterSHA256"] != assets[face]["sha256"]:
                raise ValueError(f"eye registration {face}")
            # Only the shared mouth tile survives. Every eye tile is replaced.
            atlas = neutral.copy()

            def tile(i, img):
                atlas.paste(img, (384 * (i % 3), 192 * (i // 3)))

            def both(name):
                layers = []
                for side in "LR":
                    path = f"{tag}/layers/{tag}-{name.format(side)}.png"
                    with Image.open(io.BytesIO(source.read(path))) as img:
                        if img.size != (1086, 1448) or img.mode != "RGBA":
                            raise ValueError(path)
                        layers.append(img.crop(EYES))
                return stack(*layers)

            tile(0, stack(both("{}-01-Skin"), both("{}-07-Fringe")))
            tile(1, both("{}-02-Sclera"))
            tile(2, both("{}-03-Iris"))
            tile(15, both("{}-04-Brow"))
            keys = [(both("{}-05-UpperLid"), both("{}-06-LowerLid"), both("{}-08-ApertureMask"))]
            for step in ("C33", "C67", "C100"):
                keys.append(tuple(both(step + "-{}-" + part)
                                  for part in ("UpperLid", "LowerLid", "ApertureMask")))
            put_lids(tile, keys)
            yield face, atlas
