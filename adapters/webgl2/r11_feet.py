"""Measure isolated and coordinated rolling of the actual S05 D36 boots."""
import argparse
from base64 import b64decode, b64encode
from contextlib import contextmanager
from fractions import Fraction
from functools import partial
from http.server import HTTPServer
from io import BytesIO
import json
from pathlib import Path
import subprocess
from threading import Thread

import numpy as np
from PIL import Image
from scipy import ndimage

from r05_live import (DEFAULT_CHROME, HERE, Cycle, PlanSession, Stage, StaggeredPlan,
                      load_profile, packet, save, sync_playwright)
from r07_near_arm import FOUR, EIGHT, decode, stage_rows
from r10_d48 import registered_package
from r10_joints import JointWorkshop, PROFILE
from s05_mask_recipe import build_mask_recipe, delta, smooth, sub

SOLE = PROFILE.with_name("s05-r11-sole-v1.json")
WINDOW = (420, 1065, 755, 1360)
MOTION = PROFILE.with_name("s05-r11-motion-v1.json")
FPS = 30


class RollingWorkshop(JointWorkshop):
    def do_GET(self):
        if self.local() and self.path in ("/sole-roll.mjs", "/flex-leg.mjs"):
            self.send_data((HERE.parents[1] / "web" / self.path[1:]).read_bytes(), "text/javascript")
            return
        if self.local() and self.path in ("/package/legs/r11-foot-rig.mjs", "/package/legs/r11-flex-rig.mjs"):
            self.send_data((HERE / self.path.rsplit("/",1)[1]).read_bytes(), "text/javascript")
            return
        super().do_GET()


def directed_masks(rig, limit):
    recipe, alpha = build_mask_recipe(rig, limit, joints=True)
    distance = ["length", *(sub(delta("R-shaft", axis, True), delta("R-cuff", axis, True))
                            for axis in range(2))]
    targets = {"R-G05-Shaft-Extension", "R-G05-Cuff-Inner-Wall", "R-G05-Shin-End",
               "L-G03-Far-Boot-Body", "L-G03-Far-Boot-Join", "L-G03-Far-Boot-Cuff"}
    for rule in recipe["rules"]:
        if rule["kind"] == "reveal" and rule["target"] in targets:
            rule["alpha"] = ["max", rule["alpha"], ["alpha8", smooth(distance, .30)]]
    return json.dumps(dict(recipe=recipe, alpha={key:b64encode(value).decode() for key, value in alpha.items()})).encode()


def timing(profile, mode, phase):
    return dict(mode=mode, phase=float(phase), doubleSupport=profile.steady_window,
                lead="left" if profile.lead == "L" else "right")


class RollingSession(PlanSession):
    def sample(self, action=None):
        value = super().sample(action)
        pose = self.plan.snapshot()
        value["contactTiming"] = timing(self.plan.reach, pose.cycle_mode, pose.phase)
        for output, foot in zip(value["feet"], pose.feet, strict=True):
            output["swingPhase"] = foot.swing_phase
        return value


def exact_steady(rig, profile, phases):
    plan = StaggeredPlan(rig.spec, profile, Stage((0, 0), 1241))
    rate = profile.speed("low")
    plan.cycle = Cycle(1, "steady", Fraction(0), Fraction(0), profile.stride_px, rate, rate)
    for phase in phases:
        plan.active_s = plan.cycle.time_at_phase(Fraction(phase))
        pose = plan.snapshot()
        value = packet(pose, 1, plan.scale)
        for output, foot in zip(value["feet"], pose.feet, strict=True):
            output["swingPhase"] = foot.swing_phase
        yield dict(packet=value, track="steady", phase=phase)


def scan_rows(rig, profile, samples, limits, soles, *, d48_exact=False):
    rows = [row for row in stage_rows(rig.spec, profile, samples, swing_phases=True)
            if row["track"] != "sweep"]
    if d48_exact:
        center = Fraction(924, 1103)
        extra = {str(center+offset) for offset in (-Fraction(1,4000), Fraction(0), Fraction(1,4000))}
        rows = [rows[0], *exact_steady(rig, profile, extra)]
    else:
        rows, extra = add_contact_events(rig, profile, rows, limits, soles)
    rank = {"neutral":0, "start":1, "steady":2, "brake":3}
    rows.sort(key=lambda row: (rank[row["track"]], Fraction(row.get("phase", "0"))))
    for index, row in enumerate(rows):
        row["packet"]["time"] = index / 120
        row["packet"]["contactTiming"] = timing(profile, row["track"], Fraction(row.get("phase", "0")))
        row["sample"] = row.get("phase") in ("1/4", "1/2", "3/4") or row.get("phase") in extra
    return rows


