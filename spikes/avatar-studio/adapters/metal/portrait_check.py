"""Read-only regression on FloatTests BGRA and the optional real-window trace."""
import argparse
import json
from pathlib import Path

import numpy as np


def require(test, reason):
    if not test:
        raise ValueError(reason)


def matrix(path):
    def pixels(label):
        return np.fromfile(path / (label + ".bgra"), dtype=np.uint8).reshape(768, 576, 4)

    base = pixels("neutral")
    for label in ["left", "right", *(f"lid{i}" for i in range(13)), *(f"lip{i}" for i in range(7))]:
        frame = pixels(label)
        require(np.array_equal(frame[:, :, 3], base[:, :, 3]), label + " changed silhouette")
        require((frame[:, :, :3] <= frame[:, :, 3:]).all(), label + " not premultiplied")
        y, x = np.where(np.any(frame != base, axis=2))
        if label.startswith("lip"):
            require(((x >= 268) & (x < 311) & (y >= 313) & (y < 342)).all(), "lip spill")
        else:
            require(((x >= 202) & (x < 373) & (y >= 234) & (y < 319)).all(), "eye spill")

    require(np.array_equal(pixels("blindLeft"), pixels("blindRight")), "iris visible at full closure")
    moving = np.any(pixels("left") != pixels("right"), axis=2)
    require(moving[270:311, 225:273].sum() > 300 and moving[270:311, 300:345].sum() > 300,
            "both irises must move")
    y, x = np.where(moving)
    require(((y >= 270) & (y < 311) & (((x >= 225) & (x < 273)) | ((x >= 300) & (x < 345)))).all(),
            "gaze outside apertures")
    blue = []
    for i in range(13):
        bgr = pixels(f"lid{i}")[270:315, 228:348].astype(int)
        blue.append(int((bgr[:, :, 0] - bgr[:, :, 2] > 50).sum()))
    require(all(b <= a+6 for a, b in zip(blue, blue[1:])) and blue[0] > 3*blue[-1], "non-monotone blink")
    mouths = [pixels(f"lip{i}")[319:338, 272:304] for i in range(7)]
    require(len({a.tobytes() for a in mouths}) == 7, "repeated shape")
    centers = []
    for a in mouths:
        _, x = np.where(a[:, :, 1] < 191)
        centers.append(float((x.min()+x.max()+1)/2+272))
    require(max(centers)-min(centers) <= .5, "horizontal lip jump")
    return dict(lipCenters=centers, bluePixels=blue, changedGazePixels=int(moving.sum()))


def window(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    require(rows and all(r["transparent"] and r["inside"] and r["peak"] <= 24 << 20 for r in rows),
            "window visibility or cache")
    require(all(a["seq"] < b["seq"] and a["t"] < b["t"] for a, b in zip(rows, rows[1:])), "clock")
    t0 = rows[0]["t"]
    spoken = [r for r in rows if r["articulating"]]
    require(spoken and all(r["viseme"] == 0 and r["lips"][0] == 1 for r in rows if not r["open"]),
            "speech gate")
    counts = [sum(r["lips"][i] > .55 for r in spoken) for i in range(7)]
    require(min(counts) > 0, "not all shapes reached the window")
    require(any(12 < r["t"]-t0 < 13 and r["open"] for r in rows), "no audio before stop")
    tail = [r for r in rows if r["t"]-t0 > 13.2]
    require(tail and all(not r["open"] and not r["articulating"] for r in tail), "late audio")
    blink = [r["blink"] for r in rows if 4.7 < r["t"]-t0 < 5.4]
    require(blink and max(blink) == 1 and blink[0] == blink[-1] == 0 and
            len(set(blink)) >= 6, "missing continuous blink")
    gaze = [r["gaze"] for r in rows]
    require(min(gaze) < -.5 and max(gaze) > .5, "no bilateral follow")
    return dict(frames=len(rows), speechFrames=len(spoken), dominantShapes=counts,
                gaze=[min(gaze), max(gaze)], blink=blink, peak=max(r["peak"] for r in rows),
                elapsed=rows[-1]["t"]-t0, silentAfterStop=len(tail))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("--window", type=Path)
    args = parser.parse_args()
    result = matrix(args.matrix)
    if args.window:
        result["window"] = window(args.window)
    print(json.dumps(result, indent=2))
