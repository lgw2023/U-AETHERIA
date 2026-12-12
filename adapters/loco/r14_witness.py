"""Render registered C03 turns and retain unshared art, frame and contact evidence."""

import argparse
from fractions import Fraction as F
from hashlib import sha256
import itertools
import json
from math import dist
from pathlib import Path
import platform
import subprocess
from time import perf_counter
from zoneinfo import ZoneInfo
from datetime import datetime

import cv2
import numpy as np
from PIL import Image, ImageDraw
from loco2.plan import Stage

from .r14_assets import ART_IDS, OWN_ORDER, build, load_json
from .turn import TurnPlan, TurnProfile
from .turn_witness import PROFILE, ticks

SIZE = (564, 728)
STAGE = Stage((282, 680), 620)
DIRECTIONS = (("front", "right"), ("right", "front"))
MATTES = ("#eef0f5", "#222733")


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def topology(alpha, adjacency):
    solid = (alpha >= 128).astype(np.uint8)
    _, _, components, _ = cv2.connectedComponentsWithStats(
        solid, connectivity=adjacency
    )
    _, labels, holes, _ = cv2.connectedComponentsWithStats(
        1 - solid, connectivity=adjacency
    )
    outer = labels[0, 0]
    interiors = sorted(
        (tuple(map(int, row)) for i, row in enumerate(holes) if i not in (0, outer)),
        key=lambda row: -row[-1],
    )
    return dict(
        islands=sorted((int(row[-1]) for row in components[1:]), reverse=True),
        holes=interiors,
    )


def compare(pixels, source):
    a, b = pixels[..., 3], source[..., 3]
    signal = (a > 0) | (b > 0)
    visual = (a >= 128) | (b >= 128)
    changes = np.any(pixels != source, axis=-1)
    return dict(
        alphaChanged=int(np.count_nonzero(a != b)),
        alphaMax=int(np.abs(a.astype(int) - b).max()),
        visibleRGBAChanged=int(np.count_nonzero(changes & signal)),
        solidRGBAChanged=int(np.count_nonzero(changes & visual)),
        solidMaskChanged=int(np.count_nonzero((a >= 128) != (b >= 128))),
    )


def two_mattes(pixels, label):
    frame = Image.fromarray(pixels)
    width, height = frame.size
    result = Image.new("RGB", (2 * width, height))
    for i, (paper, ink) in enumerate(zip(MATTES, ("#282d38", "#e4e8ee"), strict=True)):
        board = Image.new("RGBA", (width, height), paper)
        board.alpha_composite(frame)
        ImageDraw.Draw(board).text((10, 10), label, fill=ink)
        result.paste(board.convert("RGB"), (i * width, 0))
    return result


def measure(pixels, measures):
    topology4 = topology(pixels[..., 3], 4)
    topology8 = topology(pixels[..., 3], 8)
    return dict(
        minimumAreaRatio=min(x["minimumAreaRatio"] for x in measures.values()),
        fourNeighbors=topology4,
        eightNeighbors=topology8,
        largestHole4=max((row[-1] for row in topology4["holes"]), default=0),
        largestHole8=max((row[-1] for row in topology8["holes"]), default=0),
        areasByPart={p: v["minimumAreaRatio"] for p, v in measures.items()},
    )


def kinematics(pose, data):
    feet = {}
    for foot in pose.feet:
        boot = data["boot." + foot.side]
        observed = boot["solidBottom"]
        # Bottom row is at raster pixel centers, not at an ideal continuous edge.
        feet[foot.side] = dict(
            world=foot.world,
            anchor=foot.anchor_world,
            support=foot.contact == "support",
            contactYaw=foot.contact_yaw,
            yaw=foot.yaw,
            drawnYaw=boot["materialYaw"],
            stageXY=foot.stage_xy,
            bottom=observed,
            error=None if observed is None else observed - foot.stage_xy[1],
            lock=dist(foot.world, foot.anchor_world)
            if foot.contact == "support"
            else None,
            knee=data["leg." + foot.side],
        )
    assert all(x["lock"] in (0, None) for x in feet.values())
    assert all(x["drawnYaw"] == x["yaw"] for x in feet.values())
    return feet


