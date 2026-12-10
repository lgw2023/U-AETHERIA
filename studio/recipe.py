"""Recipe v1 structural and cross-reference checks."""
from collections import defaultdict
from functools import lru_cache
from math import isfinite
from pathlib import Path

from jsonschema import Draft202012Validator

from .io import read_json, relative

MIN_SCALE = 1e-4


@lru_cache
def validator():
    schema = Path(__file__).resolve().parents[1] / "schema/recipe-v1.json"
    return Draft202012Validator(read_json(schema.read_bytes()))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_numbers(value):
    if isinstance(value, dict):
        for item in value.values():
            check_numbers(item)
    elif isinstance(value, list):
        for item in value:
            check_numbers(item)
    elif type(value) is float:
        require(isfinite(value), "non-finite recipe number")


def joint_order(joints):
    order = []
    visiting = set()
    done = set()

    def visit(name):
        require(name in joints, f"nonexistent joint: {name}")
        require(name not in visiting, f"joint parent cycle: {name}")
        if name in done:
            return
        visiting.add(name)
        parent = joints[name]["parent"]
        if parent is not None:
            visit(parent)
        visiting.remove(name)
        done.add(name)
        order.append(name)

    for name in sorted(joints):
        visit(name)
    return order


def validate_scale_envelope(recipe):
    """Each local scale is affine in independent parameters, so its minimum occurs at a box corner."""
    changes = defaultdict(float)
    for param in recipe["parameters"].values():
        low, high = param["range"]
        for effect in param["effects"]:
            if effect["channel"] in ("scale_x", "scale_y"):
                gain = effect["gain"]
                changes[effect["target"], effect["channel"]] += min(gain * low, gain * high)
    for (target, channel), change in changes.items():
        require(1 + change >= MIN_SCALE, f"singular or folded parameter envelope: {target}/{channel}")