def add_contact_events(rig, profile, rows, limits, soles):
    # Include both exact LOCO boundaries and the local tangent angles between them.
    a, b = profile.steady_window
    epsilon = 1e-6
    events = {}
    def mark(name, phase):
        for shift, position in ((-epsilon, "before"), (0, "exact"), (epsilon, "after")):
            events[str(Fraction(str(phase+shift)))] = dict(name=name, position=position)
    mark("right-landing", a)
    mark("left-liftoff", b)
    for side, kind in (("right", "heel"), ("left", "toe")):
        for event in soles["sides"][side][kind]["events"]:
            ratio = abs(event["angleDegrees"]) / limits["roll"]
            if ratio < 1:
                at = a + (b-a) * (1-ratio if kind == "heel" else ratio)
                mark(f"{side}-{kind}-tangent", at)
    extra = set(events) | {str(Fraction(str((a+b)/2)))}
    for row in exact_steady(rig, profile, extra):
        row["event"] = events.get(row["phase"])
        rows.append(row)
    return rows, extra


def isolated_rows(neutral, soles, magnitude):
    frames = [neutral]
    for side, sole in soles["sides"].items():
        angles = {float(angle) for angle in np.linspace(-magnitude,magnitude,65)}
        tangent = set()
        for name in ("heel", "toe"):
            for event in sole[name]["events"]:
                angle = event["angleDegrees"]
                if abs(angle) < magnitude-1e-5:
                    tangent.add(angle)
                    angles.update((angle-1e-5,angle,angle+1e-5))
        for angle in sorted(angles):
            frames.append(dict(neutral, track="static", sample=abs(angle)==magnitude or angle in tangent,
                               phase=f"{side}-{angle:+.6f}", isolated=dict(side=side,angle=angle)))
    return frames


def control_sequence(spec, profile, pattern):
    now = Fraction(0)
    session = RollingSession(spec, profile, lambda: now)
    times = {Fraction(0), Fraction(5)}
    for i in range(1000):
        now += pattern[i % len(pattern)]
        if now >= 5:
            break
        times.add(now)
    operations = {Fraction(0):"play", Fraction(17, 25):"pause", Fraction(89, 100):"resume",
                  Fraction(14, 5):"stop"}
    times.update(operations)
    times.add(Fraction(3, 4))
    rows = []
    for now in sorted(times):
        operation = operations.get(now)
        label = operation or ("hold" if now == Fraction(3,4) else None)
        rows.append(dict(packet=session.sample(operation), label=label))
    return rows


@contextmanager
def workshop(args):
    gait = "d48" if args.d48_exact else "d36"
    candidate, rig, _, _ = load_profile("s05", args.materials, gait, allow_candidate=args.d48_exact)
    base, chart = registered_package(args.registration / "package", args.output / "package", candidate, rig)
    files = {p.name:p.read_bytes() for p in base.iterdir() if p.suffix in (".json", ".png")}
    joints = {**files, "mask-recipe.json":directed_masks(rig, chart["motionLimit"])}
    catalog = {key:dict(name=key, files=data) for key, data in (("baseline", files), ("legs", joints))}
    handler = partial(RollingWorkshop, session=RollingSession(rig.spec, candidate), catalog=catalog)
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.chrome,
                    args=["--disable-background-networking","--use-angle=metal"])
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/catalog")
                    yield page, rig, candidate
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()


def record_rasters(rows, output, d48_exact):
    neutral = decode(rows[0]["baseline"], WINDOW)
    for row in rows:
        old, new = [decode(row.pop(key), WINDOW) for key in ("baseline", "candidate")]
        counts = {}
        for size, topology in ((4, FOUR), (8, EIGHT)):
            prior = ndimage.binary_fill_holes(old, structure=topology) & ~old
            added = ndimage.binary_fill_holes(new, structure=topology) & ~new & ~prior
            count = int(added.sum())
            row[f"newClosed{size}"] = count
            if d48_exact:
                initial = ndimage.binary_fill_holes(neutral, structure=topology) & ~neutral
                x, y = 670-WINDOW[0], 1306-WINDOW[1]
                row[f"referencePointClosed{size}"] = bool(prior[y,x] and not initial[y,x])
                row[f"candidatePointClosed{size}"] = bool(
                    (ndimage.binary_fill_holes(new, structure=topology) & ~new & ~initial)[y,x])
            if count:
                box = Image.fromarray(added).getbbox()
                counts[size] = [box[i]+WINDOW[i%2] for i in range(4)]
        row["holeBounds"] = counts
        row["lostVisibleA128"] = int(np.count_nonzero(old & ~new))
        row["gainedVisibleA128"] = int(np.count_nonzero(new & ~old))
    save(output / "frames.json", rows)


