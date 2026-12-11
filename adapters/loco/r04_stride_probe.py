"""Screen larger strides against real art without registering them as walk profiles."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from fractions import Fraction as F
from pathlib import Path

from PIL import Image

from loco2.plan import Cycle, Stage
from tools.certify_b import save

from r04_dense import MODES
from r04_profiles import load_profile
from s04_walk import Candidate, StaggeredPlan


@dataclass(frozen=True)
class Extended(Candidate):
    factor: float = 1.0

    def sample(self, mode, phase):
        root, speed, feet = super().sample(mode, phase)
        return root*self.factor, speed*self.factor, {
            side:(anchor*self.factor, landing*self.factor, target*self.factor, lift, swing)
            for side, (anchor, landing, target, lift, swing) in feet.items()
        }


def probe(job):
    direction, stride, materials, output = job
    candidate, rig, _, _ = load_profile(direction, materials)
    profile = Extended(**vars(candidate), factor=stride/16)
    plan = StaggeredPlan(rig.spec, profile, Stage((0, 0), 1241))
    rows = []
    for mode in MODES:
        distance = stride if mode == "steady" else stride//2
        rate = stride/profile.steady_periods["low"]
        plan.cycle = Cycle(1, mode, F(0), F(0), distance, rate, rate)
        peak = {key: 0 for key in ("structural", "raw_closed4", "raw_closed8")}
        failures, max_dx = 0, 0
        for i in range(146):
            u = F(i, 145)
            plan.active_s = plan.cycle.time_at_phase(u)
            walk = plan.snapshot()
            pose = rig.pose({foot.side: foot.chain_px for foot in walk.feet})
            max_dx = max(max_dx, *(abs(foot.chain_px[0]) for foot in walk.feet))
            parts = rig.scene.stack(pose)
            result, _ = rig.topology.audit(parts, rig.lower(parts), pose)
            for key in peak:
                peak[key] = max(peak[key], result[key]["pixels"])
            if any(result[key]["pixels"] for key in peak):
                if not failures:
                    Image.fromarray(rig.compose(parts)).save(output/f"{direction}-d{stride}-{mode}-first.png")
                failures += 1
        rows.append(dict(mode=mode, phases=146, max_local_foot_dx_px=max_dx,
                         failures=failures, topology_peak=peak))
    high = float(stride/profile.steady_periods["high"])
    return dict(direction=direction, stride_px=stride, rows=rows,
                predicted_high_display_px_s={w:high * w / 1086 for w in (186, 372)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    jobs = [(direction, stride, args.materials, args.output)
            for direction in ("s04", "s05") for stride in (16, 20, 24)]
    with ProcessPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(probe, jobs))
    save(args.output/"stride-summary.json", rows)


if __name__ == "__main__":
    main()
