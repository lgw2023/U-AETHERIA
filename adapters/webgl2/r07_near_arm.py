"""Measure S05's articulated-sleeve disocclusion using the frozen D36 WebGL2 package."""
import argparse
from base64 import b64decode
from fractions import Fraction as F
from functools import partial
from hashlib import sha256
from http.server import HTTPServer
from pathlib import Path
from threading import Thread

import numpy as np
from PIL import Image
from scipy import ndimage

from r04_leg_chain import premultiply
from r05_live import (DEFAULT_CHROME, HERE, MODES, Cycle, LiveWorkshop, PlanSession, Stage,
                      StaggeredPlan, control_rows, load_profile, package, packet, save, sync_playwright)

WINDOW = (453, 877, 625, 1148)
FOUR = ndimage.generate_binary_structure(2, 1)
EIGHT = ndimage.generate_binary_structure(2, 2)
COVERAGE_THRESHOLD = 128


class ArmWorkshop(LiveWorkshop):
    def do_GET(self):
        if self.local() and self.path == "/package/legs/r07-near-arm.mjs":
            self.send_data((HERE / "r07-near-arm.mjs").read_bytes(), "text/javascript")
        else:
            super().do_GET()


def stage_rows(spec, profile, samples, *, swing_phases=False):
    plan = StaggeredPlan(spec, profile, Stage((0, 0), 1241))
    stationary = packet(plan.snapshot(), 1, plan.scale)
    rows = [dict(packet=stationary, track="neutral", amount=0, sample="neutral")]
    for idx in range(samples):
        amount = 2 * idx / (samples - 1) - 1
        row = dict(packet=stationary, track="sweep", amount=amount)
        if idx in (0, samples - 1):
            row["sample"] = "sweep-negative" if idx == 0 else "sweep-positive"
        rows.append(row)

    for mode in MODES:
        stride = profile.stride_px if mode == "steady" else profile.transition_stride_px
        rate = profile.speed("low")
        plan.cycle = Cycle(1, mode, F(0), F(0), stride, rate, rate)
        for idx in range(samples):
            phase = F(idx, samples - 1)
            plan.active_s = plan.cycle.time_at_phase(phase)
            plan.now = F(len(rows), 120)
            pose = plan.snapshot()
            row = dict(packet=packet(pose, 1, plan.scale), track=mode, phase=str(phase))
            if swing_phases:
                for target, foot in zip(row["packet"]["feet"], pose.feet, strict=True):
                    target["swingPhase"] = foot.swing_phase
            if mode == "steady" and phase in (F(1, 4), F(3, 4)):
                row["sample"] = "steady-" + str(phase.numerator)
            rows.append(row)
    return rows


def measure(chrome, package_dir, session, rows, controls, contacts, *, registered_upper=False,
            workshop=ArmWorkshop, arm_scale=1, box=WINDOW, detail_box=None, video_rows=()):
    files = {p.name: p.read_bytes() for p in package_dir.iterdir() if p.suffix in (".json", ".png")}
    handler = partial(workshop, session=session, catalog={"legs": {"name": "S05 R07 probe", "files": files}})
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=chrome,
                    args=["--disable-background-networking", "--use-angle=metal"])
                try:
                    page = browser.new_page()
                    page.goto(f"http://127.0.0.1:{server.server_port}/catalog")
                    return page.evaluate((HERE / "r07-near-arm-witness.mjs").read_text(),
                                         dict(rows=rows, box=box, controls=controls, contacts=contacts,
                                              side=session.plan.reach.facing, detailBox=detail_box,
                                              scale=session.plan.scale, movementAnchor=session.plan.source_anchor,
                                              registeredUpper=registered_upper, armScale=arm_scale,
                                              videoRows=video_rows))
                finally:
                    browser.close()
        finally:
            server.shutdown()
            worker.join()


def decode(mask, box):
    left, top, right, bottom = box
    height, width = bottom - top, right - left
    return np.unpackbits(np.frombuffer(b64decode(mask), np.uint8), bitorder="little",
                         count=height * width).reshape(height, width).astype(bool)


