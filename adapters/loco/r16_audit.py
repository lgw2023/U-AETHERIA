"""Read-only R16 cross-run audit. Component counts are not an art verdict."""

import argparse
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from .r14_assets import load_json
from .r14_witness import save_json
from .r15_acceptance import forelock_islands, observed_lower_holes


def contacts(full, history):
    old = history / "full-clean"
    contacts = load_json(full / "neutral-contact.json")
    assert len(contacts) == 3 + 265 + 41
    # First three draws are source-canvas identity checks. The rest are stage frames.
    neutral, tenths = contacts[3:268], contacts[268:]
    samples = {"neutral": neutral, "tenths": tenths}
    (key,) = [r for r in neutral if r["yaw"] == 67.5]
    assert key["overlap"] == 51 and len(key["islands"]) == 1
    original = load_json(history / "forelock-key-freeze.json")
    assert (
        sha256((full / "atlas/G02-forelock-forelock.png").read_bytes()).hexdigest()
        == original["keyTextureSha256"]
    )
    assert np.allclose([r["yaw"] for r in tenths], np.arange(550, 591) / 10)
    for f in full.rglob("contact.json"):
        samples[f.parent.name] = load_json(f)
    groups = {}
    historical = []
    for group, rows in samples.items():
        base = old / group
        if group == "neutral":
            files = load_json(old / "neutral.json")["frames"]
        elif (base / "frames.json").exists():
            files = load_json(base / "frames.json")
            base = base / "rgba"
        else:
            files = None
        if files:
            assert np.allclose([r["yaw"] for r in files], [r["yaw"] for r in rows])
            failures = forelock_islands(files, base)
            index = {r["file"]: i for i, r in enumerate(files)}
            historical.extend(dict(group=group, **r, after=rows[index[r["file"]]]) for r in failures)
        groups[group] = dict(
            samples=len(rows),
            minAdjacent=min(r["adjacent"] for r in rows),
            detached=[r for r in rows if r["detached"]],
            noContact=[r for r in rows if not r["adjacent"]],
            splitBeforeComposition=sum(len(r["islands"]) > 1 for r in rows),
        )
    assert sum(len(v) for v in samples.values()) == 1619
    return dict(groups=groups, key=key, replayed=historical)


def holes(full, history):
    result = {}
    for n in (4, 8):
        result[n] = {}
        for label, folder in [("r15", history / "full-clean"), ("r16", full)]:
            rows = []
            for f in folder.glob("*/frames.json"):
                rows.extend(dict(r, file=f.parent.name + "/" + r["file"]) for r in load_json(f))
            assert len(rows) == 1032
            hits = observed_lower_holes(rows, n)
            result[n][label] = hits
    return result


def temporal(full):
    # Alpha-weighted RGB and alpha itself, measured at consecutive 0.25-degree poses.
    source = load_json(full / "neutral.json")["frames"]
    stats = {}
    for name, box, start, stop in [
        ("face", (210, 260, 409, 409), 60, 78.75),
        ("crown", (190, 52, 350, 154), 55, 59),
        ("coat", (157, 420, 401, 591), 15, 31.25),
        ("sleeve", (172, 420, 377, 617), 47.5, 71.25),
        ("cuff", (177, 557, 345, 682), 75, 90),
    ]:
        previous = None
        steps = []
        for r in source:
            yaw = r["yaw"]
            if not start <= yaw <= stop or yaw * 4 != int(yaw * 4):
                continue
            with Image.open(full / "neutral" / r["file"]) as im:
                now = np.array(im.crop(box), np.float32)
            now[..., :3] *= now[..., 3:] / 255
            if previous is not None:
                delta = np.abs(now - previous).max(axis=-1)
                steps.append(dict(endYaw=yaw, mean=float(delta.mean()), above32=int((delta > 32).sum())))
            previous = now
        stats[name] = dict(
            quarterSteps=len(steps),
            peak=max(steps, key=lambda s: s["mean"]),
            median=float(np.median([s["mean"] for s in steps])),
        )
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("full", "history", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    save_json(
        args.output,
        dict(
            contacts=contacts(args.full, args.history),
            lowerHoles=holes(args.full, args.history),
            motion=temporal(args.full),
        ),
    )


if __name__ == "__main__":
    main()
