"""Trace R14 defects to projected parts and measure the R15 candidate on the same pixels."""

import argparse
from fractions import Fraction
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import r14_assets, r15_assets
from .r14_witness import SIZE, STAGE, save_json, topology
from .turn import TurnPlan, TurnProfile
from .turn_parts import unpremultiply
from .turn_witness import PROFILE

KEY_EDGES = ((0, .01), (44.99, 45), (45, 45.01), (89.99, 90))


def pixel_diff(source, rendered):
    alpha = (source[..., 3] >= 128) | (rendered[..., 3] >= 128)
    delta = np.abs(source.astype(np.int16) - rendered.astype(np.int16))
    on_subject = delta[alpha]
    peak = on_subject.max(axis=-1)
    return dict(
        subjectA128=int(alpha.sum()),
        maskXor=int(np.count_nonzero((source[..., 3] >= 128) != (rendered[..., 3] >= 128))),
        maxRGBA=on_subject.max(axis=0).tolist(),
        meanAbsoluteRGBA=on_subject.mean(axis=0).tolist(),
        countsAbove={v: int(np.count_nonzero(peak > v)) for v in (0, 1, 2, 4, 8, 16, 32)},
    )


def pose_for(region, profile):
    path = region["sourceFrame"]
    if path.startswith("neutral/"):
        return region["angle"], np.array(STAGE.origin_xy_px), {}
    # Historical frame 0131 is sampled at 73/60, as recorded by the R14 cadence.
    plan = TurnPlan(profile, "front", "right", (0, 0, 0), STAGE, pairs=2, lead="R")
    pose = plan.sample(Fraction(region["time"]).limit_denominator(100000))
    assert abs(pose.yaw - region["angle"]) < 1e-6
    return (pose.yaw, np.asarray(STAGE.project(pose.root_world)),
            dict(feet=pose.feet, root_depth=pose.root_world[0]))


def png(path, pixels):
    Image.fromarray(pixels).save(path)


def draw_trace(turn, region, profile, out):
    out.mkdir()
    yaw, origin, params = pose_for(region, profile)
    draws, _ = turn.pose_parts(yaw, origin, STAGE.body_height_px, **params)
    if not params:
        neutral_draws = draws
    else:
        neutral_draws, _ = turn.pose_parts(yaw, origin, STAGE.body_height_px)
    assembled, _ = turn.renderer.draw(draws)
    x, y, right, bottom = region["box"]
    crop = np.s_[y:bottom, x:right]
    png(out / "composite.png", assembled)
    png(out / "crop.png", assembled[crop])
    transmittance = np.ones((bottom - y, right - x), np.float32)
    geometry = {}
    for name, material_yaw, vertices, backing in reversed(draws):
        track = turn.renderer.tracks[name]
        layer = np.zeros((SIZE[1], SIZE[0], 4), dtype=np.float32)
        track.sample_into(layer, material_yaw, vertices, backing)
        tile = layer[crop]
        if not np.any(tile[..., 3]):
            continue
        under = np.zeros_like(layer)
        if backing:
            track.sample_into(under, material_yaw, vertices, 0)
        contribution = tile[..., 3] * transmittance
        transmittance *= 1 - tile[..., 3] / 255
        sample = unpremultiply(tile)
        png(out / f"{name}-draw.png", sample)
        png(out / f"{name}-visible-alpha.png", np.rint(contribution).astype(np.uint8))
        if backing:
            delta = np.abs(tile - under[crop]).max(axis=2)
            png(out / f"{name}-donor-delta.png", np.clip(np.rint(delta), 0, 255).astype(np.uint8))
        interval, _ = track.locate(material_yaw)
        for patch in track.patches[interval:interval + 2]:
            png(out / f"{name}-texture-{patch.view.yaw:g}.png", patch.pixels)
            if patch.backing is not None:
                png(out / f"{name}-donor-{patch.view.yaw:g}.png", patch.backing)
        neutral = next(points for part, _, points, _ in neutral_draws if part == name)
        geometry[name] = dict(
            materialYaw=material_yaw, backing=backing,
            neutralVertices=neutral.tolist(), deformedVertices=vertices.tolist(),
            sourceVertices=[p.vertices.tolist() for p in track.patches[interval:interval + 2]],
            triangles=track.triangles.tolist(),
            independentA128=int(np.count_nonzero(tile[..., 3] >= 128)),
            visibleA128Equivalent=float(contribution.sum() / 255),
        )
    png(out / "uncovered.png", np.rint(transmittance * 255).astype(np.uint8))
    holes = [row for row in topology(assembled[..., 3], 8)["holes"]
             if row[0] < right and row[1] < bottom and row[0] + row[2] > x and row[1] + row[3] > y]
    save_json(out / "geometry.json", geometry)
    return assembled, dict(holes8=holes, parts=list(geometry),
                           unfilledA128=int(np.count_nonzero(assembled[crop][..., 3] < 128)))


