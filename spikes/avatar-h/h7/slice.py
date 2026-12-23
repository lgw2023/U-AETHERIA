"""H7A offline cutter. Input directory contains approved unflattened A/B and side fill."""

import hashlib
import plistlib
import sys
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image

EXPECTED = {
    "master": "6ffdddb26cff5f2867965c99d5f58b84a0871fd3a3fc63851fa8313aa2508636",
    "fgA": "456ca70c6015641b1c4bd82e2f84163f033bcf414a1edd7fca3afaf0dc0092cf",
    "fgB": "1623c46acceb08d9c5b8969fcac2cc9633b327cf347faeda5fbac5fac3332037",
    "fill": "5fae464fb29da7d04703f006a6ab14b086b4a10fbac9b7f6f7ac461a3b5a7613",
}
H6 = "e9a94524339fdb45526b98e5d7609fd64cbf48e808cb56d40a92cfe9c3fec77c"
# Contact contours in the approved native inspection window. Concavities
# keep exposed paper and cloth out of the finger layers.
HANDS = {
    "A": [
        [
            (196, 361),
            (187, 305),
            (191, 279),
            (235, 231),
            (287, 242),
            (326, 259),
            (320, 273),
            (268, 263),
            (251, 266),
            (238, 282),
            (272, 276),
            (304, 286),
            (344, 306),
            (338, 321),
            (275, 301),
            (251, 310),
            (279, 307),
            (336, 321),
            (329, 337),
            (276, 330),
            (249, 341),
            (282, 333),
            (315, 337),
            (306, 353),
            (282, 355),
            (263, 366),
            (254, 383),
            (223, 400),
            (203, 387),
        ],
        [
            (680, 402),
            (702, 365),
            (696, 289),
            (664, 272),
            (606, 282),
            (607, 299),
            (648, 303),
            (662, 329),
            (631, 317),
            (560, 321),
            (554, 337),
            (566, 343),
            (630, 343),
            (648, 354),
            (614, 347),
            (548, 342),
            (544, 354),
            (553, 361),
            (612, 369),
            (642, 382),
            (602, 369),
            (557, 363),
            (556, 377),
            (606, 402),
            (613, 416),
            (625, 447),
            (667, 452),
        ],
    ],
    "B": [
        [
            (391, 320),
            (440, 244),
            (492, 214),
            (570, 215),
            (567, 241),
            (500, 238),
            (472, 256),
            (506, 246),
            (590, 248),
            (590, 267),
            (513, 269),
            (479, 282),
            (521, 273),
            (588, 267),
            (585, 284),
            (515, 295),
            (479, 312),
            (529, 296),
            (571, 290),
            (567, 305),
            (491, 333),
            (450, 366),
            (412, 376),
            (395, 367),
        ],
        [
            (698, 390),
            (653, 374),
            (577, 381),
            (571, 401),
            (626, 405),
            (586, 411),
            (476, 399),
            (468, 411),
            (533, 450),
            (588, 464),
            (672, 458),
            (694, 438),
        ],
    ],
}
# Wrist/sleeve seams and book envelope. Each wrist continues beneath the cuff.
CUTS = {
    "A": (
        [(240, 164), (669, 162), (644, 405), (450, 459), (267, 415)],
        [(165, 435), (173, 400), (203, 370), (257, 373), (252, 431), (182, 496)],
        [(609, 403), (683, 395), (712, 448), (696, 524), (607, 455)],
    ),
    "B": (
        [(477, 95), (716, 94), (716, 387), (477, 414)],
        [(333, 417), (368, 318), (407, 305), (426, 369)],
        [(657, 458), (684, 391), (728, 412), (732, 485)],
    ),
}


def read(source, name):
    if hashlib.sha256(source.read_bytes()).hexdigest() != EXPECTED[name]:
        raise ValueError(name)
    return Image.open(source).convert("RGBA")


def body(master, fill):
    # Replace the entire lower garment, including the empty exterior.
    # Extend the hidden pleats beneath both elbows. Keep the signed belt.
    a = np.array(master)[1280:].copy()
    b = np.array(fill.resize((1152, 768), Image.Resampling.LANCZOS))[512:]
    y, x = np.indices(a.shape[:2])
    for right in (False, True):
        edge = x if not right else 1151 - x
        # Sample only inside the clean flared side seam, then feather into
        # the original garment. All outer coverage comes from the new plate.
        # Keep belt studs outside the extension strip.
        row = b[:, ::-1] if right else b
        outline = np.argmax(row[:, :, 3] > 230, axis=1)[:, None]
        limit = np.maximum(outline + 9, 382 if right else 405)
        u = np.minimum(edge + 65 - np.maximum(y - 172, 0) * 0.5, limit).astype(int)
        side = row[y, u]
        weight = np.clip((335 - edge) / 10, 0, 1)
        weight *= np.maximum(
            np.clip((y - 40) / 24, 0, 1), np.clip((337 - edge) / 12, 0, 1)
        )
        a[:] = np.rint(a + (side.astype(float) - a) * weight[:, :, None])
    a[a[:, :, 3] < 9] = 0
    assert np.array_equal(a[:, 375:780], np.asarray(master)[1280:, 375:780])
    return a


