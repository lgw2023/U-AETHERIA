"""Exercise both native R04 views through LOCO's clock and presentation controller."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from fractions import Fraction as F
from math import ceil
from pathlib import Path

from loco2.control import Controller
from loco2.plan import Stage
from tools.certify_b import problems, save

from r04_profiles import load_profile
from s04_walk import StaggeredPlan, movement_states
from verify_controls import packet

STAGE = Stage((300, 420), 300)


def near(a, b, tolerance=1e-10):
    return max(abs(v-w) for v, w in zip(a, b, strict=True)) <= tolerance


class NativeViews:
    def __init__(self, evaluators):
        self.evaluators = evaluators

    def evaluate(self, pose):
        return self.evaluators[pose.profile_id].evaluate(pose, deep_ghost=True)


def present(controller, now, rig):
    request = controller.issue(now, force=True)
    frame = controller.render(request)
    issues = problems(request.pose, frame.result, rig)
    if issues or frame.result.topology["raw_closed4"]["pixels"]:
        raise ValueError((now, request.pose.cycle_mode, request.pose.phase, issues, frame.result.topology))
    assert controller.submit(frame)
    pose = request.pose
    if pose.status == "Idle":
        assert frame.result.rgba_sha256 == rig.spec["frozen_neutral_rgba8_sha256"]
    return pose, dict(packet=packet(pose, request.generation, controller.plan.scale),
                      mode=pose.cycle_mode, phase=str(pose.phase), velocity=pose.measured_plan_velocity_px_s,
                      native=[asdict(foot) for foot in frame.result.feet], rgba_sha256=frame.result.rgba_sha256)


def schedule(period, other_period, other_tier, scenario):
    if scenario == "start-stop":
        end = period
        events = {period / 7: ("stop",), period / 2: (), end: ()}
        boundaries = (F(0), period/2, end)
    elif scenario == "long":
        end = period * 12
        events = {period * F(227, 20): ("stop",)}
        boundaries = (F(0), *(period * (F(1, 2) + i) for i in range(12)), end)
    elif scenario == "pause":
        pause, gap = period * F(3, 4), F(8, 17)
        end = 4*period + gap
        events = {pause: ("pause",), pause + gap: ("resume",),
                  F(13, 4)*period + gap: ("stop",)}
        boundaries = (F(0), period/2, 3*period/2+gap, 5*period/2+gap, 7*period/2+gap, end)
    else:
        pause = period * F(3, 4)
        gap = F(8, 17)
        changed_start = gap + period * F(3, 2)
        # LOCO blends the rate in the next cycle using a harmonic mean period.
        changed_end = changed_start + 2 / (1/period + 1/other_period)
        brake_start = changed_end + 2*other_period
        end = brake_start + other_period/2
        events = {pause: ("pause",), pause + gap: ("resume",),
                  pause + gap + period/10: ("speed", other_tier),
                  changed_end + F(199, 100)*other_period: ("stop",)}
        boundaries = (F(0), period/2, changed_start, changed_end, changed_end + other_period, brake_start, end)
    return events, boundaries, end


def run(job):
    direction, tier, scenario, materials, output, gait = job
    candidate, rig, evaluator, _ = load_profile(direction, materials, gait, allow_candidate=True)
    plan = StaggeredPlan(rig.spec, candidate, STAGE)
    controller = Controller(plan, evaluator)
    if tier != "low":
        assert controller.command("speed", 0, tier)
    neutral, _ = present(controller, 0, rig)
    play = controller.dispatch("play", 0)
    period = candidate.steady_periods[tier]
    other_tier = "high" if tier == "low" else "low"
    other = candidate.steady_periods.get(other_tier, period)
    events, boundaries, end = schedule(period, other, other_tier, scenario)
    eps = F(1, 10**7)
    # Exact boundaries witness every landing even when the clock overshoots a contact.
    times = set(events) | set(boundaries) | {t + eps for t in boundaries}
    times |= {t - eps for t in boundaries if t}
    if scenario == "long":
        times |= {period*(F(1, 2)+i+F(k, 145))
                  for i in range(11) for k in (69, 70, 74, 75)}
        times |= {F(k, 60) for k in range(ceil(end*60)+1)}
    else:
        tick = F(0)
        increments = (F(1, 60), F(2, 67), F(1, 30), F(7, 373))
        while tick < end:
            for step in increments:
                times.add(tick)
                tick += step
        times.add(tick)
    before_pause = None
    rows, receipts, witnesses = [], [play], {}
    own = {foot.side: foot.anchor_world[2] for foot in neutral.feet}
    landings = {side: [] for side in own}
    prior = neutral
    stale = None
    led = False
    for tick in sorted(times):
        event = events.get(tick)
        if event:
            if event[0] == "pause":
                stale = controller.issue(tick)
            receipt = controller.dispatch(event[0], tick, *event[1:])
            assert receipt.state == "accepted"
            receipts.append(receipt)
            if event[0] == "pause":
                before_pause, _ = present(controller, tick, rig)
                assert not controller.submit(controller.render(stale))
        pose, row = present(controller, tick, rig)
        if event and event[0] == "resume":
            assert pose.root_world == before_pause.root_world and pose.feet == before_pause.feet
        if pose.status == "Paused":
            assert pose.root_world == before_pause.root_world and pose.feet == before_pause.feet
        if not led and any(foot.contact == "swing" for foot in pose.feet):
            assert [foot.side for foot in pose.feet if foot.contact == "swing"] == [candidate.lead]
            led = True
        assert (pose.root_world[2] - prior.root_world[2])*plan.sign >= -1e-12
        assert pose.stage_root_px == STAGE.project(pose.root_world)
        for previous, current in zip(prior.feet, pose.feet, strict=True):
            if previous.contact == current.contact == "support":
                assert near(previous.anchor_world, current.anchor_world)
            if previous.contact == "swing" and current.contact == "support":
                assert near(previous.planned_landing_world, current.anchor_world)
                z = current.anchor_world[2]
                landings[current.side].append(dict(t=str(tick), anchor=current.anchor_world,
                                                  step_px=(z - own[current.side]) * plan.sign * plan.scale))
                own[current.side] = z
        witnesses[tick] = pose
        prior = pose
        rows.append(row)
    for t in boundaries[1:]:
        exact = witnesses[t]
        assert all(foot.contact == "support" for foot in exact.feet), (scenario, t, exact)
        before, after = witnesses[t - eps], witnesses[t + eps]
        assert abs(after.measured_plan_velocity_px_s - before.measured_plan_velocity_px_s) < 1e-5
        for a, b in zip(before.feet, after.feet, strict=True):
            assert near(a.desired_world, b.desired_world, tolerance=1e-8)
    final = witnesses[end]
    assert led and movement_states(final) == ("DoubleSupport", "Neutral", "Idle")
    assert all(foot.chain_px == (0, 0) for foot in final.feet)
    assert all(receipt.state == "presented" for receipt in receipts)
    counts = {side: len(steps) for side, steps in landings.items()}
    expected_cycles = {"start-stop": 1, "long": 12, "pause": 4}
    if scenario in expected_cycles:
        assert near((final.root_world[2] * plan.sign * plan.scale,),
                    (candidate.transition_stride_px + (expected_cycles[scenario] - 1) * candidate.stride_px,))
    if scenario == "long":
        assert set(counts.values()) == {12}
        assert all({round(step["step_px"]) for step in steps} == {candidate.transition_stride_px, candidate.stride_px} for steps in landings.values())
    if scenario == "pace":
        assert any(row["mode"] == "steady" and abs(row["velocity"] - float(candidate.speed(other_tier))) < 1e-9
                   for row in rows)
    summary = dict(direction=direction, tier=tier, scenario=scenario, frames=len(rows),
                   contacts=counts, landings=landings, neutral=rows[-1]["rgba_sha256"],
                   final_state=movement_states(final), final_root_px=final.root_world[2]*plan.scale,
                   native_30hz_ticks=sum((t*30).denominator == 1 for t in times),
                   native_60hz_ticks=sum((t*60).denominator == 1 for t in times),
                   retired=controller.rejected_stale, receipts=[asdict(r) for r in receipts])
    save(output / f"{direction}-{tier}-{scenario}.json", dict(summary=summary, rows=rows))
    print(direction, tier, scenario, len(rows), counts, flush=True)
    return summary


def switch(materials, output, gait):
    left, right = (load_profile(direction, materials, gait, allow_candidate=True) for direction in ("s04", "s05"))
    plan = StaggeredPlan(left[1].spec, left[0], STAGE)
    views = {candidate.profile_id: (rig.spec, candidate) for candidate, rig, _, _ in (left, right)}
    evaluator = NativeViews({candidate.profile_id: engine for candidate, _, engine, _ in (left, right)})
    controller = Controller(plan, evaluator, views)
    initial, _ = present(controller, 0, left[1])
    assert left[0].speed("low") == right[0].speed("low")
    now = F(0)
    rows = []
    leg_roots = []
    for current, target in ((left, right), (right, left)):
        candidate, rig, *_ = current
        t = candidate.steady_periods["low"]
        assert controller.command("play", now)
        present(controller, now + t/4, rig)
        assert not controller.command("face", now + t/4, target[0].profile_id)
        assert controller.command("stop", now + t)
        end = now + 2*t
        for sample in range(1, 31):
            at = now + t + t*F(sample, 30)
            stopped, row = present(controller, at, rig)
            rows.append(row)
        leg_roots.append(stopped.root_world[2]*plan.scale)
        assert movement_states(stopped) == ("DoubleSupport", "Neutral", "Idle")
        face = controller.dispatch("face", end, target[0].profile_id)
        assert face.state == "accepted"
        assert not controller.command("play", end)
        turned, row = present(controller, end, target[1])
        assert face.state == "presented" and turned.facing == target[0].facing
        assert near(turned.root_world, stopped.root_world) and near(turned.stage_root_px, stopped.stage_root_px)
        assert all(foot.anchor_world == foot.desired_world and foot.chain_px == (0, 0) for foot in turned.feet)
        assert all(not near(a.anchor_world, b.anchor_world) for a, b in zip(turned.feet, stopped.feet, strict=True))
        rows.append(row)
        now = end
    assert near(turned.root_world, initial.root_world) and near(turned.stage_root_px, initial.stage_root_px)
    save(output / "bidirectional.json", dict(frames=len(rows), switches=2, initial_root=initial.root_world,
                                              final_root=turned.root_world, rows=rows))
    return dict(frames=len(rows), switches=2, returned_to_stage_center=True,
                roots_native_px=leg_roots, practical_display_speed_px_s=float(left[0].speed("low"))*186/1086)


def planning(matrix, materials, output, gait):
    # Replay each scenario at two cadences and compare their full state at the
    # shared checkpoints, including command boundaries and the final anchors.
    summaries = []
    for number, (direction, tier, scenario) in enumerate(matrix):
        candidate, rig, _, _ = load_profile(direction, materials, gait, allow_candidate=True)
        period = candidate.steady_periods[tier]
        other = "high" if tier == "low" else "low"
        events, boundaries, end = schedule(period, candidate.steady_periods.get(other, period), other, scenario)
        checkpoints = sorted({F(0), end, *events, *boundaries})
        count = 1467 if number < 8 else 1466
        states = []
        for cadence in (0, 1):
            plan = StaggeredPlan(rig.spec, candidate, STAGE)
            plan.speed(tier, 0)
            assert plan.play(0)
            # Keep distinct, non-uniform phases within each coarse interval.
            offsets = (F(1, 9), F(5, 9), F(8, 9))
            times = {end*(i + offsets[(i+cadence) % 3])/count for i in range(count)}
            prior = plan.snapshot()
            reference = []
            for tick in sorted(times | set(checkpoints)):
                event = events.get(tick)
                if event:
                    command, *args = event
                    changed = plan.speed(*args, tick) if command == "speed" else getattr(plan, command)(tick)
                    assert changed
                else:
                    plan.advance(tick)
                pose = plan.snapshot()
                assert (pose.root_world[2]-prior.root_world[2])*plan.sign >= -1e-12
                assert all(foot.desired_world == foot.anchor_world for foot in pose.feet if foot.contact == "support")
                if tick in checkpoints:
                    reference.append(pose)
                prior = pose
            assert movement_states(prior) == ("DoubleSupport", "Neutral", "Idle")
            states.append(reference)
        assert states[0] == states[1]
        summaries.append(dict(direction=direction, tier=tier, scenario=scenario, ticks_per_cadence=count,
                              extra_command_and_boundary_checkpoints=len(checkpoints),
                              final_state=movement_states(prior), same_state_at_checkpoints=True))
    save(output/"planning-summary.json", dict(
        scheduled_ticks_per_cadence=sum(row["ticks_per_cadence"] for row in summaries),
        cadences=2, scenarios=summaries))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--gait", choices=("d16", "d36"), default="d16")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--planning-only", action="store_true")
    args = parser.parse_args()
    tiers, change = (("low", "high"), "pace") if args.gait == "d16" else (("low",), "pause")
    matrix = [(d, tier, scenario) for d in ("s04", "s05")
              for tier in tiers for scenario in ("start-stop", "long", change)]
    planning(matrix, args.materials, args.output, args.gait)
    if args.planning_only:
        return
    jobs = [(*scenario, args.materials, args.output, args.gait) for scenario in matrix]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(run, jobs))
    save(args.output / "control-summary.json", dict(scenarios=results, switch=switch(args.materials, args.output, args.gait)))


if __name__ == "__main__":
    main()
