"""Reproduce the R15 cadences, projected material contacts and 1x movies."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
from functools import partial
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import cv2
import numpy as np
from PIL import Image

from . import r14_controls, r14_witness as w, r15_witness
from .multiview import areas
from .r14_assets import load_json
from .r15_acceptance import compare_dynamic, observed_lower_holes
from .r15_review import draw_trace
from .r16_assets import build
from .r16_surfaces import COAT, DOMAINS, FACE, REFERENCES, SEATS, SLEEVE_TARGET, SLEEVE_UV, STEM
from .turn import TurnPlan, TurnProfile
from .turn_witness import PROFILE


def mask(coverage, size):
    dst = np.zeros(size[::-1], np.uint8)
    if coverage is not None:
        a, x, y = coverage
        dst[y : y + a.shape[0], x : x + a.shape[1]] = a >= 128
    return dst


class Contacts:
    """Observe the actual draw calls, before the next material overwrites a pixel."""

    def __init__(self, rig):
        self.events = []
        self.rig = rig
        for name in ("head", "forelock"):
            track = rig.renderer.tracks[name]
            track.sample_into = partial(self.observe, name, track.sample_into)

    def observe(self, name, fn, target, yaw, vertices, backing_amount):
        ret = fn(target, yaw, vertices, backing_amount)
        solid = mask(ret[1], target.shape[1::-1])
        if name == "head":
            self.head = solid
        else:
            joint = solid & self.head
            adjacent = cv2.dilate(self.head, np.ones((3, 3), np.uint8)) & solid
            n, _, parts, _ = cv2.connectedComponentsWithStats(solid, connectivity=8)
            islands = sorted(parts[1:, 4].tolist(), reverse=True)
            # Anchor on the largest visible piece. Tiny crown ownership
            # fragments in E02 are already joined in the composited image.
            n, labels, stats, _ = cv2.connectedComponentsWithStats(
                (target[..., 3] >= 127.5).astype(np.uint8), connectivity=8
            )
            body = 1 + int(stats[1:, 4].argmax())
            detached = int(np.count_nonzero(solid & (labels != body)))
            self.events.append(
                dict(
                    yaw=float(yaw),
                    overlap=int(joint.sum()),
                    adjacent=int(adjacent.sum()),
                    islands=islands,
                    detached=detached,
                    highest=int(np.flatnonzero(solid.any(axis=1))[0]),
                )
            )
        return ret


def plan_for(group):
    src, dst, steps, lead = group.split("-")
    return TurnPlan(
        TurnProfile.read(load_json(PROFILE)),
        src,
        dst,
        (0, 0, 0),
        w.STAGE,
        pairs=int(steps[0]) // 2,
        lead=lead,
    )


def supplement(rig, group, out):
    out.mkdir()
    rows = []
    plan = plan_for(group)
    for i in range(int(plan.duration * 240) + 1):
        pose = plan.sample(Fraction(i, 240))
        if i % 4 == 0 or not any(a <= pose.yaw < b for a, b in r15_witness.DENSE_RANGES):
            continue
        started = perf_counter()
        image, data = rig.draw(
            pose.yaw,
            np.asarray(w.STAGE.project(pose.root_world)),
            w.STAGE.body_height_px,
            feet=pose.feet,
            root_depth=pose.root_world[0],
        )
        elapsed = 1000 * (perf_counter() - started)
        feet = w.kinematics(pose, data)
        assert all(f["yaw"] == f["contactYaw"] for f in feet.values() if f["support"])
        file = f"{i:04}.png"
        Image.fromarray(image).save(out / file)
        rows.append(
            dict(file=file, time=i / 240, yaw=pose.yaw, renderMs=elapsed, feet=feet, **w.measure(image, data))
        )
    w.save_json(out / "frames.json", rows)
    return rows


def export(rig, chart, out):
    r15_witness.export_assets(rig, chart, out)
    doc = load_json(out / "contract.json")
    doc["recipe"] = "r16_surfaces.py"
    doc["partGeometry"]["far-lining"] = dict(
        parent="torso", side="L", source="FAR-SLEEVE-G01", vertices=SLEEVE_TARGET, quarterScaleUV=SLEEVE_UV
    )
    doc["headDomains"] = DOMAINS
    doc["sourceRows"] = dict(face=FACE, coat=COAT, stem=STEM, seats=SEATS.tolist())
    doc["registeredOriginals"] = REFERENCES
    doc["sharedHeadScope"] = "E02 to G01 and crown; independent face strips after G01"
    doc["regionalViews"]["67.5"] = "G02 forelock and G03 face"
    doc["basePatchScope"] = "Attachment meshes. Interior UVs come from sourceRows in the R16 projection."
    for i, tex in enumerate(rig.renderer.tracks["torso"].cloth):
        from .turn_parts import unpremultiply

        Image.fromarray(unpremultiply(tex)).save(out / f"coat-welded-{i}.png")
    w.save_json(out / "contract.json", doc)


def neutral(rig, chart, refs, owners, report, dest, history):
    export(rig, chart, dest / "atlas")
    w.save_json(dest / "registration.json", report)
    baseline = load_json(history / "full-clean/neutral.json")
    angles = {r["yaw"] for r in baseline["frames"]}
    assert len(angles) == 265
    result = w.export_neutral(rig, chart, refs, owners, dest / "neutral", angles)
    assert [r["yaw"] for r in result["frames"]] == sorted(angles)
    for row in result["endpoints"].values():
        assert row["solidRGBAChanged"] == row["solidMaskChanged"] == 0 and row["alphaMax"] <= 2
    w.save_json(dest / "neutral.json", result)
    folder = dest / "tenths"
    folder.mkdir()
    for i in range(550, 591):
        pix, _ = rig.draw(i / 10, np.asarray(w.STAGE.origin_xy_px), 620)
        Image.fromarray(pix).save(folder / f"{i}.png")


def work(args, group, binding, contacts):
    rig, chart, refs, owners, report = binding
    contacts.events.clear()
    out = args.out
    if group == "neutral":
        neutral(rig, chart, refs, owners, report, out, args.history)
        w.save_json(out / "neutral-contact.json", contacts.events)
        return group, len(contacts.events)
    if group.startswith("extra-"):
        direction = group.removeprefix("extra-")
        folder = out / group
        rows = supplement(rig, direction + "-4step-R", folder)
        history = load_json(args.history / "dynamic-dense" / direction / "frames.json")
        assert [(r["time"], r["yaw"]) for r in history] == [(r["time"], r["yaw"]) for r in rows]
    else:
        folder = out / group
        src, dst, steps, lead = group.split("-")
        plan = plan_for(group)
        rows = w.dynamic(rig, plan.profile, folder, int(steps[0]) // 2, lead, (src, dst))
        w.save_json(folder / "frames.json", rows)
    assert len(rows) == len(contacts.events)
    w.save_json(folder / "contact.json", contacts.events)
    return group, len(rows)


def review(args):
    rig, *_ = build(*args.assets, w.SIZE, head_reference=args.g02, art=args.art)
    regions = load_json(args.history / "regions/regions.json")
    profile = TurnProfile.read(load_json(PROFILE))
    result = []
    for r in regions:
        _, data = draw_trace(rig, r, profile, args.out / r["id"])
        result.append(dict(id=r["id"], angle=r["angle"], box=r["box"], r15=r["r15"], r16=data))
    w.save_json(args.out / "regions.json", result)
    draws, _ = rig.pose_parts(67.5, np.asarray(w.STAGE.origin_xy_px), 620)
    tuft = rig.renderer.tracks["forelock"]
    vertices = draws[-1][2]
    key = tuft.patches[2]
    assert (areas(vertices, tuft.triangles) > 0).sum() == 90
    with Image.open(args.history / "full-clean/atlas/G02-forelock-forelock.png") as ref:
        assert np.array_equal(key.pixels, np.asarray(ref))
    for file in ("crop.png", "forelock-draw.png", "forelock-visible-alpha.png"):
        path = Path("R14-forelock/r15") / file
        with (
            Image.open(args.history / "regions" / path) as old,
            Image.open(args.out / path.parent.parent / file) as new,
        ):
            assert np.array_equal(np.asarray(old), np.asarray(new)), file
    w.save_json(
        args.out / "forelock-key.json",
        dict(
            positiveTriangles=90,
            textureAndCropIdentical=True,
            textureRGBA=sha256(key.pixels.tobytes()).hexdigest(),
        ),
    )


def run_batch(args, names):
    # One set of private decoded textures for all groups. Keep the
    # full raster and timestamps independent for each actual sample.
    cv2.setNumThreads(1)
    binding = build(*args.assets, w.SIZE, head_reference=args.g02, art=args.art)
    contacts = Contacts(binding[0])
    counts = {}
    for name in names:
        _, counts[name] = work(args, name, binding, contacts)
        print(name, counts[name], flush=True)
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("full", "review", "controls"))
    parser.add_argument("assets", type=Path, nargs=4)
    for key in ("g02", "art", "history", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--jobs", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--walk", type=Path, nargs=3)
    args = parser.parse_args()
    if args.mode == "controls":
        builder = partial(build, head_reference=args.g02, art=args.art)
        return r14_controls.main(builder, list(map(str, (*args.assets, *args.walk, args.out))))
    args.out.mkdir(mode=0o700)
    if args.mode == "review":
        return review(args)
    groups = [
        f"{a}-{b}-{step}step-{lead}" for step, lead in ((4, "R"), (4, "L"), (6, "R")) for a, b in w.DIRECTIONS
    ]
    extras = ["extra-" + a + "-" + b for a, b in w.DIRECTIONS]
    names = ["neutral", *groups, *extras]
    if args.jobs == 1:
        counts = run_batch(args, names)
    else:
        # A single rig for each batch. Do not rebuild it for every cadence.
        batches = [names[i :: args.jobs] for i in range(args.jobs)]
        counts = {}
        with ProcessPoolExecutor(args.jobs) as pool:
            for result in pool.map(partial(run_batch, args), batches):
                counts.update(result)
    assert sum(counts[k] for k in extras) == 281
    assert sum(counts[k] for k in groups) == 1032
    # Keep supplementary frames separate from the six historical groups.
    dense = args.out / "supplement"
    dense.mkdir()
    for key in extras:
        (args.out / key).rename(dense / key)
    report = compare_dynamic(args.out, args.history / "full-clean")
    for group in report["groups"].values():
        for pair in group["lowerHoles"].values():
            pair["r16"] = pair.pop("r15")
            pair["r15"] = pair.pop("r14")
    report["counts"] = counts
    report["neutralLowerHoles"] = {
        n: observed_lower_holes(load_json(args.out / "neutral.json")["frames"], n) for n in (4, 8)
    }
    w.save_json(args.out / "acceptance.json", report)


if __name__ == "__main__":
    main()