def validate(recipe):
    check_numbers(recipe)
    errors = list(validator().iter_errors(recipe))
    if errors:
        error = errors[0]
        raise ValueError(f"recipe {error.json_path}: {error.message}")
    width, height = recipe["canvas"]["size"]
    require(0 < width <= 8192 and 0 < height <= 8192 and width * height <= 16_777_216,
            "canvas exceeds limits")
    sources = recipe["sources"]
    for name, source in sources.items():
        relative(source["file"])
        require(("member" in source) == ("member_sha256" in source),
                f"incomplete ZIP member identity: {name}")
        if "member" in source:
            relative(source["member"])
        if "layer" in source:
            require("offset" in source, f"missing PSD layer registration: {name}")
    for field in ("reference", "transparent_rgb"):
        require(field not in recipe or recipe[field] in sources, f"unknown {field} source")
    anchors = recipe["anchors"]
    for name, anchor in anchors.items():
        x, y = anchor["point"]
        require(0 <= x <= width and 0 <= y <= height, f"anchor outside canvas: {name}")
    joints = recipe["joints"]
    require(len(joints) <= 256, "too many joints")
    order = joint_order(joints)
    require(sum(j["parent"] is None for j in joints.values()) == 1, "exactly one root joint required")
    for name, joint in joints.items():
        require(joint["pivot"] in anchors, f"missing pivot {joint['pivot']} for {name}")
        require(anchors[joint["pivot"]]["status"] != "unknown", f"unconfirmed location for {name}")
    parts = {part["id"]: part for part in recipe["parts"]}
    require(len(parts) == len(recipe["parts"]), "duplicate part ID")
    require(not set(parts) & set(joints), "ambiguous part and joint ID")
    require(len(parts) == len({p["z"] for p in parts.values()}), "duplicate draw order")
    for name, part in parts.items():
        require(part["source"] in sources, f"unknown part source: {name}")
        require(part["parent"] in joints, f"nonexistent part parent: {name}")
        require(part.get("pivot", joints[part["parent"]]["pivot"]) in anchors, f"missing part pivot: {name}")
        weights = part["weights"]
        require(set(weights) <= set(joints) and part["parent"] in weights and weights[part["parent"]] > 0,
                f"unknown skin joint or missing parent influence: {name}")
        require(abs(sum(weights.values()) - 1) <= 1e-8, f"weights must sum to one: {name}")
        if "bounds" in part:
            x, y, right, bottom = part["bounds"]
            require(0 <= x < right <= width and 0 <= y < bottom <= height, f"invalid crop: {name}")
        if "gaze_bounds" in part:
            x, y, right, bottom = part["gaze_bounds"]
            require(part["semantic"] == "iris" and 0 <= x < right <= width and 0 <= y < bottom <= height,
                    f"invalid gaze aperture: {name}")
        if "mesh" in part:
            require(all(2 <= n <= 128 for n in part["mesh"]), f"invalid grid: {name}")
        require(all(target in parts and parts[target]["z"] > part["z"]
                    for target in part.get("occluded_by", [])), f"invalid occlusion order: {name}")
        if part["ownership"] == "allocate":
            require("reference" in recipe, f"missing reference for ownership allocation: {name}")
        if part["ownership"] == "hidden":
            require(part["neutral_opacity"] == 0 and part.get("hidden_source") == "authored"
                    and sources[part["source"]]["status"] in ("confirmed", "frozen"),
                    f"hidden art requires a confirmed source and zero neutral opacity: {name}")
        else:
            require(part["neutral_opacity"] == 1 and "hidden_source" not in part,
                    f"visible ownership requires full neutral opacity: {name}")
    parameters = recipe["parameters"]
    mesh_parameters = set()
    for name, part in parts.items():
        if "deformation" not in part:
            continue
        deformation = part["deformation"]
        columns, rows = part.get("mesh", (0, 0))
        count = columns * rows
        limit = deformation["max_offset_px"]
        require(4 <= count <= 1024 and 0 < limit <= 256, f"invalid deformation grid or limit: {name}")
        controls = deformation.get("controls", {})
        weights = deformation.get("vertex_weights")
        require(controls or weights, f"missing deformation input: {name}")
        if weights is not None:
            require(len(weights) == count and all(set(w) <= set(joints)
                    and abs(sum(w.values()) - 1) <= 1e-8 for w in weights),
                    f"invalid vertex weights: {name}")
        for parameter, offsets in controls.items():
            require(parameter in parameters, f"unknown mesh control: {name}/{parameter}")
            vertices = {point["vertex"] for point in offsets}
            require(len(vertices) == len(offsets) and all(0 <= v < count for v in vertices),
                    f"invalid control vertex: {name}/{parameter}")
        mesh_parameters.update(controls)

    for name, definition in parameters.items():
        low, high = definition["range"]
        require(-1000 <= low <= 0 <= high <= 1000 and low < high, f"invalid parameter range: {name}")
        require(definition["effects"] or name in mesh_parameters, f"unbound parameter: {name}")
        targets = set()
        for effect in definition["effects"]:
            target, channel = effect["target"], effect["channel"]
            require((target in joints and channel != "opacity") or target in parts,
                    f"invalid effect target or channel: {name}/{target}/{channel}")
            require((target, channel) not in targets and 0 < abs(effect["gain"]) <= 10000,
                    f"invalid or duplicate effect: {name}/{target}/{channel}")
            targets.add((target, channel))
    if binding := recipe.get("motion_binding"):
        motion = [binding[side][axis] for side in ("left", "right") for axis in ("x", "y")]
        require(len(set(motion)) == 4 and set(motion) <= parameters.keys(),
                "motion binding needs four independent bound parameters")
    validate_scale_envelope(recipe)
    for name, action in recipe["actions"].items():
        kind = action["kind"]
        require(not mesh_parameters.intersection(action["probe"]),
                f"mesh controls require WebGL verification, outside affine action probes: {name}")
        require("side" not in action or kind in ("blink", "gaze"), f"invalid action side: {name}")
        if kind == "head":
            require("neckPivot" in anchors and anchors["neckPivot"]["status"] != "unknown",
                    "head action requires neckPivot")
            drives_neck = any(
                effect["target"] in joints and joints[effect["target"]]["pivot"] == "neckPivot"
                and effect["channel"] in ("x", "y", "rotate")
                for parameter in action["probe"] if parameter in parameters
                for effect in parameters[parameter]["effects"]
            )
            require(drives_neck, "head action must evaluate around neckPivot")
        for parameter, value in action["probe"].items():
            require(parameter in parameters, f"undefined probe parameter: {name}/{parameter}")
            low, high = parameters[parameter]["range"]
            require(low <= value <= high and value != 0, f"invalid action sample: {name}/{parameter}")
    for definition in recipe.get("physics", []):
        driver, output = definition["driver"], definition["output"]
        require(driver in parameters and output in parameters and driver != output
                and 0.1 <= definition["frequency_hz"] <= 20 and 0 <= definition["damping"] <= 4,
                "invalid physics chain")
    physics = recipe.get("physics", [])
    outputs = {chain["output"] for chain in physics}
    require(len(outputs) == len(physics) and not outputs.intersection(chain["driver"] for chain in physics),
            "ambiguous or cyclic physics outputs")
    known = {action["kind"] for action in recipe["actions"].values()}
    require(set(recipe["declared_capabilities"]) <= known, "declared capability lacks a semantic probe")
    for renderer, mapping in recipe["renderer_mappings"].items():
        require(set(mapping["channels"]) <= set(parameters), f"unknown renderer parameter: {renderer}")
        require(len(set(mapping["channels"].values())) == len(mapping["channels"]),
                f"ambiguous renderer parameter mapping: {renderer}")
        for name in mapping["entrypoints"].values():
            relative(name)
    return order
