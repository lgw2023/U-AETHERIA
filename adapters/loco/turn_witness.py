"""Check R13 against real LOCO registrations and the approved D36 plan."""
import argparse
from dataclasses import asdict
from fractions import Fraction as F
from hashlib import sha256
import json
from math import ceil, dist, sqrt
from pathlib import Path

from PIL import Image
from loco2.plan import SIDES, Stage

from adapters.loco.turn import TurnPlan, TurnProfile, rotate
from adapters.loco.turn_control import TurnSession

PROFILE = Path(__file__).parent / "profiles/c03-r13-turn.json"


def history(profile, data, source):
    original = json.loads((source / "data/directions.json").read_bytes())["directions"]
    root = (0.035, 0, 0.125)
    stage = Stage((300, 420), 400)
    sx, sy = stage.project(root)
    fit_errors = []
    views = {}
    for view in profile.views:
        frozen = original[view.facing]
        item = data["views"][view.facing]
        assert frozen["art_id"] == item["artId"]
        assert view.height == frozen["body_height_px_per_character_unit"]
        assert view.anchor == tuple(frozen["movement_anchor_xy_px"])
        assert view.axes == (frozen["projection"]["canvas_dx"], frozen["projection"]["toward_eye"])
        plan = TurnPlan(profile, view.facing, next(v.facing for v in profile.views if v != view),
                        root, stage)
        im = Image.open(source / "frozen" / item["artFile"])
        assert list(im.size) == item["canvas"] and im.mode == "RGBA"
        assert sha256(im.tobytes()).hexdigest() == item["rgbaSha256"] == frozen["art_rgba8_sha256"]
        record = {}
        for index, (side, foot) in enumerate(zip(SIDES, plan.sample(0).feet, strict=True)):
            expected = tuple(frozen["feet"][side]["reference_xy_px"])
            assert view.feet[index] == expected
            h, d, row = view.neutral[index]
            reprojection = (view.anchor[0]+(foot.stage_xy[0]-sx)*view.height/stage.body_height_px,
                            view.anchor[1]+(foot.stage_xy[1]-sy)*view.height/stage.body_height_px)
            assert dist(reprojection, expected) < 1e-10 and foot.world[1] == root[1]
            assert abs(foot.world[0] - root[0] - d) < 1e-12
            fit_errors.append(abs(h-rotate(profile.common[index], view.yaw)[0])*data["bodyReferencePx"])
            record[side] = dict(source=expected, reprojection=reprojection,
                                depthInferredReferencePx=d*data["bodyReferencePx"],
                                contactRowOffsetSourcePx=row*view.height, groundY=foot.world[1])
        views[view.facing] = dict(yaw=view.yaw, sourceAxes=view.axes, rasterSha256=item["rgbaSha256"],
                                  feet=record)
    return dict(views=views, commonMaximumReferencePx=max(fit_errors),
                commonRmsReferencePx=sqrt(sum(x*x for x in fit_errors)/len(fit_errors)))


def ticks(duration, rate):
    if rate:
        return {*[F(i, rate) for i in range(ceil(duration*rate))], duration}
    at, samples = F(0), set()
    while at < duration:
        for step in (F(1, 52), F(7, 300), F(1, 111), F(2, 49)):
            if at >= duration:
                break
            samples.add(at)
            at += step
    return samples | {duration}


