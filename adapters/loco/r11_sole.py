"""Build the S05 contact contour from the verified LOCO-R02-B boot layers."""
import argparse
from hashlib import sha256
import json
from math import atan, degrees
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from PIL import Image

from loco2.assets import FrozenS05, ROOT, digest

ARCHIVE = "Qiguang-C03-LOCO-R02-B-review.zip"
ARCHIVE_SHA256 = "b5ea4f2c2673ac8cc9c3fbe1aaf0b20a12d10bbd2bfa862fd34c3f445a40c593"
PROFILE = Path(__file__).parent / "profiles/s05-r11-sole-v1.json"


def lower_hull(points):
    hull = []
    for x, y in points:
        while len(hull) >= 2:
            (a, b), (c, d) = hull[-2:]
            if (c-a)*(y-b) < (d-b)*(x-a):
                break
            hull.pop()
        hull.append((x, y))
    return hull


def events(outward):
    return [dict(angleDegrees=degrees(atan((p[1]-q[1])/(q[0]-p[0]))), old=p, new=q)
            for p, q in zip(outward, outward[1:])]


def sole(rig, side, archive, output):
    left, top, _, _ = rig.verify.LOWER
    layers = [part for part in rig.neutral_stack if part.name in rig.boot_names[side]]
    sources = []
    for part in layers:
        key, = [key for key in rig.assets if Path(key).stem == part.name and key.endswith(".png")]
        path = "frozen-s05/" + key
        frozen = rig.assets[key]
        if sha256(archive.read(path)).hexdigest() != frozen["sha256"]:
            raise ValueError(f"Archive texture differs from frozen manifest: {path}")
        sources.append(dict(id=part.name, path=path, sha256=frozen["sha256"], sourceOrigin=part.xy))

    alpha = rig.verify.local(layers, full_reveal=True)[..., 3]
    return measure_sole(alpha, [left, top], baseline=rig.contact[side], sources=sources,
                        side=side, output=output)


def measure_sole(alpha, origin, *, baseline, sources, side, output, heel_sign=-1):
    left, top = origin
    mask = alpha >= 128
    y, x = np.where(mask)
    if output:
        Image.fromarray(mask).save(output / f"{side}-boot-alpha128.png")
    columns = {}
    runs = []
    for row in np.unique(y):
        xs = np.flatnonzero(mask[row])
        groups = np.split(xs, np.flatnonzero(np.diff(xs) != 1) + 1)
        runs.append([int(row)+top, [[int(g[0])+left, int(g[-1])+left+1] for g in groups]])
        columns.update((int(col)+left, int(row)+top) for col in xs)
    contour = sorted(columns.items())
    hull = lower_hull(contour)
    ground = int(y.max())+top
    heel = next(i for i, point in enumerate(hull) if point[1] == ground)
    toe = len(hull)-1-next(i for i, point in enumerate(reversed(hull)) if point[1] == ground)
    heel_chain = hull[heel::-1] if heel_sign < 0 else hull[toe:]
    toe_chain = hull[toe:] if heel_sign < 0 else hull[heel::-1]
    return dict(sources=sources, pixels=int(mask.sum()), rows=runs, supportHull=hull, contour=contour,
                maskOrigin=[left, top], neutral=dict(y=ground, spansXHalfOpen=runs[-1][1],
                referencePoint=baseline["source_xy_px"], projectionOffsetY=baseline["offset_y_source_px"]),
                heel=dict(point=heel_chain[0], events=events(heel_chain)),
                toe=dict(point=toe_chain[0], events=events(toe_chain)))


def build(output=None):
    if digest(ROOT / ARCHIVE) != ARCHIVE_SHA256:
        raise ValueError("LOCO-R02-B review archive identity mismatch")
    rig = FrozenS05()
    with ZipFile(ROOT / ARCHIVE) as archive:
        sides = {side: sole(rig, name, archive, output) for side, name in (("right", "R"), ("left", "L"))}
    return dict(version=1, sourceArchive=dict(filename=ARCHIVE, sha256=ARCHIVE_SHA256),
                frozenManifestSha256=digest(ROOT / "data/frozen-s05.json"),
                coordinates=dict(source="integer pixel centers, x right, y down", gpuCenterOffset=[.5, .5],
                movementAnchor=rig.spec["movement_anchor_source_px"],
                pixelsPerCharacterHeight=rig.spec["source_px_per_character_height"],
                world="X lateral, Y up, Z forward. Both soles have world ground Y=0."),
                threshold=128, composition="LOCO verify.local full_reveal, visible registered parts in frozen order",
                sides=sides)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--write-profile", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = json.dumps(build(args.output), separators=(",", ":"), ensure_ascii=False) + "\n"
    if args.write_profile:
        PROFILE.write_text(data)
    if PROFILE.read_text() != data:
        raise ValueError("Measured contact contour differs from the versioned profile")
    (args.output / PROFILE.name).write_text(data)


if __name__ == "__main__":
    main()
