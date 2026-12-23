"""H8A.2 R3. Read-only registered plates, linear premultiplication and sparse mips."""
import argparse
import hashlib
import json
from pathlib import Path

import cv2 as cv
import numpy as np

from compile import NAMES, compile_atlas

MASTER = "134f682aed641e240b9df869665ac70e3c4d7310e663cf714f099c75a7447fa6"
FILL = "b921cb12f65511a1ccf2f0b4825f8905c34b4ebf6a41fc5d3bd511e40fe64b55"


def read(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("plate digest")
    raw = cv.imdecode(np.frombuffer(data, np.uint8), -1)
    if raw.shape != (4160, 1600, 4) or raw.dtype != np.uint8:
        raise ValueError("registration")
    return cv.cvtColor(raw, cv.COLOR_BGRA2RGBA)


def linear(raw):
    a = raw.astype('float32') / 255
    rgb = a[:, :, :3]
    rgb[:] = np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)*a[:, :, 3:]
    return cv.resize(a, (800, 2080), interpolation=cv.INTER_AREA)


def classify(rgba):
    y, x = np.mgrid[:2080, :800]
    r, g, b, alpha = rgba.astype('int16').transpose(2, 0, 1)

    def line(points):
        return np.interp(y[:, :1], *zip(*points))

    # Follow the negative space between knees and between the staggered boots.
    split = line([(960,371),(1140,372),(1250,373),(1320,382),(1420,405),(1610,423),(1800,440)])
    right = x > split
    # Hide the split under the leg rather than in the exposed centre slit.
    ids = (x > 399).astype('uint8')
    skin = (r > 133) & (r-b > 5)
    inner = line([(953,220),(1000,228),(1080,245),(1150,262),(1250,284),(1380,280)])
    edge = line([(953,523),(1000,517),(1080,500),(1150,482),(1250,466),
                 (1300,475),(1350,498),(1400,517),(1500,536)])
    leg = (y >= 932) & (x >= inner-5) & (x <= edge+5) & skin
    leg |= (y >= 1509) | ((y >= 965) & (y < 1080) & (x >= inner+2) & (x <= 363))
    ids[leg] = 2 + right[leg].astype("uint8")
    boot = np.where(right, 1611, 1671)
    ids[(y >= boot) & ((y >= boot+58) | ~skin)] += 2
    strap = (x >= inner-2) & (x <= 365) & (y >= 1023) & (y <= 1082)
    ids[strap & (~skin | ((x >= 257) & (x <= 300) & (y >= 1031) & (y <= 1079)))] = 6

    def poly(i, points):
        cv.fillPoly(ids, [np.array(points, np.int32)], i)

    ids[y < 910] = 7
    poly(7, [(210,890),(535,890),(529,956),(443,982),(369,981),(366,975),(287,971),(220,950)])
    poly(8, [(267,711),(315,730),(258,969),(211,950),(182,928),(207,811)])
    poly(9, [(422,733),(495,720),(529,796),(564,938),(517,962),(443,995)])
    ids[y < 735] = 11
    # Inner edges of the sleeves, cuffs and hands. Keep the real air gaps.
    left = line([(518,292),(596,278),(650,283),(681,289),(720,277),(752,250),
                 (792,229),(842,207),(885,193),(907,190),(943,173),(960,172)])
    outer = line([(518,509),(580,518),(635,511),(690,510),(760,516),(800,525),
                  (837,528),(870,529),(892,542),(940,566),(961,584),
                  (1010,590),(1035,596),(1051,600),(1088,613)])
    ids[(x < left) & (y < 1060)] = 12
    ids[(x >= outer) & (y < 1090)] = 13
    poly(10, [(0,0),(799,0),(799,626),(604,626),(536,598),(480,556),
              (432,495),(372,496),(332,545),(271,587),(222,608),(0,608)])
    # Stop below the chin. Neither lips nor eyes ever enter a body mip.
    ids[(alpha == 0) | (y < 394) | ((abs(x-417) > 48) & (y < 410))] = 255
    return ids


def layers(master, underpaint):
    raw = read(master, MASTER)
    for half, sole in zip(np.hsplit(raw, [880]), (3956,3848)):
        for threshold, row in [(1,sole),(128,sole-1)]:
            if np.where(half[:, :, 3] >= threshold)[0].max() != row:
                raise ValueError("sole registration")
    ids = classify(cv.resize(raw, (800,2080), interpolation=cv.INTER_AREA))
    image = linear(raw)
    fill = linear(read(underpaint, FILL))
    # Back the nape with the adjacent inner mantle in the occluded strip.
    # Its upper edge is hidden by the moving head. Keep flyaway hair outside.
    for x in range(338, 492):
        if abs(x-417) > 32:
            for y in range(394, 423):
                if ids[y,x] == 255 or image[y,x,3] < 1:
                    image[y,x] += (1-image[y,x,3])*image[425,x]
                    ids[y,x] = 10
    delta = image - cv.GaussianBlur(image, (5,5), .85)
    gain = np.clip((np.arange(2080)-724)/80, 0, 1)[:,None,None]*.18
    image[:,:,:3] = np.clip(image[:,:,:3]+gain*delta[:,:,:3], 0, image[:,:,3:])
    for i, name in enumerate(NAMES):
        mask = ids == i
        yy, xx = np.where(mask)
        pad = [9,9,5,5,0,0,0,5,8,8,3,5,0,0][i]
        x, y = max(xx.min()-pad,0), max(yy.min()-pad,0)
        sl = np.s_[y:yy.max()+1+pad,x:xx.max()+1+pad]
        part, m = image[sl].copy(), mask[sl]
        if pad:
            distance, label = cv.distanceTransformWithLabels((~m).astype('uint8'),
                cv.DIST_L2, 5, labelType=cv.DIST_LABEL_PIXEL)
            under = (distance <= pad) & (ids[sl] > i) & (ids[sl] != 255) & (part[:,:,3] > .95)
            # Never grow a rear layer across an exterior gap. Use the registered
            # underpaint only behind arms, feathering to concealed edge bleed.
            part[under] = part[m][label[under]-1]
            covered = under & (ids[sl] >= 12) & (fill[sl][:,:,3] > 0)
            paint = fill[sl][covered]
            part[covered] = paint + part[covered]*(1-paint[:,3:])
            m |= under
        part[~m] = 0
        yield name, int(x), int(y), part


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    for arg in ("master", "underpaint", "out"):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    atlas = compile_atlas(args.master, parts=layers(args.master, args.underpaint),
                          source=MASTER, version="H8A.2-R3")
    atlas["underpaint"] = FILL
    with args.out.open("x") as f:
        json.dump(atlas, f, separators=(",", ":"))