def export_contract(turn, data, out):
    """Persist the private UV/ownership textures used to make the actual frames."""
    out.mkdir()
    compiled = {}
    for part, track in turn.renderer.tracks.items():
        per_view = {}
        art_names = {view["yaw"]: name for name, view in data["views"].items()}
        art_names.update({float(yaw): name for yaw, name in data.get("regionalViews", {}).items()})
        for patch, uv in zip(track.patches, track.uv, strict=True):
            name = art_names[patch.view.yaw]
            texture = f"{name}-{part}.png"
            Image.fromarray(patch.pixels).save(out / texture)
            backing = None
            if patch.backing is not None:
                backing = f"{name}-{part}-backing.png"
                Image.fromarray(patch.backing).save(out / backing)
            per_view[name] = dict(
                texture=texture,
                backing=backing,
                registeredOrigin=patch.view.anchor,
                originalCropOrigin=list(map(int, patch.crop_origin)),
                uvPixelCenters=uv.tolist(),
                keyOpacity=patch.opacity,
                signedSilhouette=patch.contour,
            )
        part_contract = dict(data["parts"][part])
        part_contract.pop("meshes", None)
        compiled[part] = dict(
            **part_contract, triangles=track.triangles.tolist(), views=per_view
        )
    save_json(
        out / "contract.json",
        dict(
            version=data["version"],
            drawOrder=turn.order,
            sourceOwnership=OWN_ORDER,
            sources=data["views"],
            landmarks=data["landmarks"],
            partGeometry=compiled,
            semanticMasks=data["semanticMasks"],
            legExtensionToleranceBodyUnits=turn.slack,
            vertexCoordinates="source pixel centers",
            signedAreaRequiredPositive=True,
        ),
    )


def export_neutral(turn, data, reference, owners, out, extra_angles=()):
    out.mkdir()
    turn.renderer.size = tuple(data["canvas"])
    summary = {}
    original_holes = {}
    for name in ART_IDS:
        view = data["views"][name]
        pixels, measures = turn.draw(
            view["yaw"], np.asarray(view["anchor"]), view["height"]
        )
        result = compare(pixels, reference[name])
        result["report"] = measure(pixels, measures)
        original_holes[name] = {
            str(c): topology(reference[name][..., 3], c) for c in (4, 8)
        }
        summary[name] = result
        Image.fromarray(pixels).save(out / f"{name}-reconstructed.png")
        colors = np.array(
            [
                [27, 32, 40],
                [113, 142, 218],
                [158, 206, 135],
                [183, 134, 181],
                [221, 149, 92],
                [188, 208, 102],
                [143, 177, 211],
                [236, 201, 143],
                [225, 123, 146],
                [220, 230, 239],
            ],
            np.uint8,
        )
        Image.fromarray(colors[owners[name]]).save(out / f"{name}-owners.png")
    turn.renderer.size = SIZE
    frames = []
    for yaw in sorted({i * 1.25 for i in range(73)} | {44.99, 45.01, 0.01, 89.99} | set(extra_angles)):
        pixels, measures = turn.draw(
            yaw, np.array(STAGE.origin_xy_px), STAGE.body_height_px
        )
        filename = f"neutral-{yaw:05.2f}.png"
        Image.fromarray(pixels).save(out / filename)
        if yaw in (0, 22.5, 45, 67.5, 90):
            two_mattes(pixels, f"{yaw:g}°").save(out / f"matte-{yaw:g}.png")
        frames.append(dict(yaw=yaw, file=filename, **measure(pixels, measures)))
    return dict(
        endpoints=summary,
        originalTopology=original_holes,
        frames=frames,
        owners=list(OWN_ORDER),
    )


def movie(out, frames_path, fps):
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-framerate",
            str(fps),
            "-pattern_type",
            "glob",
            "-i",
            str(frames_path / "*.png"),
            "-vf",
            "tpad=start_duration=0.24:stop_duration=0.24:start_mode=clone:stop_mode=clone,format=yuv420p",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-crf",
            "17",
            "-movflags",
            "+faststart",
            str(out),
        ],
        check=True,
    )


