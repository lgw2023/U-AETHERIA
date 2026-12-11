"""Test the frozen boot geometry and one-side articulation through WebGL2."""
import argparse
from base64 import b64decode, b64encode
from functools import partial
from hashlib import sha256
from http.server import HTTPServer
import json
from pathlib import Path
from threading import Thread

import numpy as np
from loco2.assets import ROOT
from PIL import Image
from scipy import ndimage

from r05_live import DEFAULT_CHROME, HERE, PlanSession, load_profile, save, sync_playwright
from r07_near_arm import FOUR, EIGHT, decode, stage_rows
from r08_s05_upper import UpperWorkshop
from r10_d48 import registered_package
from s05_mask_recipe import build_mask_recipe

PROFILE = HERE.parent / "loco/profiles/s05-r10-joints.json"
WINDOW = (420, 1065, 755, 1360)
TRIALS = (("right", "ankle", 2), ("right", "ankle", 4), ("left", "ankle", 2),
          ("left", "ankle", 4), ("right", "ik", 0))


class JointWorkshop(UpperWorkshop):
    def do_GET(self):
        if self.local():
            if self.path == "/leg-joints.mjs":
                self.send_data((HERE.parents[1] / "web/leg-joints.mjs").read_bytes(), "text/javascript")
                return
            name = self.path.rsplit("/", 1)[-1]
            if self.path == f"/package/baseline/{name}" and name in {
                "r05-live.mjs", "row-rig.mjs", "r07-near-arm.mjs", "r08-s05-upper.mjs"
            } or self.path == f"/package/legs/{name}" and name in {"joint-rig.mjs", "joint-mask-pose.mjs"}:
                self.send_data((HERE / name).read_bytes(), "text/javascript")
                return
        super().do_GET()


def contour_for(rig, evaluator, side, definition):
    x, y, _, _ = rig.verify.LOWER
    alpha = evaluator.raw_boots(rig.neutral_stack, side)
    rows, columns = np.where(alpha >= 128)
    sole = {}
    for ox, oy in zip(columns, rows, strict=True):
        px, py = int(ox) + x, int(oy) + y
        sole[px] = max(py, sole.get(px, 0))
    assert max(sole.values()) == definition["contact"]["y"]
    return sorted(sole.items())


def report_trial(result, path):
    metrics = result["metrics"]
    first = None
    max_holes = {4: 0, 8: 0}
    accepted = [row for row in metrics if "error" not in row]
    failed_solve = [dict(track=row["track"], phase=row["phase"], error=row["error"], answer=row["answer"])
                    for row in metrics if "error" in row]
    for row in accepted:
        fixed, joint = [decode(row.pop(key), WINDOW) for key in ("fixed", "joint")]
        for size, topology in ((4, FOUR), (8, EIGHT)):
            old = ndimage.binary_fill_holes(fixed, structure=topology) & ~fixed
            new = ndimage.binary_fill_holes(joint, structure=topology) & ~joint & ~old
            count = int(new.sum())
            max_holes[size] = max(max_holes[size], count)
            row[f"newClosed{size}"] = count
            if count and first is None:
                name = f"{row['track']}-{row['phase'].replace('/', '_')}"
                Image.fromarray(new).save(path / f"{name}-first-closed-{size}.png")
                first = {**row, "connectivity":size, "localBox":Image.fromarray(new).getbbox()}
    for name, samples in result.pop("samples").items():
        for label, encoded in samples.items():
            (path / f"{name}-{label}.png").write_bytes(b64decode(encoded))
    successful_ik = [row["pose"] for row in accepted if row["pose"]]
    swing = [row for row in accepted if row["contact"] == "swing"]
    neutral = next(row for row in accepted if row["track"] == "neutral")
    roll = {entry["state"]: min(row["clearance"] for row in entry["sweep"]) for entry in result["contacts"]}
    report = dict(samples=len(metrics), rendered=len(accepted), firstSolverFailures=failed_solve[:5],
                  solverFailures=len(failed_solve), neutralChanged=neutral["changed"],
                  maxFrozenChanges=max(row["protectedChanges"] for row in accepted), firstNewClosure=first,
                  maxNewClosed4=max_holes[4], maxNewClosed8=max_holes[8],
                  actualRotationDegrees=[min(row["angle"] for row in accepted), max(row["angle"] for row in accepted)],
                  minGeometricClearancePx=min(row["geometricClearance"] for row in swing),
                  minRasterClearancePx=min(row["rasterClearance"] for row in swing if row["rasterClearance"] is not None),
                  rasterSwingOffGround=sum(row["rasterClearance"] is not None and row["rasterClearance"] > 0 for row in swing),
                  swingSamples=len(swing), worstRollClearancePx=roll,
                  maxSupportErrorPx=max(row["supportError"] or 0 for row in accepted),
                  maxHipTravelPx=max((np.linalg.norm(row["hipOffset"]) for row in successful_ik), default=0),
                  maxPelvisLiftPx=max((-row["pelvisOffset"][1] for row in successful_ik), default=0),
                  maxKneeFlexDegrees=max((row["flex"] for row in successful_ik), default=0),
                  maxLengthErrorPx=max((row["lengthError"] for row in successful_ik), default=0),
                  mainMaskLayers=sorted(set().union(*(row["visibleIncrements"] for row in accepted))),
                  resourcesReleased=not any(result["released"].values()), renderer=result["renderer"])
    report["worstPoses"] = {key: {name: peak[name] for name in
        ("track", "phase", "protectedBounds", "protectedChanges", "newClosed4", "newClosed8", "pose")}
        for key in ("protectedChanges", "newClosed4", "newClosed8")
        if (peak := max(accepted, key=lambda row: row[key]))[key]}
    for mode in ("start", "steady", "brake"):
        if successful_ik:
            stage = [row for row in accepted if row["track"] == mode and row["pose"]]
            report.setdefault("kneeAdjacentStepPx", {})[mode] = max((float(np.linalg.norm(
                np.subtract(b["pose"]["knee"], a["pose"]["knee"]))) for a, b in zip(stage, stage[1:])), default=0)
    report["passed"] = (not failed_solve and not max_holes[4] and not max_holes[8] and not report["neutralChanged"]
                         and not report["maxFrozenChanges"] and report["maxSupportErrorPx"] < 1e-8
                         and report["minGeometricClearancePx"] >= -1e-8 and report["minRasterClearancePx"] >= 0)
    save(path / "frames.json", metrics)
    save(path / "real-contact-roll.json", result["contacts"])
    save(path / "report.json", report)
    return report


