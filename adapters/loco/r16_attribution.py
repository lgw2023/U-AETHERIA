"""Audit the exact R15 inter-leg backgrounds without changing the rendered alpha."""

import argparse
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from . import r15_assets, r16_assets
from .r14_assets import load_json
from .r14_witness import SIZE, STAGE, save_json
from .r16_witness import plan_for
from .turn_witness import ticks

CASES = [
    ("neutral", "neutral-48.75.png", (269, 592, 13, 71, 424)),
    ("front-right-6step-R", "0089.png", (272, 590, 14, 72, 475)),
    ("front-right-4step-R", "0057.png", (272, 591, 12, 71, 433)),
]


def boundary(image, layers, expected):
    """Measure left/right facing material, preserving all ambiguous boundary pixels."""
    _, labels, stats, _ = cv2.connectedComponentsWithStats(
        (image[..., 3] < 128).astype("uint8"), connectivity=8
    )
    (component,) = np.where((stats == expected).all(axis=1))[0]
    cells = labels == component
    alpha = np.stack([layer[..., 3] for layer in layers.values()])
    transmission = np.ones_like(alpha[0])
    contribution = np.zeros_like(alpha)
    for i in reversed(range(len(alpha))):
        contribution[i] = transmission * alpha[i]
        transmission *= 1 - alpha[i] / 255
    owner = np.asarray(list(layers))[contribution.argmax(axis=0)]
    edges = {}
    spans = []
    for row in np.flatnonzero(cells.any(axis=1)):
        xx = np.flatnonzero(cells[row])
        spans.append([int(row), int(xx.min()), int(xx.max() + 1)])
    for side, col, offset in [("left", 1, -1), ("right", 2, 0)]:
        edges[side] = dict(Counter(str(owner[row, s[col] + offset]) for s in spans for row in [s[0]]))
    return cells, dict(
        boundsAndArea=expected,
        adjacent=edges,
        halfOpenSpans=spans,
        fullyTransparent=int(np.count_nonzero(cells & (image[..., 3] == 0))),
    )


def pose(group, file, history):
    if group == "neutral":
        return 48.75, np.asarray(STAGE.origin_xy_px), {}
    plan = plan_for(group)
    source = next(r for r in load_json(history / group / "frames.json") if r["file"] == file)
    (at,) = [x for x in ticks(plan.duration, 60) | ticks(plan.duration, None) if float(x) == source["time"]]
    dynamic = plan.sample(at)
    assert dynamic.yaw == source["yaw"]
    return (
        dynamic.yaw,
        np.asarray(STAGE.project(dynamic.root_world)),
        dict(feet=dynamic.feet, root_depth=dynamic.root_world[0]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assets", type=Path, nargs=4)
    for key in ("g02", "art", "history", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    args.out.mkdir(mode=0o700)
    records = []
    for version, module, extra in [("r15", r15_assets, {}), ("r16", r16_assets, dict(art=args.art))]:
        rig, *_ = module.build(*args.assets, SIZE, head_reference=args.g02, **extra)
        for group, file, expected in CASES:
            yaw, origin, kwargs = pose(group, file, args.history)
            draws, _ = rig.pose_parts(yaw, origin, 620, **kwargs)
            image, _ = rig.renderer.draw(draws)
            if version == "r15":
                base = args.history / group
                with Image.open((base if group == "neutral" else base / "rgba") / file) as ref:
                    assert np.array_equal(np.asarray(ref), image)
            layers = {}
            for name, q, points, amount in draws:
                layer = np.zeros(image.shape, "float32")
                rig.renderer.tracks[name].sample_into(layer, q, points, amount)
                layers[name] = layer
            cells, data = boundary(image, layers, expected)
            records.append(dict(version=version, group=group, file=file, yaw=yaw, **data))
            Image.fromarray(cells).save(args.out / f"{version}-{group}-space.png")
            Image.fromarray(image[549:688, 196:360]).save(args.out / f"{version}-{group}-crop.png")
        del rig
    save_json(args.out / "spans.json", records)


if __name__ == "__main__":
    main()