def boundary(turn, old_frames, out):
    keys = sorted({v for interval in KEY_EDGES for v in interval})
    origin = np.array(STAGE.origin_xy_px)
    frames, previous, points = {}, {}, {}
    for key in keys:
        frames[key], _ = turn.draw(key, origin, STAGE.body_height_px)
        points[key], _ = turn.pose_parts(key, origin, STAGE.body_height_px)
        with Image.open(old_frames / f"neutral-{key:05.2f}.png") as image:
            previous[key] = np.asarray(image)
    result = {}
    for a, b in KEY_EDGES:
        distance = {part: float(np.linalg.norm(p - q, axis=1).max())
                    for (part, _, p, _), (_, _, q, _) in zip(points[a], points[b], strict=True)}
        delta = np.abs(frames[a].astype(np.int16) - frames[b].astype(np.int16)).max(axis=-1)
        # Contrast proportional to difference, with an explicit scale factor.
        png(out / f"boundary-{a:g}-{b:g}-delta-x16.png", np.clip(16 * delta, 0, 255).astype(np.uint8))
        result[f"{a:g}–{b:g}"] = dict(r14=pixel_diff(previous[a], previous[b]),
                                       r15=pixel_diff(frames[a], frames[b]),
                                       maxLandmarkDeltaPx=distance)
    return result


def board(regions, out):
    columns = 284
    sheet = Image.new("RGB", (columns * len(regions), 475), "#222733")
    draw = ImageDraw.Draw(sheet)
    for i, r in enumerate(regions):
        dx = columns * i
        draw.text((dx + 12, 10), r["id"], fill="#eef0f5")
        draw.text((dx + 12, 28), f'{r["angle"]:.2f} degrees', fill="#eef0f5")
        for j, version in enumerate(("r14", "r15")):
            with Image.open(out / r["id"] / version / "crop.png") as crop:
                draw.text((dx + 12, 48 + 214 * j), version.upper(), fill="#eef0f5")
                sheet.paste(crop, (dx + 12, 66 + 214 * j), crop)
    sheet.save(out / "comparison.png")


def trace_all(r14, r15, history, out):
    out.mkdir(mode=0o700)
    review = r14_assets.load_json(history / "visual-review/review.json")
    profile = TurnProfile.read(r14_assets.load_json(PROFILE))
    rows = []
    for region in review["observedRegions"]:
        path = out / region["id"]
        path.mkdir()
        before, old = draw_trace(r14, region, profile, path / "r14")
        after, new = draw_trace(r15, region, profile, path / "r15")
        with Image.open(history / "full" / region["sourceFrame"]) as image:
            original = np.asarray(image)
        png(path / "historical-composite.png", original)
        rows.append(dict(**region, reproduced=pixel_diff(original, before),
                         r14=old, r15=new, changed=pixel_diff(before, after)))
    board(review["observedRegions"], out)
    save_json(out / "regions.json", rows)
    save_json(out / "boundary.json", boundary(r15, history / "full/neutral", out))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("front", "side", "middle", "side_package", "history", "output", "head_reference"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    sources = args.front, args.side, args.middle, args.side_package, SIZE
    r14, *_ = r14_assets.build(*sources)
    r15, *_ = r15_assets.build(*sources, head_reference=args.head_reference)
    trace_all(r14, r15, args.history, args.output)


if __name__ == "__main__":
    main()
