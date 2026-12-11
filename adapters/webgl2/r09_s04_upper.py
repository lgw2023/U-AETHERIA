"""Measure S04's independently registered left sleeve over the frozen D36 walk."""
import argparse
import json
from pathlib import Path

from r05_live import DEFAULT_CHROME, HERE, PlanSession, control_rows, load_profile, package, save
from r07_near_arm import ArmWorkshop, measure, stage_rows, summarize

WINDOW = (463, 880, 643, 1152)
DETAIL = (467, 891, 633, 1147)


class S04Workshop(ArmWorkshop):
    def do_GET(self):
        if self.local() and self.path == "/package/legs/r09-s04-upper.mjs":
            self.send_data((HERE / "r09-s04-upper.mjs").read_bytes(), "text/javascript")
        else:
            super().do_GET()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--registration", type=Path)
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    parser.add_argument("--samples", type=int, default=257)
    args = parser.parse_args()
    if args.samples < 5 or (args.samples - 1) % 4:
        parser.error("--samples must include neutral and quarter phase")
    args.output.mkdir(mode=0o700)
    profile, rig, _, _ = load_profile("s04", args.materials, "d36")
    package_dir = args.registration / "package" if args.registration else args.output / "package"
    chart = (json.loads((package_dir / "chart.json").read_text()) if args.registration else
             package(rig, profile, args.materials, package_dir))
    rows = stage_rows(rig.spec, profile, args.samples)
    for row in rows:
        if row["track"] in ("start", "brake") and row["phase"] in ("1/4", "3/4"):
            row["sample"] = row["track"] + "-" + row["phase"][0]
    sequence = control_rows(rig.spec, profile)
    controls = {key: sequence["rows"][idx] for key, idx in sequence["labels"].items()}
    contacts = {side: rig.contact[key]["source_xy_px"] for key, side in (("R", "right"), ("L", "left"))}
    report = measure(args.chrome, package_dir, PlanSession(rig.spec, profile), rows, controls, contacts,
                     registered_upper=bool(args.registration), workshop=S04Workshop, box=WINDOW, detail_box=DETAIL)
    engineering = summarize(report, chart, rig.scene.expected, args.output, box=WINDOW)
    report = json.loads((args.output / "report.json").read_text())
    coverage = report["coverage"]["bothA128"] == 0 and all(
        row["maxLocalHoles4"] == row["maxLocalHoles8"] == 0 for row in report["stages"].values())
    report.update(status="registered-gpu-witness" if args.registration else "diagnostic-only",
                  sourceCoveragePassed=bool(args.registration and coverage))
    save(args.output / "report.json", report)
    if not engineering or (args.registration and not coverage):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
