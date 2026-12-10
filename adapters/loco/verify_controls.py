"""Exercise LOCO's control clock and transmit S04 targets to the Studio contract."""
import argparse
from dataclasses import asdict
from fractions import Fraction as F
import json
from pathlib import Path

from loco2.control import Controller
from loco2.plan import Stage
from tools.certify_b import problems

import scan
from s04_walk import Candidate, StaggeredPlan, movement_states


def packet(pose, generation, source_scale):
    return dict(version=1, generation=generation, time=float(pose.time_s), facing=pose.facing,
                movement=movement_states(pose), rootOffset=[pose.root_world[2] * source_scale,
                                                            -pose.root_world[1] * source_scale],
                feet=[dict(side={"R": "right", "L": "left"}[foot.side],
                           local=foot.chain_px, contact=foot.contact, world=foot.desired_world,
                           anchor=foot.anchor_world, landing=foot.planned_landing_world)
                      for foot in pose.feet])


def run(candidate, tier, stop_fraction):
    rig, evaluator = scan.rig, scan.evaluator
    stage = Stage((300, 420), 300)
    plan = StaggeredPlan(rig.spec, candidate, stage)
    controller = Controller(plan, evaluator)
    controller.dispatch("speed", F(0), tier)
    play = controller.dispatch("play", F(0))
    retained = controller.issue(F(0))
    dt = candidate.steady_periods[tier]
    pause_at = dt / 4
    pause = controller.dispatch("pause", pause_at)
    stale = controller.render(retained)
    assert not controller.submit(stale)
    parked = controller.issue(pause_at)
    assert controller.submit(controller.render(parked))
    assert pause.state == "presented" and play.state == "superseded"
    frozen = plan.snapshot()
    resume_at = pause_at + F(1, 7)
    resume = controller.dispatch("resume", resume_at)
    assert plan.snapshot().root_world == frozen.root_world
    assert plan.snapshot().feet == frozen.feet

    # Approach each authored boundary from both sides using a fixed absolute clock.
    offset = resume_at - pause_at
    start_end = offset + dt / 2
    stop_at = start_end + stop_fraction * dt
    brake_start = start_end + dt
    stop_end = brake_start + dt / 2
    epsilon = F(1, 10**7)
    events = [(t, command) for t, command in ((stop_at, "stop"),)]
    for t in (start_end, brake_start, stop_end):
        events += [(t + shift, None) for shift in (-epsilon, 0, epsilon)]
    tick = resume_at
    for step in (F(7,120), F(2,67), F(9,101), F(3,53)) * 31:
        tick += step
        if tick > stop_end + F(1, 10):
            break
        events.append((tick, None))
    events.append((resume_at, None))

    rows = []
    poses = {}
    for tick, command in sorted(events, key=lambda event: event[0]):
        if command == "stop":
            stop = controller.dispatch("stop", tick)
        request = controller.issue(tick, force=True)
        frame = controller.render(request)
        assert controller.submit(frame)
        assert not problems(request.pose, frame.result, rig)
        pose = request.pose
        poses[tick] = pose
        rows.append(dict(packet=packet(pose, request.generation, plan.scale), mode=pose.cycle_mode,
                         sequence=request.sequence, velocity=pose.measured_plan_velocity_px_s,
                         native=[asdict(foot) for foot in frame.result.feet], rgba_sha256=frame.result.rgba_sha256))
    assert resume.state == stop.state == "presented"
    assert poses[stop_end].status == "Idle"
    assert rows[-1]["rgba_sha256"] == rig.spec["frozen_neutral_rgba8_sha256"]
    assert all(abs(value) < 1e-9 for foot in poses[stop_end].feet for value in foot.chain_px)
    assert abs(poses[stop_end].root_world[2] * plan.scale + 24) < 1e-9
    for t in (start_end, brake_start, stop_end):
        before, exact, after = (poses[t + shift] for shift in (-epsilon, 0, epsilon))
        assert abs(after.measured_plan_velocity_px_s - before.measured_plan_velocity_px_s) < 1e-6
        for a, b in zip(before.feet, after.feet, strict=True):
            assert a.side == b.side and max(abs(x-y) for x,y in zip(a.desired_world,b.desired_world)) < 1e-8
        assert movement_states(exact)[0] == "DoubleSupport"
    assert movement_states(poses[start_end])[1] == movement_states(poses[brake_start])[1] == "Staggered"
    assert movement_states(poses[stop_end]) == ("DoubleSupport", "Neutral", "Idle")
    assert any(row["packet"]["feet"][0]["contact"] == "swing" for row in rows)
    assert any(row["packet"]["feet"][1]["contact"] == "swing" for row in rows)
    assert controller.rejected_geometry == 0 and controller.rejected_stale == 1
    return dict(tier=tier, requested_stop_fraction=str(stop_fraction), root_stop_px=-24,
                boundary_times=[str(t) for t in (start_end, brake_start, stop_end)],
                generation_retired=True, receipts=[asdict(item) for item in (play, pause, resume, stop)], rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--lead", choices=["L", "R"], default="R")
    parser.add_argument("--lifts", type=float, nargs=3, default=(6, 7, 9))
    parser.add_argument("--steady-window", type=float, nargs=2, default=(70/145, 74/145))
    parser.add_argument("--window", type=float, nargs=2, default=(0, 1))
    parser.add_argument("--near-swing-bias", type=float, default=0)
    parser.add_argument("--near-clearance", type=float, default=0)
    parser.add_argument("--backing", action="store_true")
    args = parser.parse_args()
    scan.init(args.backing)
    candidate = Candidate(scan.base, lead=args.lead, lifts=tuple(args.lifts),
                          steady_window=tuple(args.steady_window), transition_window=tuple(args.window),
                          near_swing_bias=args.near_swing_bias, near_clearance=args.near_clearance)
    results = [run(candidate, tier, u) for tier in ("low", "high") for u in (F(1, 13), F(10, 13))]
    args.output.write_text(json.dumps(results, default=str, indent=2) + "\n")
    print("Control scenarios:", len(results), "native frames:", sum(len(d["rows"]) for d in results))


if __name__ == "__main__":
    main()
