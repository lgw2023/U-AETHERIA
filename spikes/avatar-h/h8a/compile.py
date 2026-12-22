"""Offline R03 -> tightly cropped, independent tiled linear-light pyramids."""
import argparse
import base64
import hashlib
import json
from pathlib import Path

import cv2 as cv
import numpy as np

MASTER = "078aad96cb995de2b3e9c7eebe2bab986c3e2ff2c0840b9a9fc3fcdf553cbb7f"
BASE_ATLAS = "ee811762c44f06c8a36f0670bb2a65874ab083dce11231ee2c5af8df54d2e8de"
ANKLES = {"shin.R", "shin.L", "boot.R", "boot.L"}
NAMES = "tail.R tail.L shin.R shin.L boot.R boot.L strap.R shorts panel.R panel.L mantle chest sleeve.R sleeve.L".split()


def classify(rgba):
    # Coordinates in half-resolution registration space, y relative to collar.
    y, x = np.mgrid[:2080, :800]
    y -= 440
    side = x >= 400
    ids = np.where(side, 1, 0).astype('uint8')
    def poly(points):
        m = np.zeros_like(ids)
        cv.fillPoly(m, [np.array(points) + [0, 440]], 1)
        return m.astype(bool)
    # Separate the exposed skin contour from cloth, retaining the painted AA.
    r, g, b, _ = rgba.astype('int16').transpose(2, 0, 1)
    legs = (y > 445) & (x >= 242) & (x < 561) & (r > 123) & (r-b > 4)
    legs &= (x > 238) & (x < 562)
    legs |= (y > 450) & (y < 780) & (((x > 264) & (x < 372)) | ((x > 424) & (x < 536)))
    legs |= (y >= 1000) & (x>220) & (x<580)
    ids[legs] += 2
    boots = (y >= 1240) & ~((y < 1288) & (r > 145) & (r-b > 5))
    ids[boots] = 4 + side[boots].astype('uint8')
    strap = poly([(245,590),(267,595),(292,598),(337,600),(387,592),(393,623),
                  (334,637),(330,646),(291,646),(287,638),(253,631)])
    ids[strap & ((r < 170) | (g < 145) | ((x>290)&(x<334)))] = 6
    ids[(y<=441) | poly([(214,369),(565,369),(583,488),(544,515),(507,527),
                        (503,519),(437,525),(406,521),(400,479),(393,520),
                        (359,525),(304,519),(300,527),(260,518),(222,489)])] = 7
    ids[poly([(292,280),(348,292),(300,527),(272,522),(245,511),(220,489),(234,366)])] = 8
    ids[poly([(453,292),(505,277),(554,352),(582,489),(551,507),(527,520),(506,527)])] = 9
    ids[y<295] = 11
    ids[poly([(0,0),(277,0),(282,130),(291,207),(286,296),(274,326),
              (253,415),(246,437),(231,449),(212,503),(157,660),(0,660)])] = 12
    ids[poly([(800,0),(532,0),(520,127),(513,214),(517,296),(529,325),
              (549,422),(564,447),(586,500),(643,659),(800,659)])] = 13
    ids[poly([(0,0),(799,0),(799,174),(605,174),(604,157),(539,134),
              (501,112),(461,82),(433,54),(380,55),(332,92),(276,130),
              (200,159),(206,172),(0,172)])] = 10
    ids[(y<3) | (rgba[:,:,3]==0)] = 255
    return ids


def layers(path, selected=None):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != MASTER:
        raise ValueError("expected signed-off R03")
    raw = cv.imdecode(np.frombuffer(data, np.uint8), -1)
    rgba = cv.cvtColor(raw, cv.COLOR_BGRA2RGBA)
    if rgba.shape != (4160,1600,4) or any(np.where(a[:,:,3])[0].max()!=3956 for a in np.hsplit(rgba,2)):
        raise ValueError("foot registration")
    ids = classify(cv.resize(rgba, (800,2080), interpolation=cv.INTER_AREA))
    a = rgba.astype('float32')/255
    rgb = a[:,:,:3]
    rgb[:] = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)*a[:,:,3:]
    image = cv.resize(a, (800,2080), interpolation=cv.INTER_AREA)
    delta = image - cv.GaussianBlur(image, (5,5), .85)
    gain = np.clip((np.arange(2080)-724)/80, 0, 1)[:,None,None]*.18
    image[:,:,:3] = np.clip(image[:,:,:3]+gain*delta[:,:,:3], 0, image[:,:,3:])
    for i, name in enumerate(NAMES):
        if selected is not None and name not in selected:
            continue
        mask = ids == i
        yy, xx = np.where(mask)
        x,y = xx.min(), yy.min()
        pad = [10,10,5,5,0,0,0,5,3,3,2,5,0,0][i]
        x,y = max(x-pad,0),max(y-pad,0)
        sl = np.s_[y:yy.max()+1+pad,x:xx.max()+1+pad]
        part = image[sl].copy()
        m = mask[sl]
        if pad:
            # Extend only under nearer opaque layers. Never dilate the exterior silhouette.
            distance, label = cv.distanceTransformWithLabels((~m).astype('uint8'),
                cv.DIST_L2, 5, labelType=cv.DIST_LABEL_PIXEL)
            under = (distance<=pad) & (ids[sl]>i) & (ids[sl]!=255) & (part[:,:,3]>.95)
            part[under] = part[m][label[under]-1]
            m |= under
        part[~m] = 0
        yield name, int(x), int(y), part


