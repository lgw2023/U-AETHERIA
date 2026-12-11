"""Measure the S05 D36 reachable domain at real R11 contact and ankle targets."""
import argparse
from fractions import Fraction
import json
from pathlib import Path
import subprocess

from r04_dense import MODES, PHASES
from r04_profiles import load_profile
from s04_walk import StaggeredPlan
from loco2.plan import Cycle, Stage

HERE = Path(__file__).parent


def packets(rig, profile):
    plan = StaggeredPlan(rig.spec, profile, Stage((0, 0), rig.spec["source_px_per_character_height"]))
    rate = profile.speed("low")
    for mode in MODES:
        stride = profile.stride_px if mode == "steady" else profile.transition_stride_px
        plan.cycle = Cycle(1, mode, Fraction(0), Fraction(0), stride, rate, rate)
        for phase in sorted(set(PHASES) | {Fraction(1, 8)}):
            plan.active_s = plan.cycle.time_at_phase(phase)
            pose = plan.snapshot()
            yield dict(track=mode, phase=str(phase),
                       grid=phase in PHASES,
                       timing=dict(mode=mode, phase=float(pose.phase), doubleSupport=profile.steady_window,
                                   lead={"L": "left", "R": "right"}[profile.lead]),
                       feet=[dict(side={"L": "left", "R": "right"}[foot.side], local=foot.chain_px,
                                  contact=foot.contact, swingPhase=foot.swing_phase) for foot in pose.feet])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    profile, rig, _, _ = load_profile("s05", args.materials, "d36")
    args.output.mkdir(mode=0o700)
    path = args.output / "targets.json"
    path.write_text(json.dumps(list(packets(rig, profile))) + "\n")
    subprocess.run(["node", HERE / "r12_reach.mjs", path, args.output], check=True)


if __name__ == "__main__":
    main()