def summarize(result, output, *, d48_exact=False):
    rows = result["metrics"]
    record_rasters(rows, output, d48_exact)
    for name, captures in result["samples"].items():
        for key, value in captures.items():
            (output / f"{name}-{key}.png").write_bytes(b64decode(value))
    feet = [foot for row in rows for foot in row["feet"].values()]
    supported = [foot for foot in feet if foot["state"] != "Swing"]
    swing = [foot for foot in feet if foot["state"] == "Swing"]
    metrics = ["protectedChanges", "newClosed4", "newClosed8"]
    maxima = {key:max(row[key] for row in rows) for key in metrics}
    worst = {key:{k:v for k,v in max(rows, key=lambda row:row[key]).items() if k != "feet"}
             for key in metrics if maxima[key]}
    illegal_swing = [foot for foot in swing if not foot["boundary"] and foot["raster"] <= 0]
    illegal_support = [foot for foot in supported if foot["raster"] != 0]
    transition_sets = {}
    for row in rows:
        if row.get("event"):
            tag = row["event"]
            transition_sets.setdefault(tag["name"], {})[tag["position"]] = row
    transitions = {}
    for name, triple in transition_sets.items():
        if len(triple) != 3:
            continue
        side = name.split("-")[0]
        states = [triple[position]["feet"][side] for position in ("before", "exact", "after")]
        poses = np.array([item["witnessPoints"] for item in states])
        phases = [Fraction(triple[position]["phase"]) for position in ("before", "exact", "after")]
        steps = np.diff(poses, axis=0)
        speed = steps / (np.diff([float(phase) for phase in phases])[:,None,None] * .75)
        transitions[name] = dict(states=[item["state"] for item in states],
            contactPoints=[item["point"] for item in states], anglesDegrees=[item["angle"] for item in states],
            maxPositionStepPx=float(np.linalg.norm(steps,axis=2).max()),
            velocityDeltaPxPerS=float(np.linalg.norm(speed[1]-speed[0],axis=1).max()))
    report = dict(samples=len(rows), renderer=result["renderer"], worst=worst, **maxima,
        transitions=transitions, partBindingsPreserved=all(row["bindings"] for row in rows),
        crossClockComparisons=result["crossClockComparisons"], crossClockMatches=result["crossClockMatches"],
        neutralChanged=rows[0]["changed"], maxWorldLockPx=max(f["lockErrorPx"] for f in supported),
        maxGeometricSupportErrorPx=max(abs(f["geometry"]) for f in supported),
        minimumSwingGeometryPx=min((f["geometry"] for f in swing), default=None),
        rasterBelowFloor=sum(f["raster"] < 0 or f["visibleRaster"] < 0 for f in feet),
        swingBoundaryAtFloor=sum(f["boundary"] and f["raster"] == 0 for f in swing),
        illegalSupportRaster=len(illegal_support), illegalSwingRaster=len(illegal_swing),
        rasterSupportVisibleAboveFloor=sum(f["visibleRaster"] > 0 for f in supported),
        states={side:sorted(set(row["feet"][side]["state"] for row in rows)) for side in ("right", "left")},
        resourcesReleased=not any(result["released"].values()), controls=result.get("controls", {}))
    report["passed"] = (not any(maxima.values()) and report["neutralChanged"] == 0
        and report["maxWorldLockPx"] < 1e-8 and report["maxGeometricSupportErrorPx"] < 1e-8
        and all(f["geometry"] > 0 for f in swing) and not report["rasterBelowFloor"]
        and not illegal_swing and not illegal_support and report["resourcesReleased"]
        and report["partBindingsPreserved"] and result["crossClockMatches"]
        and all(item["passed"] for item in report["controls"].values())
        and all(item["maxPositionStepPx"] < 1e-3 for item in transitions.values()))
    poses = [row["flex"] for row in rows if row.get("flex")]
    rejected = result["rejected"]
    if poses or rejected:
        full = [row for row in rows if row.get("flex")] + rejected
        adjacent = {}
        for track in ("start", "steady", "brake"):
            stage = sorted((row for row in full if row["track"] == track),
                           key=lambda row: Fraction(row["phase"]))
            adjacent[track] = max((float(np.linalg.norm(np.subtract(
                b["flex"]["knee"], a["flex"]["knee"]))) for a,b in zip(stage,stage[1:])), default=0)
        report["flex"] = dict(rendered=len(poses), rejected=len(rejected), kneeAdjacentStepPx=adjacent,
            peakFlexDegrees=max(row["flex"]["flex"] for row in full),
            peakHipTravelPx=max(float(np.linalg.norm(row["flex"]["hipOffset"])) for row in full),
            peakPelvisLiftPx=max(-row["flex"]["pelvisOffset"][1] for row in full),
            maxLengthErrorPx=max(row["flex"]["lengthError"] for row in full),
            maxEffectiveAnkleDelta=max(abs(row["effectiveAnkleDelta"]) for row in rows),
            firstRejected=rejected[0] if rejected else None)
        save(output / "joint-limits.json", rejected)
        report["passed"] &= not rejected
    if d48_exact:
        keys = ("phase", "referencePointClosed4", "candidatePointClosed4", "referencePointClosed8",
                "candidatePointClosed8", "newClosed4", "newClosed8")
        report["d48Spot"] = [{key:row[key] for key in keys} for row in rows if row["track"] == "steady"]
    save(output / "report.json", report)
    return report


