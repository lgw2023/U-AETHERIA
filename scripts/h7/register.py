"""Offline H7 source registration. Inputs are never modified."""
import argparse
import csv
import sys
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image

MASTER = (1152, 1536)
NATIVE = (1086, 1448)
POINTS = {"hair": (729, 321, 31), "collar": (590, 909, 40), "buckle": (603, 1418, 28)}
SEARCH = 32


def read(path, size):
    with Image.open(path) as im:
        if (im.format, im.mode, im.size) != ("PNG", "RGBA", size):
            raise ValueError(f"{path}: expected RGBA PNG {size}")
        if im.getextrema()[3][0] == im.getextrema()[3][1]:
            raise ValueError(f"{path}: constant alpha")
        return im.copy()


def normalize(im):
    if im.size != NATIVE:
        raise ValueError("expected native 1086x1448")
    return im.resize(MASTER, Image.Resampling.LANCZOS)


def gray(im):
    rgba = np.asarray(im)
    a = rgba[:, :, 3].astype(np.float32) / 255
    return cv.cvtColor(rgba, cv.COLOR_RGBA2GRAY) * a + 100 * (1 - a)


def measure(reference, source):
    g = gray(source)
    offsets, scores = [], []
    for x, y, r in POINTS.values():
        u, v = round(x * source.width / MASTER[0]), round(y * source.height / MASTER[1])
        patch = reference[y-r:y+r+1, x-r:x+r+1]
        k = SEARCH + r
        region = g[v-k:v+k+1, u-k:u+k+1]
        if patch.std() == 0:
            raise ValueError("empty landmark")
        _, score, _, (i, j) = cv.minMaxLoc(cv.matchTemplate(region, patch, cv.TM_CCOEFF_NORMED))
        if min(i, j) == 0 or max(i, j) == 2 * SEARCH or score < 0.8:
            raise ValueError("unreliable landmark, inspect manually")
        offsets.append((u+i-SEARCH-x, v+j-SEARCH-y))
        scores.append(score)
    return np.array(offsets, float), scores


def fit(offsets):
    """Minimize worst Euclidean residual over a single continuous translation."""
    a, b, c = offsets
    centers = [(a+b)/2, (b+c)/2, (c+a)/2]
    edges = np.array([b-a, c-a])
    if np.linalg.matrix_rank(edges) == 2:
        centers.append(a + np.linalg.solve(2*edges, (edges**2).sum(axis=1)))
    center = min(centers, key=lambda p: np.linalg.norm(offsets-p, axis=1).max())
    return -center, np.linalg.norm(offsets-center, axis=1)


def report(master, folder, stream):
    reference = gray(read(master, MASTER))
    writer = csv.writer(stream)
    cols = [f"{p}_{field}" for p in POINTS for field in ("dx", "dy", "ncc")]
    writer.writerow(["id", "space", *cols, "hair_buckle_half", "tx", "ty",
                     "hair_r", "collar_r", "buckle_r", "max_r", "gate"])
    passed = True
    for pose, name in zip("ABCD", ("A1", "B1", "C3", "D1")):
        image = read(folder / f"H7-{pose}.png", NATIVE)
        for space, im in (("native", image), ("master", normalize(image))):
            offsets, scores = measure(reference, im)
            shift, errors = fit(offsets)
            gate = "baseline"
            if space == "master":
                gate = "pass" if errors.max() <= 2 else "fail"
                passed &= gate == "pass"
            values = [v for xy, s in zip(offsets, scores) for v in (*xy, s)]
            values.extend([np.linalg.norm(offsets[0]-offsets[2])/2, *shift, *errors, errors.max()])
            writer.writerow([name, space, *(round(float(v), 5) for v in values), gate])
    return passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("selected", type=Path)
    args = parser.parse_args()
    sys.exit(0 if report(args.master, args.selected, sys.stdout) else 2)
