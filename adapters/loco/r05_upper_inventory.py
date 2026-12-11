"""Measure actual upper-body disocclusion and assemble private artwork references."""
import argparse
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from loco2.assets import digest, read
from tools.certify_b import save

from r04_profiles import load_profile
from r04_assets import ASSET_IDS, G02_CROP

SLEEVE = "Fixed-Near-Sleeve-Hand"
CONFIG = {
    "s04": dict(side="left", box=(487, 906, 615, 1131), window=(430, 877, 670, 1169)),
    "s05": dict(side="right", box=(476, 903, 602, 1122), window=(418, 872, 665, 1160)),
}
FOUR = ndimage.generate_binary_structure(2, 1)
EIGHT = ndimage.generate_binary_structure(2, 2)
MAGENTA = (236, 46, 151, 255)


def metric(mask):
    ys, xs = np.where(mask)
    box = list(map(int, (xs.min(), ys.min(), xs.max()+1, ys.max()+1))) if len(xs) else None
    return dict(pixels=len(xs), bbox_xyxy=box)


def render_part(part, size):
    image = Image.new("RGBA", size)
    image.paste(part.image, tuple(map(int, part.xy)))
    return np.asarray(image)


def opens_holes(alpha, neutral, connectivity):
    solid = alpha >= 128
    return ndimage.binary_fill_holes(solid, structure=connectivity) & ~solid & neutral


def shifted(pixels, amount):
    height, width = pixels.shape[:2]
    y, x = np.ogrid[:height, :width]
    weight = np.clip((y-20)/125, 0, 1)
    offset = np.rint(amount * weight*weight*(3-2*weight)).astype(int)
    source = x - offset
    return np.where(((source >= 0) & (source < width))[..., None],
                    pixels[y, np.clip(source, 0, width-1)], 0)


def artwork(direction, materials, output):
    _, rig, _, _ = load_profile(direction, materials)
    config = CONFIG[direction]
    expected = rig.scene.expected
    size = expected.shape[1::-1]
    sleeve = next(part for part in rig.neutral_stack if part.name == SLEEVE)
    rgba = np.asarray(sleeve.image)
    left, top = map(int, sleeve.xy)
    right, bottom = left+sleeve.image.width, top+sleeve.image.height
    assert (left, top, right, bottom) == config["box"]
    assert np.array_equal(expected[top:bottom, left:right][rgba[..., 3] > 0], rgba[rgba[..., 3] > 0])
    behind = [part for part in rig.neutral_stack if part.visible and part.name != SLEEVE]
    native = Image.new("RGBA", size)
    for part in behind:
        native.alpha_composite(part.compositing_pixels(), tuple(map(int, part.xy)))
    all_backing = native.copy()
    if direction == "s04":
        names = set(rig.native.R_NAMES.values()) | {rig.native.G02_R, rig.native.G02_L, rig.native.G02_HEM}
        donors = [rig.rig.candidates[name] for name in sorted(names)]
        with Image.open(materials / f"{ASSET_IDS['s04']}.png") as increment:
            donors.append(rig.native.Part(ASSET_IDS["s04"], increment.convert("RGBA"),
                                          (G02_CROP[0], G02_CROP[1] + 2)))
    else:
        donors = [rig.scene.parts[name] for name in rig.scene.parts if name not in rig.native.ORIGINAL]
        donors += rig.neutral_stack[:1]
    donor_layers = []
    for part in donors:
        pixels = render_part(part, size)
        all_backing.alpha_composite(part.image, tuple(map(int, part.xy)))
        box = metric(pixels[..., 3] >= 128)["bbox_xyxy"]
        donor_layers.append(dict(id=part.name, box=box))

    solid = expected[..., 3] >= 128
    neutral_open = {n: solid | ~ndimage.binary_fill_holes(solid, structure=c)
                    for n, c in ((4, FOUR), (8, EIGHT))}
    union = np.zeros(solid.shape, dtype=bool)
    rows = []
    label_images = {}
    # Extend horizontally so clipping never changes the original sleeve perimeter.
    sleeve_owned = render_part(sleeve, size)[..., 3] >= 128
    padded = np.pad(rgba, ((0, 0), (8, 8), (0, 0)))
    for amount in (-8, -4, -2, -1, 1, 2, 4, 8):
        arm = Image.fromarray(shifted(padded, amount))
        full = native.copy()
        full.alpha_composite(arm, (left-8, top))
        alpha = np.asarray(full)[..., 3]
        holes = {n: opens_holes(alpha, neutral_open[n], c) for n, c in ((4, FOUR), (8, EIGHT))}
        # Composite all registered lower-body donor material at rest for an upper bound.
        placed = all_backing.copy()
        placed.alpha_composite(arm, (left-8, top))
        support = np.asarray(placed)[..., 3]
        lost = solid & (alpha < 128) & sleeve_owned
        uncovered = lost & (support < 128)
        union |= uncovered
        rows.append(dict(dx=amount, holes4=metric(holes[4]), holes8=metric(holes[8]),
                         unsupported=metric(uncovered),
                         holes4_optimistic=metric(opens_holes(support, neutral_open[4], FOUR))))
        if abs(amount) == 8:
            tinted = full.copy()
            tinted.paste(MAGENTA, mask=Image.fromarray(uncovered))
            label_images[amount] = tinted.crop(config["window"])

    natural = Image.fromarray(expected)
    hand = Image.fromarray(rgba)
    hand.save(output / f"{direction}-near-sleeve.png")
    natural.crop(config["window"]).save(output / f"{direction}-clean-registration.png")
    Image.fromarray(union).crop(config["window"]).save(output / f"{direction}-exposure-union.png")
    plate = [natural.crop(config["window"]), native.crop(config["window"]), *label_images.values()]
    return dict(side=config["side"], box=config["box"], work_window=config["window"],
                frozen_rgba_sha256=sha256(expected.tobytes()).hexdigest(),
                sleeve_rgba_sha256=sha256(rgba.tobytes()).hexdigest(),
                original_layers=[p.name for p in behind], registered_donors=donor_layers,
                unsupported_union=metric(union), rows=rows), plate