def encode(block):
    if not block[:, :, 3].any():
        return None
    pixels = block.copy()
    pixels[:, :, :3] = np.sqrt(pixels[:, :, :3])
    h, w = block.shape[:2]
    return np.pad(np.rint(pixels*255).astype("uint8"),
                  ((0, 16-h), (0, 16-w), (0, 0))).tobytes()


def blocks(rect, part, *, incremental=True):
    # Include the 5x5 sharpening kernel and the five-pixel occlusion pad.
    # Bounds contain both ankle edits in the pinned 1600x4160 master.
    x, y, w, h = rect
    if part is not None:
        px, py, image = part
        if (px, py, *image.shape[:2]) != (x, y, h, w):
            raise ValueError("changed layer registration")
    if part is not None and incremental:
        yy, xx = np.ogrid[y:y+h, x:x+w]
        dirty = ((yy >= 1560) & (yy < 1744) &
                 (((xx >= 272) & (xx < 366)) | ((xx >= 433) & (xx < 527))))
    while True:
        for row in range(0, h, 16):
            for col in range(0, w, 16):
                sl = np.s_[row:row+16, col:col+16]
                if part is None or (incremental and not dirty[sl].any()):
                    yield False, None
                else:
                    yield True, encode(image[sl])
        if w == h == 1:
            return
        w, h = max(1, w//2), max(1, h//2)
        if part is not None:
            # Match the full compiler's area footprints, including odd mip sizes.
            image = cv.resize(image, (w, h), interpolation=cv.INTER_AREA)
        if part is not None and incremental:
            dirty = cv.resize(dirty.astype("float32"), (w, h), interpolation=cv.INTER_AREA) > 0


def retouch(path, base):
    raw = base.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_ATLAS:
        raise ValueError("expected accepted R03 atlas")
    atlas = json.loads(raw)
    old = np.frombuffer(base64.b64decode(atlas["table"]), dtype="<u2")
    colors = base64.b64decode(atlas["colors"])
    parts = {name: (x, y, a) for name, x, y, a in layers(path, ANKLES)}
    table, tiles = [], []
    for name, rect in zip(NAMES, atlas["rects"], strict=True):
        changed = 0
        for dirty, new in blocks(rect, parts.get(name)):
            i = int(old[len(table)])
            prior = colors[(i-1)*1024:i*1024] if i else None
            if dirty and prior != new:
                changed += 1
            else:
                new = prior
            if new:
                tiles.append(new)
            table.append(len(tiles) if new else 0)
        print(name, "changed", changed)
    if len(table) != len(old) or len(tiles) > 5120:
        raise ValueError("invalid tile count")
    print("tiles", len(tiles), "table", len(table))
    atlas.update(source=MASTER, table=base64.b64encode(np.array(table, dtype="<u2")).decode(),
                 colors=base64.b64encode(b"".join(tiles)).decode())
    return atlas


def compile_atlas(path, *, parts=None, source=MASTER, version="H8A.1"):
    table, tiles, rects = [], [], []
    for name,x,y,a in (layers(path) if parts is None else parts):
        h,w = a.shape[:2]
        rects.append([x,y,w,h])
        before = len(tiles)
        for _, block in blocks(rects[-1], (x, y, a), incremental=False):
            if block:
                tiles.append(block)
            table.append(len(tiles) if block else 0)
        print(name,rects[-1],len(tiles)-before)
    if len(tiles)>5120 or len(table)>65536:
        raise ValueError("budget")
    enc = lambda b: base64.b64encode(b).decode()
    print("tiles",len(tiles),"table",len(table))
    return dict(source=source,version=version,names=NAMES,rects=rects,
                table=enc(np.array(table,dtype='<u2').tobytes()),colors=enc(b''.join(tiles)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument("master", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--base", type=Path, help="reuse accepted R03 sparse blocks")
    args = parser.parse_args()
    package = retouch(args.master, args.base) if args.base else compile_atlas(args.master)
    with args.out.open("x") as f:
        json.dump(package, f, separators=(",", ":"))