def replay(plan, rate):
    points = ticks(plan.duration, rate)
    previous = plan.sample(0)
    peak_lock = peak_skew = lift = 0
    contacts, intermediate, landings = set(), 0, set()
    for at in sorted(points):
        pose = plan.sample(at)
        assert pose.root_world == plan.root
        assert (pose.yaw-previous.yaw)*(plan.end_yaw-plan.start_yaw) >= -1e-12
        assert (pose.phase == "swing") == (pose.support != "double")
        contacts.add(pose.support)
        intermediate += min(plan.start_yaw, plan.end_yaw) < pose.yaw < max(plan.start_yaw, plan.end_yaw)
        for foot, prior in zip(pose.feet, previous.feet, strict=True):
            assert foot.side == prior.side and foot.world[1] >= plan.root[1]
            lift = max(lift, foot.world[1]-plan.root[1])
            peak_skew = max(peak_skew, abs(foot.yaw-pose.yaw))
            if foot.contact == "support":
                peak_lock = max(peak_lock, dist(foot.world, foot.anchor_world))
                if foot.anchor_world == prior.anchor_world and prior.contact == "support":
                    assert prior.stage_xy == foot.stage_xy and prior.yaw == foot.yaw
                if foot.anchor_world != prior.anchor_world:
                    assert foot.world == prior.landing_world
                    landings.add((foot.side, foot.world))
            else:
                assert foot.anchor_world == prior.anchor_world
            if pose.support == foot.side:
                assert pose.transfer_world == foot.world
        previous = pose
    assert previous.ended and previous.yaw == plan.end_yaw
    assert contacts == {"double", *SIDES} and peak_lock == 0 and intermediate > 0
    assert len(landings) == len(plan.steps) and lift > 0
    for index, step in enumerate(plan.steps):
        at = (index+1)*plan.profile.step
        eps = F(1, 10**7)
        before, exact, after = (plan.sample(t) for t in (at-eps, at, at+eps))
        assert before.feet[step.foot].contact == "swing"
        assert exact.feet[step.foot].anchor_world == step.landing.world
        assert exact.support == after.support == "double"
        assert all(dist(a.world, b.world) < 1e-9 for a, b in zip(before.feet, exact.feet, strict=True))
    return dict(samples=len(points), intermediateSamples=intermediate, landings=len(landings),
                maxSupportingDrift=peak_lock, maxFootBodyAngle=peak_skew,
                maxClearanceStagePx=lift*plan.stage.body_height_px)