def run_gait(args, playwright, gait, definition):
    root = args.output / gait
    root.mkdir(mode=0o700)
    candidate, rig, evaluator, _ = load_profile("s05", args.materials, gait, allow_candidate=True)
    base, chart = registered_package(args.registration / "package", root / "package", candidate, rig)
    history = []
    for relative, digest in definition["sources"].items():
        if sha256((ROOT / relative).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen joint input mismatch: {relative}")
    for row in json.loads((rig.root / "baseline/C01-geometry.json").read_bytes())["continuous"]:
        if "-angle-scan_" in row["id"]:
            history.append({key:row[key] for key in ("id", "geometry_pass", "angles_clockwise_degrees")})
    save(root / "historical-C01-ankle.json", history)
    files = {p.name:p.read_bytes() for p in base.iterdir() if p.suffix in (".json",".png")}
    recipe, alpha = build_mask_recipe(rig, chart["motionLimit"], joints=True)
    joints = {**files, "mask-recipe.json":json.dumps(dict(recipe=recipe,
                      alpha={key:b64encode(value).decode() for key,value in alpha.items()})).encode()}
    catalog = {"legs":{"name":"S05 joint experiment","files":joints},
               "baseline":{"name":"S05 row baseline","files":files}}
    session = PlanSession(rig.spec, candidate)
    handler = partial(JointWorkshop, session=session, catalog=catalog)
    rows = [row for row in stage_rows(rig.spec, candidate, args.samples, swing_phases=True) if row["track"] != "sweep"]
    for row in rows:
        row["sample"] = row.get("phase") in ("1/4", "5/8", "3/4", "7/8")
    witness = (HERE / "r10-joint-witness.mjs").read_text()
    results = {}
    with HTTPServer(("127.0.0.1", 0), handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            browser = playwright.chromium.launch(executable_path=args.chrome,
                args=["--disable-background-networking","--use-angle=metal"])
            try:
                for side, mode, angle in TRIALS:
                    if gait == "d48" and (side, mode) != ("right", "ankle"):
                        continue
                    label = f"{side}-{mode}-{angle}"
                    output = root / label
                    output.mkdir(mode=0o700)
                    page = browser.new_page()
                    try:
                        page.goto(f"http://127.0.0.1:{server.server_port}/catalog")
                        parameters = dict(rows=rows, definition=definition,
                            experiment=dict(side=side, mode=mode, degrees=angle), box=WINDOW,
                            contour=contour_for(rig, evaluator, side[0].upper(), definition["sides"][side]))
                        result = page.evaluate(witness, parameters)
                        results[label] = report_trial(result, output)
                        failures = results[label]["worstPoses"].values()
                        phases = {(item["track"], item["phase"]) for item in failures}
                        if first := results[label]["firstNewClosure"]:
                            phases.add((first["track"], first["phase"]))
                        if phases:
                            selected = [{**row, "sample": True} for row in rows
                                        if (row["track"],row.get("phase")) in phases]
                            evidence = page.evaluate(witness, {**parameters, "rows":selected})
                            for name, captures in evidence["samples"].items():
                                for variant, encoded in captures.items():
                                    (output / f"failure-{name}-{variant}.png").write_bytes(b64decode(encoded))
                    finally:
                        page.close()
                    print(gait, label, results[label], flush=True)
            finally:
                browser.close()
        finally:
            server.shutdown()
            worker.join()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("materials","registration","output"):
        parser.add_argument(name,type=Path)
    parser.add_argument("--chrome",default=DEFAULT_CHROME)
    parser.add_argument("--samples",type=int,default=65)
    parser.add_argument("--gait",choices=("d36","d48"),action="append")
    args = parser.parse_args()
    if args.samples < 9 or (args.samples-1) % 8:
        parser.error("--samples must include eighth phases")
    args.output.mkdir(mode=0o700)
    definition = json.loads(PROFILE.read_bytes())
    with sync_playwright() as playwright:
        results = {gait:run_gait(args,playwright,gait,definition) for gait in args.gait or ("d36","d48")}
    save(args.output / "summary.json", results)


if __name__ == "__main__":
    main()