def references(index_path, roots, cubism, output):
    records, thumbnails = [], []
    index = read(index_path)
    for asset in index["assets"]:
        if not asset["id"].startswith(("keypose.", "book.", "contact.")):
            continue
        candidates = (root / asset["filename"] for root in roots)
        path = next((item for item in candidates if item.is_file() and item.stat().st_size == asset["bytes"]
                     and digest(item) == asset["sha256"]), None)
        if path is None:
            records.append(dict(id=asset["id"], status="missing"))
            continue
        with Image.open(path) as picture:
            photo = picture.convert("RGBA")
        records.append(dict(id=asset["id"], filename=path.name, bytes=asset["bytes"], sha256=asset["sha256"],
                            size=photo.size, status="verified-original", use="pose-reference"))
        photo.thumbnail((132, 172), Image.Resampling.LANCZOS)
        thumbnails.append((asset["id"], photo))
    for category, filename in (("articulation", "arm-L.png"), ("articulation", "arm-R.png"),
                               ("gesture", "wrists.png"), ("gesture", "wave-sequence.png"), ("articulation", "combined.png")):
        if category not in cubism:
            continue
        matches = sorted(cubism[category].rglob(filename))
        if not matches:
            continue
        path = matches[0]
        with Image.open(path) as picture:
            photo = picture.convert("RGBA")
        records.append(dict(id=category, filename=path.name, sha256=digest(path), size=photo.size, use="front-rig-reference"))
        photo.thumbnail((132, 172), Image.Resampling.LANCZOS)
        thumbnails.append((category + "/" + filename, photo))
    board = Image.new("RGBA", (6*152, ((len(thumbnails)+5)//6)*206), (231, 226, 217, 255))
    draw = ImageDraw.Draw(board)
    for i, (label, photo) in enumerate(thumbnails):
        x, y = (i % 6)*152, (i//6)*206
        board.alpha_composite(photo, (x+(152-photo.width)//2, y+20))
        draw.text((x+6, y+4), label.split("/")[-1], fill=(32, 36, 41))
    board.convert("RGB").save(output / "local-material-inventory.png")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--raw", type=Path, action="append", required=True)
    parser.add_argument("--articulation", type=Path, required=True)
    parser.add_argument("--gesture", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    art, plates = {}, {}
    for view in CONFIG:
        art[view], plates[view] = artwork(view, args.materials, args.output)
    inventory = references(args.index, args.raw, {"articulation": args.articulation, "gesture": args.gesture}, args.output)
    for part in ("CoatSeamL.png", "CoatSeamR.png"):
        path = args.articulation / "construction" / part
        with Image.open(path) as image:
            inventory.append(dict(id=part, sha256=digest(path), size=image.size,
                                  use="registered-front-only; independent side seams do not share this chart"))
    headings = ["Neutral reference", "Near sleeve removed", "Diagnostic -8 px", "Diagnostic +8 px"]
    board = Image.new("RGBA", (1040, 664), (230, 223, 211, 255))
    draw = ImageDraw.Draw(board)
    for i, view in enumerate(CONFIG):
        y = 10 + i*326
        window = art[view]["work_window"]
        side = art[view]["side"]
        draw.text((12, y), f"{view.upper()} / anatomical {side} near arm / window {window}", fill=(28, 33, 40))
        for col, (heading, panel) in enumerate(zip(headings, plates[view], strict=True)):
            x = 12 + col*258
            draw.text((x, y+19), heading, fill=(28, 33, 40))
            board.alpha_composite(panel, (x, y+36))
    board.convert("RGB").save(args.output / "Qiguang-R05-registration-board.png")
    save(args.output / "upper-inventory.json", dict(views=art, reference_inventory=inventory))


if __name__ == "__main__":
    main()
