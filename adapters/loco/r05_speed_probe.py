"""Screen materially faster contact-locked hypotheses against the actual side artwork."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from fractions import Fraction as F
from pathlib import Path
import subprocess

import numpy as np

from PIL import Image

from loco2.gait_curve import ease
from loco2.plan import Cycle, Stage
from tools.certify_b import problems, save

from r04_assets import ASSET_IDS, G02_CROP
from r04_dense import MODES
from r04_profiles import load_profile
from r04_stride_probe import Extended
from s04_walk import StaggeredPlan

TRIALS = (("s04", 36, F(3, 4)), ("s05", 36, F(3, 4)),
          ("s05", 48, F(17, 20)), ("s05", 60, F(22, 25)))


def s04_linked_lining(rig, original_stack, materials):
    """Try the existing registered lining when either anatomical leg lifts."""
    with Image.open(materials / f"{ASSET_IDS['s04']}.png") as image:
        texture = np.array(image.convert("RGBA"))
    name = ASSET_IDS["s04"]
    xy = G02_CROP[0], G02_CROP[1] + 2
    index = rig.native.STACK.index(rig.native.G02_HEM)

    def stack(pose):
        strength = max(ease(-pose.L[1] / 3), ease((-pose.R[1] - 2) / 4))
        pixels = texture.copy()
        pixels[..., 3] = np.rint(pixels[..., 3] * strength).astype(np.uint8)
        part = rig.native.Part(name, Image.fromarray(pixels), xy, strength > 0)
        parts = original_stack(pose)
        return [*parts[:index], part, *parts[index:]]

    rig.scene.stack = stack
    assert np.array_equal(rig.compose(stack(rig.neutral_pose)), rig.scene.expected)


def probe(job):
    direction, stride, period, materials, output, count, linked = job
    candidate, rig, renderer, original_stack = load_profile(direction, materials)
    if linked:
        assert direction == "s04"
        s04_linked_lining(rig, original_stack, materials)
    # Scale each anchor, swing landing, and root together. Preserve the authored
    # support and swing states, zero ankle angle, and full D16 clearance.
    profile = Extended(**vars(candidate), factor=stride/16)
    plan = StaggeredPlan(rig.spec, profile, Stage((0, 0), 1241))
    rate = stride / period
    stages = {}
    for mode in MODES:
        nominal = stride if mode == "steady" else stride // 2
        plan.cycle = Cycle(1, mode, F(0), F(0), nominal, rate, rate)
        peak = dict(world_lock_px=0., target_px=0., midpoint_px=0., structural=0, closed4=0, closed8=0)
        failures, first = 0, None
        contacts = dict(L=0, R=0)
        previous = {}
        for i in range(count):
            phase = F(i, count - 1)
            plan.active_s = plan.cycle.time_at_phase(phase)
            sample = plan.snapshot()
            for foot in sample.feet:
                if foot.contact == "support":
                    assert foot.anchor_world == foot.desired_world
                    if previous.get(foot.side, "support") == "swing":
                        contacts[foot.side] += 1
                previous[foot.side] = foot.contact
            result = renderer.evaluate(sample, full=False, deep_ghost=True)
            issues = problems(sample, result, rig)
            measures = dict(
                world_lock_px=max((foot.world_lock_error_native_px or 0) for foot in result.feet),
                target_px=max(foot.target_to_actual_native_px for foot in result.feet),
                midpoint_px=max((foot.material_midpoint_error_native_px or 0) for foot in result.feet),
                structural=result.topology["structural"]["pixels"],
                closed4=result.topology["raw_closed4"]["pixels"],
                closed8=result.topology["raw_closed8"]["pixels"])
            for key, value in measures.items():
                peak[key] = max(peak[key], value)
            if issues or measures["closed4"] or measures["closed8"]:
                failures += 1
                if first is None:
                    first = dict(phase=str(phase), issues=issues, topology=result.topology)
                    raster = renderer.evaluate(sample).rgba8
                    label = f"{direction}-{stride}-linked" if linked else f"{direction}-{stride}"
                    Image.frombytes("RGBA", (1086, 1448), raster).save(output/f"{label}-{mode}-failure.png")
        stages[mode] = dict(phases=count, failures=failures, first=first, peaks=peak, landings=contacts)
    return dict(direction=direction, stride_px=stride, period_s=float(period),
                cadence_steps_s=2/float(period), stage_display_px_s={w:float(rate)*w/1086 for w in (186, 372)},
                accepted=False, s04_r_swing_linked_lining=linked, stages=stages)


@dataclass(frozen=True)
class TimedS05(Extended):
    period: F = F(17, 20)

    def speed(self, tier):
        return F(round(self.stride_px * self.factor)) / self.period


class FastS05Plan(StaggeredPlan):
    def set_travel(self):
        stride = round(self.reach.stride_px * self.reach.factor)
        if self.cycle:
            nominal = stride if self.cycle.mode == "steady" else stride // 2
            self.cycle = replace(self.cycle, nominal_stride_px=nominal)

    def play(self, now, requested_stride_px=None):
        accepted = super().play(now, requested_stride_px)
        if accepted:
            self.set_travel()
        return accepted

    def _finish_or_advance(self):
        super()._finish_or_advance()
        self.set_travel()


def continuous_s05(materials, output):
    candidate, rig, renderer, _ = load_profile("s05", materials)
    profile = TimedS05(**vars(candidate), factor=3)
    plan = FastS05Plan(rig.spec, profile, Stage((0, 0), 1241))
    assert plan.play(0)
    start_stop = profile.period * F(11, 4)
    finish = profile.period * 4
    frames = []
    world_error, failures = 0., []
    try:
        command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                   "-s", "558x496", "-r", "30", "-i", "-", "-an", "-c:v", "libx264", "-threads", "2",
                   "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                   str(output / "s05-d48-two-display-sizes.mp4")]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for i in range(ceil_fraction(finish * 30) + 2):
                time = F(i, 30)
                if plan.now < start_stop <= time:
                    assert plan.stop(start_stop)
                plan.advance(time)
                sample = plan.snapshot()
                result = renderer.evaluate(sample, deep_ghost=True)
                issues = problems(sample, result, rig)
                if issues or result.topology["raw_closed4"]["pixels"]:
                    failures.append(dict(time_s=float(time), mode=sample.cycle_mode, issues=issues))
                world_error = max(world_error, *(foot.world_lock_error_native_px or 0 for foot in result.feet))
                frames.append(dict(time_s=float(time), root_px=sample.root_world[2]*plan.scale,
                                   status=sample.status, contacts={foot.side: foot.contact for foot in sample.feet}))
                raw = Image.frombytes("RGBA", result.size, result.rgba8)
                stage = Image.new("RGBA", result.size, (231, 226, 217, 255))
                stage.alpha_composite(raw, (round(frames[-1]["root_px"]), 0))
                panel = Image.new("RGB", (558, 496), (231, 226, 217))
                panel.paste(stage.resize((186, 248), Image.Resampling.LANCZOS), (0, 248))
                panel.paste(stage.resize((372, 496), Image.Resampling.LANCZOS), (186, 0))
                encoder.stdin.write(panel.tobytes())
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("Speed sample encoding failed")
    finally:
        save(output / "s05-d48-continuous.json", dict(frames=frames, failures=failures,
             period_s=float(profile.period), stride_px=48, display_186_px_s=float(profile.speed("low"))*186/1086,
             world_lock_error_px=world_error, final_state=plan.snapshot().status))
    assert plan.snapshot().status == "Idle" and not failures


def ceil_fraction(value):
    return -(-value.numerator // value.denominator)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    jobs = [(*case, args.materials, args.output, 49, False) for case in TRIALS]
    jobs.append((*TRIALS[0], args.materials, args.output, 145, True))
    with ProcessPoolExecutor(max_workers=2) as pool:
        save(args.output / "fast-contact-probes.json", list(pool.map(probe, jobs)))
    continuous_s05(args.materials, args.output)


if __name__ == "__main__":
    main()
