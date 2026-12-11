"""Produce private native walk samples and compare the S05 donor's visible influence."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack
from fractions import Fraction as F
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw

from loco2.plan import Cycle, Stage
from tools.certify_b import problems, save

from r04_dense import MODES
from r04_profiles import load_profile
from s04_walk import StaggeredPlan

SIZES = ((186, 248), (372, 496))
BACKGROUNDS = ((245, 245, 245, 255), (34, 34, 34, 255))
FPS = 60


def encoder(stack, filename, width, height):
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo",
               "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS), "-i", "-",
               "-an", "-c:v", "libx264", "-threads", "2", "-crf", "16", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(filename)]
    return stack.enter_context(subprocess.Popen(command, stdin=subprocess.PIPE))


def display(image, reference, displacement, size):
    width, height = size
    neutral, current = (im.resize(size, Image.Resampling.LANCZOS) for im in (reference, image))
    shift = round(displacement*width/image.width)
    result = Image.new("RGB", (width*2, height*2))
    for index, color in enumerate(BACKGROUNDS):
        board = Image.new("RGBA", (width*2, height), color)
        board.alpha_composite(neutral)
        board.alpha_composite(current, (width + shift, 0))
        result.paste(board.convert("RGB"), (0, index*height))
    return result


def video(job):
    direction, tier, materials, out, gait = job
    candidate, rig, evaluator, _ = load_profile(direction, materials, gait, allow_candidate=True)
    plan = StaggeredPlan(rig.spec, candidate, Stage((0, 0), 1241))
    plan.speed(tier, 0)
    plan.play(0)
    period = candidate.steady_periods[tier]
    stop, end = period*F(11, 4), period*4 + F(1, 2)
    count = int(end*FPS) + 1
    reference = Image.fromarray(evaluator.neutral_rgba)
    sent_stop = False
    gallery = {}
    with ExitStack() as stack:
        encoders = [encoder(stack, out/f"{direction}-{tier}-{w}.mp4", w*2, h*2) for w,h in SIZES]
        for index in range(count):
            t = F(index, FPS)
            if not sent_stop and t >= stop:
                plan.stop(stop)
                sent_stop = True
            plan.advance(t)
            pose = plan.snapshot()
            result = evaluator.evaluate(pose)
            assert not problems(pose, result, rig)
            art = Image.frombytes("RGBA", result.size, result.rgba8)
            pixels = pose.root_world[2]*plan.scale
            for stream, size in zip(encoders, SIZES, strict=True):
                board = display(art, reference, pixels, size)
                stream.stdin.write(board.tobytes())
                if size == SIZES[-1] and pose.cycle_mode not in gallery and (pose.phase > F(1, 4) or pose.status == "Idle"):
                    gallery[pose.cycle_mode] = board
        for stream in encoders:
            stream.stdin.close()
            assert stream.wait() == 0
    for mode, board in gallery.items():
        board.save(out/f"{direction}-{tier}-{mode}.png")
    return dict(direction=direction, tier=tier, fps=FPS, frames=count, sizes=SIZES)


def opaque_parts(rig, parts):
    lx, ly, rx, by = rig.verify.LOWER
    opaque = np.zeros((by - ly, rx - lx), dtype=bool)
    for part in parts:
        x, y = part.xy
        w, h = part.image.size
        left, top, right, bottom = max(x, lx), max(y, ly), min(x + w, rx), min(y + h, by)
        if part.visible and left < right and top < bottom:
            alpha = np.asarray(part.compositing_pixels().getchannel("A"))
            opaque[top-ly:bottom-ly, left-lx:right-lx] |= alpha[top-y:bottom-y, left-x:right-x] == 255
    return opaque


def material_review(materials, out):
    candidate, rig, _, original_stack = load_profile("s05", materials)
    plan = StaggeredPlan(rig.spec, candidate, Stage((0, 0), 1241))
    lx, ly, *_ = rig.verify.LOWER
    rect = (516-lx, 1114-ly, 634-lx, 1224-ly)
    rows, panels = [], []
    for mode in MODES:
        rate = candidate.speed("low")
        plan.cycle = Cycle(1, mode, F(0), F(13), 16 if mode == "steady" else 8, rate, rate)
        worst = (0, None)
        for step in range(146):
            phase = F(step, 145)
            plan.active_s = plan.cycle.time_at_phase(phase)
            walk = plan.snapshot()
            pose = rig.pose({foot.side: foot.chain_px for foot in walk.feet})
            old, new = original_stack(pose), rig.scene.stack(pose)
            a, b = rig.lower(old), rig.lower(new)
            before, gap = rig.topology.audit(old, a, pose)
            after, _ = rig.topology.audit(new, b, pose)
            mask = np.any(a != b, axis=2)
            support = rig.neutral_lower[..., 3] >= 128
            assert not (mask & ~support).any()
            opaque = int((mask & opaque_parts(rig, old)).sum())
            assert opaque == 0
            excess = int((mask & ~gap).sum())
            rows.append(dict(mode=mode, phase=phase, before=before, after=after,
                             changed=int(mask.sum()), outside_structural_gap=excess,
                             outside_neutral=0, overwritten_opaque_foreground=opaque,
                             changed_with_composite_alpha255=int((mask & (a[..., 3] == 255)).sum())))
            if excess > worst[0]:
                heat = np.zeros_like(a)
                heat[mask] = (241, 83, 98, 255)
                worst = excess, (step, [a, b, heat])
        if worst[1]:
            step, art = worst[1]
            panels.append((mode, step, worst[0], art))
    tile = ((rect[2]-rect[0])*3, (rect[3]-rect[1])*3)
    board = Image.new("RGB", (3*tile[0], len(panels)*(tile[1]+28)), (235, 229, 219))
    draw = ImageDraw.Draw(board)
    for i, (mode, step, count, views) in enumerate(panels):
        y = i*(tile[1]+28)
        draw.text((8, y+7), f"{mode} {step}/145    changed outside gap: {count}    |    original / overlap / difference", fill=(37, 33, 32))
        for col, image in enumerate(views):
            patch = Image.fromarray(image).crop(rect).resize(tile, Image.Resampling.NEAREST)
            board.paste(patch, (col*tile[0], y+28), patch)
    board.save(out/"s05-g03-material-review.png")
    return dict(samples=len(rows), rows=rows,
                peak_outside_gap=max(row["outside_structural_gap"] for row in rows),
                peak_total=max(row["changed"] for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--gait", choices=("d16", "d36"), default="d16")
    parser.add_argument("--material-only", action="store_true")
    args = parser.parse_args()
    if args.material_only:
        save(args.output / "material-summary.json", material_review(args.materials, args.output))
        return
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    tiers = ("low", "high") if args.gait == "d16" else ("low",)
    jobs = [(d, tier, args.materials, args.output, args.gait) for d in ("s04", "s05") for tier in tiers]
    with ProcessPoolExecutor(max_workers=2) as pool:
        videos = list(pool.map(video, jobs))
    save(args.output / "visual-summary.json", videos)
    if args.gait == "d16":
        save(args.output / "material-summary.json", material_review(args.materials, args.output))


if __name__ == "__main__":
    main()