def summarize(report, chart, frozen_rgba, output, box=WINDOW):
    rows = report.pop("rows")
    regions, masks = {}, {}
    for track in dict.fromkeys(row["track"] for row in rows):
        selected = [row for row in rows if row["track"] == track]
        union = np.zeros(decode(selected[0]["fixed"], box).shape, dtype=bool)
        for row in selected:
            fixed, probe = (decode(row.pop(key), box) for key in ("fixed", "articulated"))
            lost = fixed & ~probe
            union |= lost
            row["lostA128"] = int(np.count_nonzero(lost))
            row["gainedA128"] = int(np.count_nonzero(probe & ~fixed))
            for number, connectivity in ((4, FOUR), (8, EIGHT)):
                before = ndimage.binary_fill_holes(fixed, structure=connectivity) & ~fixed
                after = ndimage.binary_fill_holes(probe, structure=connectivity) & ~probe
                row[f"localHoles{number}"] = int(np.count_nonzero(after & ~before))
                row[f"localComponentsDelta{number}"] = int(ndimage.label(probe, connectivity)[1] -
                                                            ndimage.label(fixed, connectivity)[1])
        Image.fromarray(union).save(output / f"{track}-unsupported.png")
        masks[track] = union
        union_box = Image.fromarray(union).getbbox()
        regions[track] = dict(samples=len(selected), unionA128=int(np.count_nonzero(union)),
            bounds=([v + box[i % 2] for i, v in enumerate(union_box)] if union_box else None),
            tipX=[min(row["tipOffset"][0] for row in selected), max(row["tipOffset"][0] for row in selected)],
            maxLostA128=max(row["lostA128"] for row in selected),
            maxGainedA128=max(row["gainedA128"] for row in selected),
            maxLocalHoles4=max(row["localHoles4"] for row in selected),
            maxLocalHoles8=max(row["localHoles8"] for row in selected),
            maxLocalComponentsDelta4=max(abs(row["localComponentsDelta4"]) for row in selected),
            maxLocalComponentsDelta8=max(abs(row["localComponentsDelta8"]) for row in selected),
            minTriangleAreaRatio=min(row["minArea"] for row in selected),
            maxSupportErrorPx=max(row["supportError"] for row in selected),
            supportWitnesses=sum(row["supportSamples"] for row in selected),
            maxSamePhaseProduct=max(row["phaseProduct"] for row in selected),
            maxAdjacentTipStepPx=max((float(np.linalg.norm(np.subtract(after["tipOffset"], before["tipOffset"])))
                                      for before, after in zip(selected, selected[1:])), default=0),
            protectedPixelChanges=max(row["protection"] for row in selected),
            shoulderAttachmentDisplaced=any(row["shoulderMoved"] for row in selected))
    gait_union = np.logical_or.reduce([masks[mode] for mode in MODES])
    Image.fromarray(gait_union).save(output / "walking-unsupported.png")
    sweep_union = masks["sweep"]
    report["coverage"] = dict(walkingA128=int(np.count_nonzero(gait_union)),
                              bothA128=int(np.count_nonzero(gait_union | sweep_union)),
                              walkingOnlyA128=int(np.count_nonzero(gait_union & ~sweep_union)))
    report["displayDifferences"] = {row["sample"]: row["displayChanged"] for row in rows if row.get("sample")}
    for name, png in report.pop("samples").items():
        (output / f"{name}.png").write_bytes(b64decode(png))
    save(output / "frames.json", rows)
    control = report["control"]
    expected_sha256 = sha256(premultiply(frozen_rgba)[::-1].tobytes()).hexdigest()
    engineering_pass = (
        all(region["protectedPixelChanges"] == 0 and region["minTriangleAreaRatio"] > .01 and
            not region["shoulderAttachmentDisplaced"] and region["maxSupportErrorPx"] < 1e-9 and
            region["maxSamePhaseProduct"] < 1e-9 for region in regions.values()) and
        report["stopChanges"] == 0 and control["idle"]["neutral"] and control["final"]["neutral"] and
        control["stale"] == "stale" and control["hold"]["samePose"] and control["resume"]["samePose"] and
        control["hold"]["uploadBytes"] == 0 and control["hold"]["meshUploads"] == 0 and
        all(count == 0 for count in report["released"].values()) and
        report["neutralSha256"] == expected_sha256 and report["stage"]["a128"] == 0 and
        report["stage"]["maxChannelDelta"] <= 1
    )
    binding = next(part for part in chart["parts"] if part["id"] == "Fixed-Near-Sleeve-Hand")
    report.update(status="diagnostic-only", profile=chart["profile"], crop=box, threshold=COVERAGE_THRESHOLD,
                  inputSleeveSha256=binding["original_rgba8_sha256"], stages=regions,
                  engineeringPass=engineering_pass, sourceCoveragePassed=False, frozenNeutralSha256=expected_sha256,
                  alternatingBaselinePoseP95Ms=float(np.percentile([row["baselinePoseMs"] for row in rows], 95)),
                  poseP95Ms=float(np.percentile([row["poseMs"] for row in rows], 95)))
    save(output / "report.json", report)
    print(dict(engineeringPass=engineering_pass, stages=regions, stopChanges=report["stopChanges"],
               released=report["released"]))
    return engineering_pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    parser.add_argument("--samples", type=int, default=257)
    args = parser.parse_args()
    if args.samples < 5 or (args.samples - 1) % 4:
        parser.error("--samples must include neutral and quarter phase")
    args.output.mkdir(mode=0o700)
    profile, rig, _, _ = load_profile("s05", args.materials, "d36")
    chart = package(rig, profile, args.materials, args.output / "package")
    rows = stage_rows(rig.spec, profile, args.samples)
    sequence = control_rows(rig.spec, profile)
    controls = {key: sequence["rows"][idx] for key, idx in sequence["labels"].items()}
    contacts = {name: rig.contact[key]["source_xy_px"] for key, name in (("R", "right"), ("L", "left"))}
    report = measure(args.chrome, args.output / "package", PlanSession(rig.spec, profile), rows, controls, contacts)
    if not summarize(report, chart, rig.scene.expected, args.output):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