def split(img, key):
    t = np.array(img)
    y, x = np.indices(t.shape[:2])

    def polygon(points):
        p = np.array(points) + [109 if key == "B" else 95, 816]
        mask = np.zeros(t.shape[:2], np.uint8)
        cv.fillPoly(mask, [np.rint((p + 0.5) * 192 / 181 - 0.5).astype(np.int32)], 1)
        return mask.astype(bool)

    book, left, right = map(polygon, CUTS[key])
    if key == "A":
        book |= (y < 1120) | ((x > 358) & (x < 813) & (y < 1158))
        book |= (x > 382) & (x < 752) & (y > 1220)
    else:
        book |= (y < 1100) | ((x >= 610) & (x < 869) & (y < 1264))
        book |= (x >= 623) & (x < 800) & (y < 1300)
    lh, rh = map(polygon, HANDS[key])
    # The two narrow triangles behind the hooked index fingers are not book.
    if key == "A":
        for gap in [
            [(240, 282), (250, 268), (251, 279)],
            [(650, 303), (656, 304), (660, 316), (649, 324)],
        ]:
            p = (np.array(gap) + [95, 816] + 0.5) * 192 / 181 - 0.5
            hole = np.zeros(t.shape[:2], np.uint8)
            cv.fillPoly(hole, [np.rint(p * 16).astype(np.int32)], 255, cv.LINE_AA, 4)
            t[:, :, 3] = np.rint(t[:, :, 3] * (1 - hole / 255))
    # Skin chroma resolves inter-digit slivers instead of assigning them to
    # the entire hand polygon. Outside the covers maintain the wrist joins.
    r, g, b = t[:, :, :3].astype(int).transpose(2, 0, 1)
    skin = (r > b + 9) & (r > 126)
    lh &= skin | ~book
    rh &= skin | ~book
    left &= ~book | skin
    right &= ~book | skin
    labels = np.where(x < 576, 1, 2)
    for i, mask in enumerate((book, left, right, lh, rh), 3):
        labels[mask] = i
    # Resolve small disconnected islands at grazing contacts.
    if key == "B":
        labels[(y > 1290) & (y < 1320) & (x > 605) & (x < 803) & (labels == 2)] = 7
        labels[(y < 1140) & (x > 545) & (x < 618) & (labels == 1)] = 6
    labels[t[:, :, 3] < 8] = 0
    for n in (1, 2, 6, 7, 4, 5):
        count, cc, stats, _ = cv.connectedComponentsWithStats(
            (labels == n).astype(np.uint8)
        )
        for i in range(1, count):
            if stats[i, cv.CC_STAT_AREA] < 340 and (
                n > 2 or (350 < stats[i, 0] < 815 and stats[i, 1] < 1300)
            ):
                mask = cc == i
                labels[mask] = (
                    3
                    if np.any(book & mask) or n < 3
                    else (4 if n == 6 else 5 if n == 7 else n - 3)
                )
    if key == "B":
        labels[(labels == 3) & (x < 618)] = 6
    planes = {}
    for i, kind in enumerate(
        ("sleeveL", "sleeveR", "book", "armL", "armR", "handL", "handR"), 1
    ):
        a = np.where((labels == i)[:, :, None], t, 0).astype(np.uint8)
        planes[kind] = a
    assert np.array_equal(
        sum(planes.values()), np.where((labels > 0)[:, :, None], t, 0)
    )
    return planes


def pack(master, folder, target):
    target.mkdir(mode=0o700)
    pages, entries = [], []

    def tile(name, rgba, x, y):
        h, w = rgba.shape[:2]
        assert 0 < w <= 508 and 0 < h <= 508 and rgba[:, :, 3].max() > 0
        data = np.pad(rgba, ((2, 2), (2, 2), (0, 0)), mode="edge").tobytes()
        entries.append(dict(key=name, page=len(pages), u=2, v=2, x=x, y=y, w=w, h=h))
        pages.append(dict(w=w + 4, h=h + 4, bytes=data))
        Image.fromarray(rgba).save(target / (name + ".png"))

    waist = body(read(master, "master"), read(folder / "fill.png", "fill"))
    for i in range(3):
        tile("body" + str(i), waist[:, 384 * i : 384 * (i + 1)], 384 * i, 1280)
    for key in "AB":
        planes = split(read(folder / ("fg" + key + ".png"), "fg" + key), key)
        for kind, a in planes.items():
            x, y, w, h = cv.boundingRect(a[:, :, 3])
            print(key, kind, x, y, w, h)
            tile(key + kind, a[y : y + h, x : x + w], x, y)
    manifest = dict(
        format="h-stage-v2/H7A",
        base="d043dcd9735245c2ca6a5da132a124091237d3b0fd4cd100ea17bcac52f7f000",
        face=H6,
        future=["pinch", "release", "rightArc"],
        pages=pages,
        entries=entries,
    )
    (target / "payload").write_bytes(plistlib.dumps(manifest, fmt=plistlib.FMT_BINARY))


if __name__ == "__main__":
    pack(*map(Path, sys.argv[1:]))
