"""Audit S04 R03-A candidates with the actual frozen native compositor."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from fractions import Fraction as F
import json
from pathlib import Path
from time import perf_counter

from loco2.assets import ROOT, read
from loco2.evaluate import Evaluator
from loco2.plan import Cycle, Reach, Stage
from loco2.s04 import FrozenS04
from tools.certify_b import problems

from s04_backing import attach_backing
from s04_walk import Candidate, StaggeredPlan, movement_states


def init(backing=False):
    global rig, evaluator, base
    rig = FrozenS04()
    if backing:
        attach_backing(rig)
    evaluator = Evaluator(rig)
    base = Reach.read(read(ROOT / "data/candidates/S04-R02-B-D16-L35.json"))


def run(job):
    mode, lead, lift, window, steady_window, bias, clearance, count, dense = job
    candidate = Candidate(base, lead, lifts=(lift, lift, lift), transition_window=window,
                          steady_window=steady_window, near_swing_bias=bias, near_clearance=clearance)
    plan = StaggeredPlan(rig.spec, candidate, Stage((300, 420), 300))
    rate = candidate.speed("low")
    plan.cycle = Cycle(1, mode, F(0), F(13), 16 if mode == "steady" else 8, rate, rate)
    phases = {F(k, count - 1) for k in range(count)} | {F(k, 145) for k in (0, 70, 74, 145)}
    if dense:
        phases |= {F(k, 145) for k in range(146)}
        phases |= {F(k,145)+d for k in (0,70,74,145) for e in (2,4,6,8)
                   for d in (F(1,10**e),-F(1,10**e)) if 0<=F(k,145)+d<=1}
    rows, failures = [], []
    started = perf_counter()
    for phase in sorted(phases):
        plan.active_s = plan.cycle.time_at_phase(phase)
        pose = plan.snapshot()
        if dense:
            result = evaluator.evaluate(pose, full=phase in (0, 1), deep_ghost=True)
            issues = problems(pose, result, rig)
            topology = result.topology
        else:
            native = rig.pose({foot.side: foot.chain_px for foot in pose.feet})
            parts = rig.scene.stack(native)
            topology, _ = rig.audit(parts, rig.lower(parts), native)
            issues = {key: value for key, value in topology.items() if key in
                      ("structural", "raw_closed8") and value["pixels"]}
        row = dict(phase=str(phase), states=movement_states(pose), root=pose.root_world,
                   velocity=pose.measured_plan_velocity_px_s, feet=[asdict(foot) for foot in pose.feet],
                   topology=topology)
        if dense:
            row.update(raster_feet=[asdict(foot) for foot in result.feet], rgba_sha256=result.rgba_sha256)
        rows.append(row)
        if issues:
            failures.append(dict(phase=str(phase), issues=issues, feet=row["feet"]))
    return dict(mode=mode, lead=lead, lift=lift, window=window, steady_window=steady_window, near_swing_bias=bias, near_clearance=clearance, samples=len(rows),
                topology_failures=len(failures), failures=failures, wall_s=perf_counter()-started,
                rows=rows if dense else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dense", action="store_true")
    parser.add_argument("--lead", choices=["L", "R"])
    parser.add_argument("--lifts", type=float, nargs=3, default=(6, 7, 9))
    parser.add_argument("--window", type=float, nargs=2, default=(0, 1))
    parser.add_argument("--steady-window", type=float, nargs=2, default=(70 / 145, 74 / 145))
    parser.add_argument("--mode", choices=["start", "steady", "brake"])
    parser.add_argument("--screen-count", type=int, default=146)
    parser.add_argument("--near-swing-bias", type=float, default=0)
    parser.add_argument("--near-clearance", type=float, default=0)
    parser.add_argument("--backing", action="store_true")
    args = parser.parse_args()
    jobs = [(mode, lead, lift, tuple(args.window), tuple(args.steady_window),
             args.near_swing_bias, args.near_clearance, 1104 if args.dense else args.screen_count, args.dense)
            for lead in ((args.lead,) if args.lead else ("R", "L"))
            for mode, lift in zip(("start", "steady", "brake"), args.lifts)
            if args.mode in (None, mode)]
    with ProcessPoolExecutor(max_workers=min(len(jobs), 4), initializer=init,
                             initargs=(args.backing,)) as pool:
        results = []
        for row in pool.map(run, jobs):
            results.append(row)
            print({k: v for k, v in row.items() if k not in ("rows", "failures")}, flush=True)
    args.output.write_text(json.dumps(results, indent=2) + "\n")
    return 1 if any(row["topology_failures"] for row in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
