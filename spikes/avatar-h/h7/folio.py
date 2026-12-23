"""H7B native-resolution signed sparse atlas. See README for the layer order."""

import hashlib
import plistlib
import sys
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image

from slice import H6, body, read, split

EXTRA = {
    "core": "0ecf58c60e628726a47c1bbfcea91d414a15e9e03a736891c5d93d8e896ec353",
    "grip": "134b2f534465daa84af501c25b005d426f2a666836e2f1b34fb7199360dd6f21",
    "free": "b941a2b41c23c7910daeddf62d4ceb86fa2e13ba4a70219b029e3501bddc0109",
    "leaf": "401c5527de8993ae8ef6ecfa2e9a10447b422ea157fbf393687bcc09a7ad1722",
}
LAYERS = [
    "torso",
    "open",
    "support",
    "rest",
    "pinch",
    "corner",
    "release",
    "leaf",
    "closed",
    "fold",
    "palm",
    "exposed",
    "hinge",
    "back",
]


def extra(root, key):
    path = root / (key + ".png")
    if hashlib.sha256(path.read_bytes()).hexdigest() != EXTRA[key]:
        raise ValueError(key)
    return np.array(Image.open(path).convert("RGBA"))


def atlas(planes):
    # Sparse 16-square blocks. Each tap resolves its own original coordinate,
    # so the sampler never crosses a physical page seam, even at subpixels.
    records = []
    index = []
    for p in planes:
        blocks = p[880:].reshape(41, 16, 72, 16, 4).transpose(0, 2, 1, 3, 4)
        for b in blocks.reshape(-1, 16, 16, 4):
            if b[:, :, 3].any():
                records.append(b.tobytes())
                index.append(len(records))
            else:
                index.append(0)
    return np.asarray(index, dtype="<u2").tobytes(), b"".join(records)


def cover(img, area, replacement):
    # Fill only the strip normally obscured by fingers. Sample the same
    # x column from the uncovered cloth to continue the foil spine.
    missing = area & (img[:, :, 3] < 255)
    img[missing] = replacement[missing]


def parts(master, source, replay):
    y, x = np.indices((1536, 1152))
    torso = np.zeros((1536, 1152, 4), np.uint8)
    torso[1280:] = body(read(master, "master"), read(source / "fill.png", "fill"))
    yield torso
    a = split(read(source / "fgA.png", "fgA"), "A")
    left = a["sleeveL"] + a["armL"] + a["handL"]
    right = a["sleeveR"] + a["armR"] + a["handR"]
    core = extra(replay, "core")
    core[left[:, :, 3] > 0] = 0
    before = core.copy()
    cover(
        core,
        (x > 356 + (y - 1046) * 0.11) & (x < 474) & (y > 1100) & (y < 1280),
        core[1086 + y % 17, x],
    )
    yield a["book"]
    yield left
    yield right

    # C isolates the corner below the index pad. The holes in the original
    # grip are preserved. D supplies only the moving side and the arched leaf.
    grip = extra(replay, "grip")
    mask = np.zeros(grip.shape[:2], np.uint8)
    cv.fillPoly(
        mask,
        [
            np.array(
                [
                    (644, 1078),
                    (644, 968),
                    (762, 961),
                    (776, 965),
                    (778, 981),
                    (768, 1045),
                ]
            )
        ],
        1,
    )
    yield np.where(mask[:, :, None], 0, grip)
    yield np.where(mask[:, :, None], grip, 0)
    yield extra(replay, "free")
    yield extra(replay, "leaf")
    b = split(read(source / "fgB.png", "fgB"), "B")
    closed = b["book"].copy()
    cover(
        closed,
        (x > 624) & (x < 858) & (y >= 1090) & (y <= 1287),
        closed[1070 + y % 17, x],
    )
    yield b["book"]
    yield b["sleeveL"] + b["armL"] + b["handL"]
    yield b["sleeveR"] + b["armR"] + b["handR"]
    yield np.where(((x > 630) & (y > 1110))[:, :, None], before, 0)
    side = (x > 356 + (y - 1046) * 0.11) & (x < 467) & (y > 1102) & (y < 1280)
    core[side] = core[1087 + y[side] % 16, x[side]]
    yield np.where(((x < 488) & (x > 340))[:, :, None], core, 0)
    # An intact spine and board behind both moving hands. The narrow
    # lower gold rule follows the uncovered corner's perspective.
    strip = (x >= 625) & (x < 751) & (y >= 1089) & (y < 1250)
    closed[strip] = closed[1080 + y[strip] % 8, x[strip]]
    closed[(x < 625) & (y >= 1089) & (y < 1250)] = 0
    bottom = (x > 662) & (x <= 867) & (y >= 1251)
    line = np.rint(1296 - (x - 662) * 0.096).astype(int)
    closed[bottom] = closed[1229 + y[bottom] % 16, x[bottom]]
    rule = bottom & (line - y >= 9) & (line - y <= 10)
    closed[rule] = [184, 142, 85, 255]
    closed[(y > line) & (x > 662)] = 0
    closed[(x >= 868) & (y > 1250)] = 0
    yield closed


def pack(master, source, replay, target):
    target.mkdir(mode=0o700)
    planes = list(parts(master, source, replay))
    for key, plane in zip(LAYERS, planes, strict=True):
        Image.fromarray(plane).save(target / (key + ".png"))
    table, data = atlas(planes)
    manifest = dict(
        format="h-stage-v2/H7B.1",
        base="d043dcd9735245c2ca6a5da132a124091237d3b0fd4cd100ea17bcac52f7f000",
        face=H6,
        layers=LAYERS,
        table=table,
        data=data,
    )
    (target / "payload").write_bytes(plistlib.dumps(manifest, fmt=plistlib.FMT_BINARY))
    print("blocks", len(data) // 1024, "table", len(table), "bytes", len(data))


if __name__ == "__main__":
    pack(*map(Path, sys.argv[1:]))
