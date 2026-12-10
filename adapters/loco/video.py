"""Render a private S04 candidate comparison from native RGBA frames."""
import argparse
from fractions import Fraction as F
from pathlib import Path
import subprocess

from PIL import Image

from loco2.plan import Stage
from tools.certify_b import problems

import scan
from s04_walk import Candidate, StaggeredPlan


def video(candidate, destination, tier, strict):
    rig, evaluator = scan.rig, scan.evaluator
    plan = StaggeredPlan(rig.spec, candidate, Stage((0, 0), 1241))
    plan.speed(tier, F(0))
    plan.play(F(0))
    steady = candidate.steady_periods[tier]
    stop_at = steady * 2
    duration = steady * 3 + F(3, 4)
    frame_rate = 48
    count = int(duration * frame_rate) + 1
    destination.mkdir(parents=True, exist_ok=False, mode=0o700)
    width, height = 372, 496
    neutral = Image.fromarray(evaluator.neutral_rgba).resize((width, height), Image.Resampling.LANCZOS)
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{width*2}x{height*2}", "-r", str(frame_rate), "-i", "-", "-c:v", "libx264",
               "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(destination / "s04.mp4")]
    sent_stop = False
    bad = []
    with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
        for index in range(count):
            t = F(index, frame_rate)
            if not sent_stop and t >= stop_at:
                plan.stop(stop_at)
                sent_stop = True
            plan.advance(t)
            pose = plan.snapshot()
            frame = evaluator.evaluate(pose)
            issues = problems(pose, frame, rig)
            if issues:
                bad.append((index, str(pose.phase), issues))
            movement = round(pose.root_world[2] * plan.scale * width / frame.size[0])
            art = Image.frombytes("RGBA", frame.size, frame.rgba8).resize((width, height), Image.Resampling.LANCZOS)
            top = Image.new("RGBA", (width*2, height), (245,245,245,255))
            bottom = Image.new("RGBA", (width*2, height), (34,34,34,255))
            for board in (top, bottom):
                board.alpha_composite(neutral, (0,0))
                board.alpha_composite(art, (width + movement,0))
            combined = Image.new("RGB", (width*2,height*2))
            combined.paste(top.convert("RGB"))
            combined.paste(bottom.convert("RGB"), (0,height))
            encoder.stdin.write(combined.tobytes())
        encoder.stdin.close()
        assert encoder.wait() == 0
    print(f"{count} native poses at {frame_rate} output fps, {len(bad)} failures", flush=True)
    for row in bad:
        print(row, flush=True)
    if strict and bad:
        raise ValueError("the candidate video sampled a failed native pose")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--lead", choices=["L", "R"], default="R")
    parser.add_argument("--lifts", type=float, nargs=3, default=(6, 7, 9))
    parser.add_argument("--near-swing-bias", type=float, default=0)
    parser.add_argument("--steady-window", type=float, nargs=2, default=(70/145, 74/145))
    parser.add_argument("--tier", choices=["low", "high"], default="high")
    parser.add_argument("--allow-diagnostic-failures", action="store_true")
    parser.add_argument("--near-clearance", type=float, default=0)
    parser.add_argument("--backing", action="store_true")
    args = parser.parse_args()
    scan.init(args.backing)
    profile = Candidate(scan.base, lead=args.lead, lifts=tuple(args.lifts),
                        near_swing_bias=args.near_swing_bias, near_clearance=args.near_clearance, steady_window=tuple(args.steady_window))
    video(profile, args.destination, args.tier, not args.allow_diagnostic_failures)


if __name__ == "__main__":
    main()