def videos(output, frames, label):
    for w, h in ((186,248), (372,496)):
        name = f"{w}x{h}"
        command = ["ffmpeg","-hide_banner","-loglevel","error","-f","rawvideo","-pix_fmt","rgb24",
                   "-s",f"{2*w}x{h}","-r",str(FPS),"-i","-","-c:v","libx264","-crf","16",
                   "-pix_fmt","yuv420p","-movflags","+faststart",
                   str(output / f"S05-D36-{label}-{name}-light-dark.mp4")]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
            for frame in frames:
                with Image.open(BytesIO(b64decode(frame[name]))) as image:
                    encoder.stdin.write(image.convert("RGB").tobytes())
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError("R11 motion video encode failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("materials", "registration", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--roll", type=float)
    parser.add_argument("--swing", type=float)
    parser.add_argument("--samples", type=int, default=129)
    parser.add_argument("--isolated", action="store_true")
    parser.add_argument("--d48-exact", action="store_true")
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--right-leg-weight", type=float)
    parser.add_argument("--hip-limit", type=float)
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    args = parser.parse_args()
    profile_motion = json.loads(MOTION.read_text())
    defaults = profile_motion["defaultFootCandidate"]
    args.roll = defaults["roll"] if args.roll is None else args.roll
    args.swing = defaults["swing"] if args.swing is None else args.swing
    if not 0 < args.roll <= 4 or not 0 <= args.swing <= 4 or args.samples < 9:
        parser.error("Use roll in (0,4], swing in [0,4] and at least nine stage samples")
    if args.d48_exact and (args.isolated or args.controls or args.video or args.right_leg_weight is not None):
        parser.error("D48 is limited to the exact-phase comparison")
    if args.hip_limit is not None and (args.right_leg_weight is None or not 0 < args.hip_limit <= 10):
        parser.error("A hip limit in (0,10] requires a right-leg weight")
    if args.video and not args.controls:
        parser.error("Video requires the time-sampled control sequence")
    args.output.mkdir(mode=0o700)
    definition, soles = (json.loads(path.read_bytes()) for path in (PROFILE, SOLE))
    limits = dict(roll=args.roll, swing=args.swing)
    flex = None
    if args.right_leg_weight is not None:
        if not 0 <= args.right_leg_weight <= 1 or args.isolated:
            parser.error("Right-leg trials require weights in [0,1] and a dense D36 scan")
        flex = dict(profile_motion["rightLeg"], weight=args.right_leg_weight)
        if args.hip_limit is not None:
            flex["maxHipTravelPx"] = args.hip_limit
    with workshop(args) as (page, rig, profile):
        rows = scan_rows(rig, profile, args.samples, limits, soles, d48_exact=args.d48_exact)
        if args.isolated:
            rows = isolated_rows(rows[0], soles, args.roll)
        if flex:
            review_poses = {("steady", "11/32"), ("brake", "67/128"), ("steady", "41/128"),
                            ("steady", "31/128"), ("brake", "113/128")}
            for row in rows:
                if (row["track"], row.get("phase")) in review_poses:
                    row["sample"] = True
        controls = {label:control_sequence(rig.spec, profile, pattern) for label, pattern in
                    (("30Hz",(Fraction(1,30),)), ("60Hz",(Fraction(1,60),)),
                     ("uneven",(Fraction(1,97), Fraction(3,71), Fraction(2,61))))} if args.controls else {}
        result = page.evaluate((HERE / "r11-foot-witness.mjs").read_text(),
                               dict(rows=rows, definition=definition, profile=soles, limits=limits, box=WINDOW,
                                    controls=controls, video=args.video, flexPolicy=flex))
        if args.video:
            videos(args.output, result["video"], "R11-flex" if flex else "R11")
        report = summarize(result, args.output, d48_exact=args.d48_exact)
    print(json.dumps(report))
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
