"""Compare actual neutral and turn frames and record separate delivery gates."""

import argparse
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .r14_assets import load_json
from .r14_witness import save_json
from .r15_review import pixel_diff


def rgba(path):
    with Image.open(path) as image:
        return np.asarray(image)


def observed_lower_holes(rows, adjacency):
    """Use the R14 lower-body filter. A component here still needs art review."""
    field = "fourNeighbors" if adjacency == 4 else "eightNeighbors"
    hits = [(hole[-1], r["file"], r["yaw"], hole[:4]) for r in rows
            for hole in r[field]["holes"] if hole[1] >= 445 and hole[-1] >= 8]
    return dict(count=len(hits), affectedFrames=len({row[1] for row in hits}),
                largest=max(hits, default=None))


def isolated_top_components(alpha):
    _, _, stats, _ = cv2.connectedComponentsWithStats(
        (alpha >= 128).astype(np.uint8), connectivity=8
    )
    foreground = stats[1:]
    if not len(foreground):
        return []
    body = int(foreground[:, cv2.CC_STAT_AREA].argmax())
    return [row.tolist() for i, row in enumerate(foreground)
            if i != body and row[cv2.CC_STAT_TOP] < 125 and row[cv2.CC_STAT_AREA] >= 4]


def forelock_islands(rows, directory):
    hits = []
    for row in rows:
        if not 55 <= row["yaw"] <= 81.25:
            continue
        alpha = rgba(directory / row["file"])[..., 3]
        hits.extend(dict(yaw=row["yaw"], file=row["file"], component=part)
                    for part in isolated_top_components(alpha))
    return hits


def compare_dynamic(new, old):
    groups, endpoints, totals = {}, {}, 0
    for frames in sorted(new.glob("*/frames.json")):
        group = frames.parent.name
        rows = load_json(frames)
        history = load_json(old / group / "frames.json")
        assert [(r["time"], r["yaw"], r["support"]) for r in rows] == [
            (r["time"], r["yaw"], r["support"]) for r in history
        ], group
        rgba_dir = frames.parent / "rgba"
        keys = [0, 90] if group.startswith("front-") else [90, 0]
        endpoints[group] = [
            pixel_diff(rgba(rgba_dir / row["file"]), rgba(new / "neutral" / f"neutral-{yaw:05.2f}.png"))
            for row, yaw in zip((rows[0], rows[-1]), keys, strict=True)
        ]
        assert all(diff["countsAbove"][0] == diff["maskXor"] == 0 for diff in endpoints[group]), group
        feet = [foot for row in rows for foot in row["feet"].values()]
        assert all(f["drawnYaw"] == f["yaw"] for f in feet)
        assert all(f["world"] == f["anchor"] and f["yaw"] == f["contactYaw"]
                   for f in feet if f["support"])
        ratios = [row["minimumAreaRatio"] for row in rows]
        assert min(ratios) > 0
        timings = np.array([row["renderMs"] for row in rows])
        groups[group] = dict(
            frames=len(rows), minimumAreaRatio=min(ratios),
            maxCuffScale=max(f["knee"]["cuffWidthScale"] for f in feet),
            minCuffScale=min(f["knee"]["cuffWidthScale"] for f in feet),
            maxAnkleShiftPx=max(f["knee"]["cuffJoinShiftPx"] for f in feet),
            supportWorldAndYawLocked=True,
            lowerHoles={adj: dict(r14=observed_lower_holes(history, adj),
                                  r15=observed_lower_holes(rows, adj)) for adj in (4, 8)},
            detachedForelockComponents=forelock_islands(rows, rgba_dir),
            renderMs={str(q): float(np.percentile(timings, q)) for q in (50, 95, 100)},
        )
        totals += len(rows)
    assert totals == 1032 and len(groups) == 6
    return dict(frameCount=totals, groups=groups, stableEndpointComparison=endpoints)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("new", "baseline", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    new = load_json(args.new / "neutral.json")
    previous = load_json(args.baseline / "neutral.json")
    baseline_angles = {r["yaw"] for r in previous["frames"]}
    angles = {r["yaw"] for r in new["frames"]}
    assert len(baseline_angles) == 77 and baseline_angles <= angles
    keys = {art: {k: v for k, v in result.items() if k != "report"}
            for art, result in new["endpoints"].items()}
    assert all(item["solidRGBAChanged"] == item["solidMaskChanged"] == 0 and item["alphaMax"] <= 2
               for item in keys.values()), keys
    dynamic = compare_dynamic(args.new, args.baseline)
    report = dict(
        nominalNeutralCount=len(baseline_angles),
        extraNeutralCount=len(angles - baseline_angles),
        keyIdentity=keys,
        neutralLowerHoles={adj: dict(r14=observed_lower_holes(previous["frames"], adj),
                                     r15=observed_lower_holes(new["frames"], adj)) for adj in (4, 8)},
        isolatedForelockComponents=forelock_islands(new["frames"], args.new / "neutral"),
        inheritedKeyTopology=new["originalTopology"],
        dynamic=dynamic,
    )
    save_json(args.output, report)


if __name__ == "__main__":
    main()
