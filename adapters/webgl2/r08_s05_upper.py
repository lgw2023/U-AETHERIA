"""Exercise registered S05 upper material over the R07 dense WebGL2 witness."""

import argparse
from functools import partial
from http.server import HTTPServer
import json
from pathlib import Path

from r05_live import DEFAULT_CHROME, HERE, PlanSession, control_rows, load_profile, save
from r07_near_arm import ArmWorkshop, measure, stage_rows, summarize


class UpperWorkshop(ArmWorkshop):
    def do_GET(self):
        if self.local() and self.path == "/package/legs/r08-s05-upper.mjs":
            self.send_data((HERE / "r08-s05-upper.mjs").read_bytes(), "text/javascript")
        else:
            super().do_GET()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("materials", type=Path)
    parser.add_argument("registration", type=Path)
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--chrome", default=DEFAULT_CHROME)
    parser.add_argument("--samples", type=int, default=257)
    parser.add_argument("--arm-scale", choices=(1, 1.25), type=float, default=1)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    if args.output is None and not args.serve:
        parser.error("output is required for the GPU witness")
    if args.samples < 5 or (args.samples - 1) % 4:
        parser.error("--samples must include neutral and quarter phase")
    package = args.registration / "package"
    chart = json.loads((package / "chart.json").read_text())
    profile, rig, _, _ = load_profile("s05", args.materials, "d36")
    if args.serve:
        files = {path.name: path.read_bytes() for path in package.iterdir() if path.suffix in (".json", ".png")}
        catalog = {"legs": {"name": "S05 R08", "files": files}}
        handler = partial(UpperWorkshop, session=PlanSession(rig.spec, profile), catalog=catalog)
        with HTTPServer(("127.0.0.1", 0), handler) as server:
            print(f"http://127.0.0.1:{server.server_port}/live", flush=True)
            server.serve_forever()
        return

    args.output.mkdir(mode=0o700)
    rows = stage_rows(rig.spec, profile, args.samples)
    for row in rows:
        if row["track"] in ("start", "brake") and row["phase"] in ("1/4", "3/4"):
            row["sample"] = row["track"] + "-" + row["phase"][0]
        if row["track"] == "steady" and row["phase"] in ("31/64", "1"):
            row["sample"] = "steady-negative" if row["phase"] == "31/64" else "steady-positive"
    sequence = control_rows(rig.spec, profile)
    controls = {key: sequence["rows"][idx] for key, idx in sequence["labels"].items()}
    contacts = {side: rig.contact[key]["source_xy_px"] for key, side in (("R", "right"), ("L", "left"))}
    report = measure(args.chrome, package, PlanSession(rig.spec, profile), rows, controls, contacts,
                     registered_upper=True, workshop=UpperWorkshop, arm_scale=args.arm_scale)
    engineering = summarize(report, chart, rig.scene.expected, args.output)
    report = json.loads((args.output / "report.json").read_text())
    coverage = report["coverage"]["bothA128"] == 0 and all(
        row["maxLocalHoles4"] == row["maxLocalHoles8"] == 0 for row in report["stages"].values())
    report.update(status="registered-gpu-witness", sourceCoveragePassed=coverage, armScale=args.arm_scale)
    save(args.output / "report.json", report)
    if not (engineering and coverage):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