def dynamic(turn, profile, out, pairs, lead, direction, movie_fps=60):
    source, target = direction
    plan = TurnPlan(profile, source, target, (0, 0, 0), STAGE, pairs=pairs, lead=lead)
    out.mkdir()
    frames = out / "rgba"
    frames.mkdir()
    matte = out / "light-dark"
    matte.mkdir()
    cadence = ticks(plan.duration, movie_fps)
    cuts = {
        F(j) * profile.step + delta
        for j, delta in itertools.product(
            range(2 * pairs), (F(0), profile.transfer, profile.step)
        )
    }
    dense = cadence | cuts | ticks(plan.duration, None)
    rows = []
    for number, at in enumerate(sorted(dense)):
        pose = plan.sample(at)
        t0 = perf_counter()
        pixels, data = turn.draw(
            pose.yaw,
            np.asarray(STAGE.project(pose.root_world)),
            STAGE.body_height_px,
            feet=pose.feet,
            root_depth=pose.root_world[0],
        )
        render_ms = 1000 * (perf_counter() - t0)
        filename = f"{number:04}.png"
        Image.fromarray(pixels).save(frames / filename)
        if at in cadence:
            two_mattes(
                pixels, f"{source} → {target}   {float(at):.3f}s   {pose.yaw:.1f}°"
            ).save(matte / filename)
        feet = kinematics(pose, data)
        rows.append(
            dict(
                time=float(at),
                yaw=pose.yaw,
                phase=pose.phase,
                support=pose.support,
                renderMs=render_ms,
                root=pose.root_world,
                file=filename,
                feet=feet,
                **measure(pixels, data),
            )
        )
    if pairs == 2 and lead == "R":
        movie(out / "turn-60fps.mp4", matte, movie_fps)
    return rows


def summarize(rows):
    feet = [foot for row in rows for foot in row["feet"].values()]
    return dict(
        frames=len(rows),
        minAreaRatio=min(row["minimumAreaRatio"] for row in rows),
        peakHole4=max(row["largestHole4"] for row in rows),
        peakHole8=max(row["largestHole8"] for row in rows),
        unobservedSoles=sum(f["bottom"] is None for f in feet),
        maxSupportRowError=max(
            abs(f["error"]) for f in feet if f["support"] and f["error"] is not None
        ),
        maxWorldLock=max(f["lock"] for f in feet if f["support"]),
        maxAnkleCorrectionPx=max(f["knee"]["cuffJoinShiftPx"] for f in feet),
        maxExtensionPx=max(f["knee"]["extensionPx"] for f in feet),
        reachExceeded=sum(f["knee"]["reachExceeded"] for f in feet),
        doubleSupportFrames=sum(r["support"] == "double" for r in rows),
        maxRenderMs=max(row["renderMs"] for row in rows),
    )


def main(asset_builder=build, export_assets=export_contract, extra_angles=(), argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("front", "side", "middle", "side_package", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--comparison",
        action="store_true",
        help="also render both six-step and alternate-lead paths",
    )
    args = parser.parse_args(argv)
    args.output.mkdir(mode=0o700)
    started = datetime.now(ZoneInfo("Asia/Shanghai"))
    turn, data, ref, owners, registration = asset_builder(
        args.front, args.side, args.middle, args.side_package, SIZE
    )
    evidence = dict(
        platform=platform.platform(),
        started=started.isoformat(),
        views=registration,
        assets={
            name: sha256(path.read_bytes()).hexdigest()
            for name, path in {
                "G01": args.middle,
                "E02": args.front / "reference.png",
                "S05": args.side / "S05.png",
            }.items()
        },
        registration=data["views"],
        uvCorrections={
            name: [
                None
                if r is None
                else dict(shift=r.max_shift, gradientBound=r.max_gradient)
                for r in track.residuals
            ]
            for name, track in turn.renderer.tracks.items()
        },
    )
    save_json(args.output / "registration.json", evidence)
    export_assets(turn, data, args.output / "atlas")
    dump = export_neutral(turn, data, ref, owners, args.output / "neutral", extra_angles)
    save_json(args.output / "neutral.json", dump)
    print(
        {
            key: {k: v for k, v in val.items() if k != "report"}
            for key, val in dump["endpoints"].items()
        },
        flush=True,
    )
    profile = TurnProfile.read(load_json(PROFILE))
    groups = {}
    for pairs, lead in (
        ((2, "R"), (2, "L"), (3, "R")) if args.comparison else ((2, "R"),)
    ):
        for source, target in DIRECTIONS:
            label = f"{source}-{target}-{2 * pairs}step-{lead}"
            try:
                rows = dynamic(
                    turn, profile, args.output / label, pairs, lead, (source, target)
                )
                save_json(args.output / label / "frames.json", rows)
                groups[label] = summarize(rows)
            except ValueError as exc:
                groups[label] = dict(error=str(exc))
            print(label, groups[label], flush=True)
            save_json(args.output / "dynamic.json", groups)


if __name__ == "__main__":
    main()
