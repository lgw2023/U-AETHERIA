"""Bind normalized review motion to a Recipe without changing its capability claims."""

import base64
import json
from pathlib import Path

from .compiler import compile_recipe
from .io import digest, json_bytes, read_json
from .recipe import check_numbers, require, validate

WEB = Path(__file__).resolve().parents[1] / "web"
KINDS = ("head", "breath", "gaze", "blink")


def template(recipe):
    """Only infer an unambiguous bilateral one-parameter probe, never a name."""
    validate(recipe)
    channels = {}
    for kind in KINDS:
        matches = [
            a["probe"]
            for a in recipe["actions"].values()
            if a["kind"] == kind
            and a.get("side", "both") == "both"
            and len(a["probe"]) == 1
        ]
        if len(matches) == 1:
            name, value = next(iter(matches[0].items()))
            if value:
                channels[kind] = {
                    "parameter": name,
                    "direction": 1 if value > 0 else -1,
                }
    names = [binding["parameter"] for binding in channels.values()]
    channels = {k: v for k, v in channels.items() if names.count(v["parameter"]) == 1}
    return dict(
        version=1,
        recipe_sha256=digest(json_bytes(recipe)),
        channels=channels,
        shared_coverage=False,
    )


def checked_range(recipe, report, kind, name):
    """Probes for head and blink certify only the tested side of neutral."""
    low = high = 0
    for key, action in recipe["actions"].items():
        if (
            action["kind"] != kind
            or action.get("side", "both") != "both"
            or set(action["probe"]) != {name}
            or not report["actions"][key]["continuous_motion_passed"]
        ):
            continue
        if kind in ("gaze", "breath"):
            return recipe["parameters"][name]["range"]
        value = action["probe"][name]
        low, high = min(low, value), max(high, value)
    return [low, high]


def bind(recipe, report, profile):
    require(
        isinstance(profile, dict)
        and set(profile) == {"version", "recipe_sha256", "channels", "shared_coverage"},
        "invalid motion profile",
    )
    check_numbers(profile)
    require(
        type(profile["version"]) is int and profile["version"] == 1,
        "invalid motion version",
    )
    require(
        profile["recipe_sha256"] == digest(json_bytes(recipe)),
        "motion profile for another recipe",
    )
    require(type(profile["shared_coverage"]) is bool, "invalid coverage flag")
    if profile["shared_coverage"]:
        require(
            all(p["ownership"] != "hidden" for p in recipe["parts"]),
            "overlapping layers need source-over",
        )
    channels = profile["channels"]
    require(
        isinstance(channels, dict) and set(channels) <= set(KINDS), "unknown channel"
    )
    bindings, used = {}, set()
    for kind, entry in channels.items():
        require(
            isinstance(entry, dict) and set(entry) == {"parameter", "direction"},
            "invalid channel",
        )
        name, sign = entry["parameter"], entry["direction"]
        require(
            type(name) is str and name in recipe["parameters"] and name not in used,
            "invalid or repeated target",
        )
        require(type(sign) is int and sign in (-1, 1), "invalid direction")
        used.add(name)
        lo, hi = recipe["parameters"][name]["range"]
        require(lo < 0 or hi > 0, "empty parameter range")
        if kind == "blink":
            require((hi if sign == 1 else -lo) > 0, "blink has no travel")
        bounds = checked_range(recipe, report, kind, name)
        bindings[kind] = dict(
            parameter=name, direction=sign, limits=[lo, hi], checked=bounds
        )
    return bindings


def data_url(mime, raw):
    return "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")


def prepare(path, profile):
    recipe = read_json(path.read_bytes())
    files = compile_recipe(recipe, path.parent)
    report = read_json(files["report.json"])
    config = (
        template(recipe) if profile == "auto" else read_json(Path(profile).read_bytes())
    )
    bindings = bind(recipe, report, config)
    geometry = read_json(files["geometry.json"])
    textures = {
        p["id"]: data_url("image/png", files[p["texture"]]) for p in geometry["parts"]
    }
    # No source inventory, provenance, or reference PNG in the offline review.
    runtime = {
        key: recipe[key] for key in ("canvas", "joints", "anchors", "parameters")
    }
    return dict(
        id=recipe["package_id"],
        recipe=runtime,
        geometry=geometry,
        textures=textures,
        sharedCoverage=config["shared_coverage"],
        bindings=bindings,
        manifest=digest(files["manifest.json"]),
        recipeHash=config["recipe_sha256"],
    )


def compare(pairs, out):
    require(
        not out.resolve().is_relative_to(WEB.parent),
        "choose a fresh file outside Studio",
    )
    require(1 <= len(pairs) <= 4, "compare one to four models at once")
    models = [prepare(Path(path), profile) for path, profile in pairs]
    mesh = data_url("text/javascript", (WEB / "mesh.mjs").read_bytes())
    html = (WEB / "motion-review.html").read_text()
    html = html.replace("@mesh@", mesh)
    for module in ("pose-runtime", "webgl-adapter", "shared-motion", "attention", "motion-audit"):
        src = (WEB / (module + ".mjs")).read_text().replace("./mesh.mjs", mesh)
        html = html.replace(
            "@" + module + "@", data_url("text/javascript", src.encode())
        )
    encoded = json.dumps(
        models, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    with out.open("x", encoding="utf-8") as output:
        output.write(html.replace("@models@", encoded))
    return [
        {k: m[k] for k in ("id", "recipeHash", "manifest", "bindings")} for m in models
    ]
