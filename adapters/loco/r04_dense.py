"""Audit R04 walking profiles on the unmodified LOCO-R02-B raster gates."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from fractions import Fraction as F
from pathlib import Path

from PIL import Image
from time import perf_counter

from loco2.plan import Cycle, Stage
from tools.certify_b import max_residual, problems, save

from r04_profiles import load_profile
from s04_walk import StaggeredPlan

MODES = ("start", "steady", "brake")
PHASES = sorted({F(i, 145) for i in range(146)} | {F(i, 1103) for i in range(1104)} |
                {F(k, 145) + d for k in (0, 70, 74, 145) for e in (2, 4, 6, 8)
                 for d in (F(1, 10**e), -F(1, 10**e)) if 0 <= F(k, 145) + d <= 1})


def audit(job):
    direction, mode, materials, output, gait, phases = job
    candidate, rig, evaluator, _ = load_profile(direction, materials, gait, allow_candidate=True)
    plan = StaggeredPlan(rig.spec, candidate, Stage((300, 420), 300))
    rate = candidate.speed("low")
    plan.cycle = Cycle(1, mode, F(0), F(13), candidate.stride_px if mode == "steady" else candidate.transition_stride_px, rate, rate)
    rows, failures, feet = [], [], []
    started = perf_counter()
    for phase in phases:
        plan.active_s = plan.cycle.time_at_phase(phase)
        pose = plan.snapshot()
        result = evaluator.evaluate(pose, deep_ghost=True)
        issues = problems(pose, result, rig)
        for key in ("raw_closed4", "raw_closed8"):
            if result.topology[key]["pixels"]:
                issues[key] = result.topology[key]
        if (mode, phase) in (("start", F(0)), ("brake", F(1))):
            if result.rgba_sha256 != rig.spec["frozen_neutral_rgba8_sha256"]:
                issues["neutral"] = result.rgba_sha256
        elif abs(float(pose.root_world[2]) * plan.scale * plan.sign - 13) > candidate.stride_px + 1e-9:
            issues["root"] = pose.root_world
        if issues:
            if not failures and any(result.topology[key]["pixels"] for key in ("raw_closed4", "raw_closed8")):
                bounds = result.topology["raw_closed4"]["bbox_xyxy"] or result.topology["raw_closed8"]["bbox_xyxy"]
                x, y, r, b = bounds
                Image.frombytes("RGBA", result.size, result.rgba8).crop(
                    (max(0, x-24), max(0, y-24), min(result.size[0], r+24), min(result.size[1], b+24))
                ).save(output / f"{direction}-{mode}-first-closure.png")
            failures.append(dict(phase=phase, issues=issues))
        feet.extend(result.feet)
        rows.append(dict(phase=phase, topology=result.topology, rgba_sha256=result.rgba_sha256,
                         root=pose.root_world, velocity=pose.measured_plan_velocity_px_s,
                         targets=[asdict(foot) for foot in pose.feet],
                         raster=[asdict(foot) for foot in result.feet]))
    summary = dict(direction=direction, mode=mode, samples=len(rows), failures=len(failures),
                   topology_max={key: max(row["topology"][key]["pixels"] for row in rows)
                                 for key in ("structural", "raw_closed4", "raw_closed8")},
                   max_world_lock_px=max_residual(feet, "world_lock_error_native_px"),
                   max_raster_midpoint_px=max_residual(feet, "material_midpoint_error_native_px"),
                   max_sole_target_px=max_residual(feet, "target_to_actual_native_px"),
                   start_rgba=rows[0]["rgba_sha256"], end_rgba=rows[-1]["rgba_sha256"],
                   seconds=perf_counter()-started)
    save(output / f"{direction}-{mode}-dense.json", dict(summary=summary, failures=failures, rows=rows))
    print(summary, flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--gait", choices=("d16", "d36", "d48"), default="d16")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--samples", type=int, help="use this many evenly spaced phases per stage")
    args = parser.parse_args()
    if args.samples is not None and args.samples < 2:
        parser.error("--samples must include both endpoints")
    phases = PHASES if args.samples is None else [F(i, args.samples-1) for i in range(args.samples)]
    views = ("s05",) if args.gait == "d48" else ("s04", "s05")
    jobs = [(d, mode, args.materials, args.output, args.gait, phases) for d in views for mode in MODES]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(audit, jobs))
    save(args.output / "dense-summary.json", results)
    return int(any(row["failures"] for row in results))


if __name__ == "__main__":
    raise SystemExit(main())