def controls(walk, views, profile):
    # Explicitly attach a test presentation sink. The production R09 catalog
    # still advertises its historical static switch.
    routes = {("front", "right"), ("right", "front")}
    session = TurnSession(walk, views, profile, routes)
    trace = []
    submissions = []
    now = F(0)

    def submit(packet, drawn=True, expected=True):
        accepted = session.submit(packet, drawn=drawn)
        assert accepted == expected
        trace.extend(packet.events if accepted else ())
        pose = packet.turn
        submissions.append(dict(generation=packet.generation, sequence=packet.sequence, kept=accepted,
                                yaw=pose.yaw if pose else None,
                                walk=packet.walk.status if packet.walk else None, facing=packet.facing))

    def present(at):
        packet = session.issue(at)
        assert packet is not None
        submit(packet)
        return packet

    def command(action, **kwargs):
        session.command(action, now, **kwargs)

    assert present(now).walk.status == "Idle"
    command("face", target="front", request=1)
    assert present(now).turn.yaw == 90
    now += F(27, 100)
    stale = session.issue(now)
    assert 0 < stale.turn.yaw < 90 and session.issue(now) is None
    command("pause")
    submit(stale, expected=False)
    held = present(now).turn
    now += F(3, 10)
    assert present(now).turn == held
    command("hide")
    now += F(12, 10)
    assert session.issue(now) is None
    command("show")
    assert present(now).turn == held
    command("resume")
    command("face", target="right", request=2)
    command("stop")
    now += F(4, 10)
    assert 0 < present(now).turn.yaw < held.yaw
    now += F(2)
    endpoint = session.issue(now)
    assert endpoint.turn.ended and session.facing == "right"
    submit(endpoint, drawn=False, expected=False)
    assert session.facing == "right"
    present(now)
    assert session.facing == "front"
    parked = present(now)
    assert parked.turn is None and parked.neutral == endpoint.turn and parked.root_world == endpoint.root_world
    assert [event["status"] for event in trace if event["request"] == 1] == [
        "accepted", "started", "presented", "completed", "retired"]
    assert [event["status"] for event in trace if event["request"] == 2] == ["accepted", "retired"]

    command("face", target="left", request=3)
    assert present(now).turn is None
    assert trace[-1]["status"] == "unsupported"
    command("face", target="right", request=4)
    command("play")
    assert present(now).turn.yaw == 0
    now += F(7, 10)
    assert 0 < present(now).turn.yaw < 90
    now += F(1)
    assert present(now).turn.ended
    assert present(now).walk.status == "Starting"
    now += F(9, 10)
    walking = present(now).walk
    assert walking.status == "Walking"
    command("hide")
    command("face", target="front", request=5)
    before_hidden = walk.snapshot()
    now += F(1, 2)
    assert session.issue(now) is None
    after_hidden = walk.snapshot()
    assert before_hidden.root_world == after_hidden.root_world and before_hidden.feet == after_hidden.feet
    command("show")
    assert present(now).turn is None
    seen = set()
    for _ in range(114):
        now += F(1, 60)
        packet = present(now)
        if packet.walk:
            seen.add(packet.walk.status)
        if packet.turn:
            assert {"Braking", "Idle"} <= seen
            assert packet.turn.root_world == walk.snapshot().root_world
            assert packet.turn.root_world[2] > walking.root_world[2]
            # LOCO's historical right walk supplies observed horizontal/vertical
            # placement. R13 then adds an inferred camera-depth component.
            for old, new in zip(walk.snapshot().feet, packet.turn.feet, strict=True):
                assert old.side == new.side and dist(old.desired_world[1:], new.world[1:]) < 1e-10
            break
    else:
        raise AssertionError("Braking did not hand off to the turn")
    now += F(3, 4)
    assert 0 < present(now).turn.yaw < 90
    now += F(7, 10)
    assert present(now).turn.ended
    assert present(now).facing == "front"
    return dict(events=trace, submissions=submissions, usedRegisteredD36=True, sink="test")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("loco_r01", "materials", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, mode=0o700)
    data = json.loads(PROFILE.read_bytes())
    profile = TurnProfile.read(data)
    result = history(profile, data, args.loco_r01)
    scenarios = []
    root, stage = (.031, 0, .14), Stage((232, 440), 1241)
    for source, target in (("right", "front"), ("front", "right")):
        for pairs in (2, 3):
            for lead in SIDES:
                plan = TurnPlan(profile, source, target, root, stage, pairs=pairs, lead=lead)
                for rate in (30, 60, None):
                    stats = replay(plan, rate)
                    assert stats["maxFootBodyAngle"] <= 90/(2*pairs)+1e-10
                    scenarios.append(dict(source=source, target=target, steps=2*pairs, lead=lead,
                                          rate=rate or "irregular", duration=float(plan.duration), **stats))
    # Wrap and both signs of 180° rotations are geometry only.
    for source, target, direction in (("left", "front", 1), ("front", "left", -1),
                                       ("front", "back", 1), ("front", "back", -1)):
        plan = TurnPlan(profile, source, target, root, stage, direction=direction)
        replay(plan, 60)
    result["replays"] = scenarios
    result["comparison360"] = {"wrapPaths": 2, "halfTurnPaths": 2, "presentation": "geometry"}
    (args.output / "geometry.json").write_text(json.dumps(result, indent=2)+"\n")
    # This imports the existing locally installed LOCO and its private package setup.
    from r04_profiles import load_profile
    from s04_walk import StaggeredPlan
    candidate, rig, _, _ = load_profile("s05", args.materials, "d36")
    views = {"right": (rig.spec, candidate)}
    plan = StaggeredPlan(rig.spec, candidate, stage)
    control = controls(plan, views, profile)
    (args.output / "control.json").write_text(json.dumps(control, indent=2)+"\n")
    # Full sample timeline remains available for the body binding work.
    plan = TurnPlan(profile, "front", "right", root, stage)
    timeline = [{"seconds": float(t), **asdict(plan.sample(t))} for t in sorted(ticks(plan.duration, 60))]
    (args.output / "timeline-front-right.json").write_text(json.dumps(timeline, indent=2)+"\n")
    print(f"{len(scenarios)} bidirectional clock replays, {sum(r['samples'] for r in scenarios)} samples")


if __name__ == "__main__":
    main()
