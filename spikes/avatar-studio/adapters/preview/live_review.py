"""Bundle trusted models with their matching sampled calibrations for local input."""
import argparse
import hashlib
import json
from pathlib import Path

from player import WEB, module
from safety_review import load_models


def settings(report, item, research):
    if (report["version"] != 2 or report["inputHash"] != item["inputHash"]
            or report["model"] != item["model"]["id"] or report["research"] is not research
            or report["status"] not in ("sampled-clean", "neutral")):
        raise ValueError("expected matching clean calibration or neutral model")
    selection = report["selection"]
    plan = report["plan"] if selection == "restored" else None
    if (selection == "restored" and not plan) or (report["status"] == "neutral") != (selection == "none"):
        raise ValueError("inconsistent calibration")
    return dict(research=research, axes=report["fit"]["axes"], plan=plan,
                selection=selection, availability=report["availability"])


def intersect(left, right):
    """Combine sampled bounds from the same rig. Live frame checks still apply."""
    for key in ("research", "selection", "availability"):
        if left[key] != right[key]:
            raise ValueError("incompatible live modes")
    axes = []
    for a, b in zip(left["axes"], right["axes"], strict=True):
        if any(a[k] != b[k] for k in ("control", "parameter", "sign", "extent")):
            raise ValueError("incompatible calibration directions")
        if not all(0 < x["cap"] <= x["single"] <= x["extent"] for x in (a, b)):
            raise ValueError("invalid sampled range")
        axes.append(dict(a, single=min(a["single"], b["single"]), cap=min(a["cap"], b["cap"])))

    # The cap affects only the inner mesh on restored rigs. The outer
    # rotation still follows the entire request, including at both extrema.
    plan = left["plan"]
    if plan:
        def slopes(items):
            return [[a["sign"], a["cap"] / a["extent"]] for a in items if a["control"] == "head"]

        for mode in (left, right):
            if mode["plan"] != dict(plan, slopes=slopes(mode["axes"])):
                raise ValueError("incompatible tilt geometry or slope")
        plan = dict(plan, slopes=slopes(axes))
    return dict(left, axes=axes, plan=plan)


def build(exports, profiles, calibration, eyes, output, additional=()):
    items = load_models(exports, profiles)
    script = module(WEB / "safety-review.mjs")
    for i, item in enumerate(items):
        digest = hashlib.sha256(script.encode())
        digest.update(json.dumps(item, sort_keys=True, allow_nan=False).encode())
        item["inputHash"] = digest.hexdigest()
        item["modes"] = {}
        for mode in ("checked", "research"):
            def read(directory):
                path = directory / f"{i}-{mode}.json"
                return settings(json.loads(path.read_text()), item, mode == "research")

            combined = read(calibration)
            for directory in additional:
                combined = intersect(combined, read(directory))
            item["modes"][mode] = combined
        item["eye"] = eyes.pop(item["model"]["id"], None)
    if eyes:
        raise ValueError("unknown eye model")
    data = json.dumps(items, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    html = (WEB / "live-review.html").read_text()
    with output.open("x", encoding="utf-8") as handle:
        handle.write(html.replace("@code@", module(WEB / "live-review.mjs")).replace("@items@", data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exports", type=Path, nargs="+")
    parser.add_argument("--profiles", type=Path, required=True)
    parser.add_argument("--calibration", type=Path, required=True, action="append")
    parser.add_argument("--eyes", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.exports, json.loads(args.profiles.read_text()), args.calibration[0],
          json.loads(args.eyes.read_text()) if args.eyes else {}, args.out, args.calibration[1:])
