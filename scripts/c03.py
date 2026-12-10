"""Convert the previously accepted C03 input data. All outputs stay local."""
from pathlib import Path
import argparse
import shutil

from studio.compiler import compile_recipe, publish
from studio.io import digest, json_bytes, read_json
from scripts.fixtures import new_recipe, source, joint, part, parameter, action

UPSTREAM = "eaae129613270f9d811737a6b4c8d323fce856e2"
GROUPS = {
    "body": "clothing", "neck": "neck", "head": "head", "hair": "hair", "hairLag": "hair",
    "mouthOpen": "mouth", "mouthSeam": "mouth", "lower_lid": "lid", "upper_lid": "lid",
    "iris": "iris", "sclera": "sclera", "scleraBacking": "sclera", "skinBacking": "skin",
    "closed": "lid", "cover": "overlay",
}
SIDES = {"L": "left", "R": "right", "center": "center"}


def copy_checked(original, target, sha):
    if digest(original.read_bytes()) != sha:
        raise ValueError(f"frozen input mismatch: {original.name}")
    shutil.copyfile(original, target)


def prepare(spike, root):
    root.mkdir(parents=True, exist_ok=True)
    old = read_json((spike / "recipes/C03.json").read_bytes())
    recipe = new_recipe("qiguang", "c03", old["canvas"])
    recipe["outfit_id"] = "c03-formal"
    joint(recipe, "root", None, "rootPivot", [old["canvas"][0] / 2, old["canvas"][1]])
    joint(recipe, "body", "root", "bodyPivot", old["anchors"]["neckPivot"])
    joint(recipe, "head", "body", "neckPivot", old["anchors"]["neckPivot"])
    recipe["anchors"].update({name: dict(point=value, status="frozen")
                              for name, value in old["anchors"].items()})
    assets = spike / "inputs/registered"
    for old_part in old["parts"]:
        name = old_part["id"]
        old_source = old["sources"][old_part["source"]]
        copy_checked(assets / old_source["file"], root / old_source["file"], old_source["sha256"])
        recipe["sources"][name] = source(root / old_source["file"], old_source["offset"],
                                         distribution="private", origin=old_source["provenance"])
        pivot = f"pivot.{name}"
        recipe["anchors"][pivot] = dict(point=old_part["pivot"], status="frozen")
        behavior = old_part["behavior"]
        semantic = GROUPS[behavior]
        if name.startswith("BreathTorso"):
            semantic = "torso"
        part(recipe, name, semantic, old_part["parent"], SIDES[old_part["side"]],
             "exclusive" if old_part["neutralOpacity"] == 1 else "hidden",
             pivot=pivot, bounds=old_part["bounds"], mesh=old_part["mesh"])
        recipe["parts"][-1]["z"] = old_part["zIndex"]
        recipe["parts"][-1]["status"] = "frozen"
    for key, desc in old["inputs"].items():
        if key not in ("E02", "PSD"):
            continue
        original = Path(desc["path"])
        if digest(original.read_bytes()) != desc["sha256"]:
            raise ValueError(f"frozen original mismatch: {key}")
    original = Path(old["inputs"]["E02"]["path"])
    shutil.copyfile(original, root / "E02.png")
    recipe["sources"]["E02"] = source(root / "E02.png", distribution="private", origin="frozen E02 original")
    recipe["reference"] = "E02"
    sidecar = old["alpha0"]
    copy_checked(assets / sidecar["file"], root / sidecar["file"], sidecar["sha256"])
    recipe["sources"]["alpha0"] = source(root / sidecar["file"], distribution="private",
                                         origin="transparent E02 RGB, y-major then x-major")
    recipe["transparent_rgb"] = "alpha0"

    def matching(behaviors, channel, gain):
        return [(p["id"], channel, gain) for p in old["parts"] if p["behavior"] in behaviors]

    parameter(recipe, "turn", [("head", "rotate", 1.8)])
    parameter(recipe, "gaze", matching({"iris"}, "x", 2.5))
    parameter(recipe, "blink", matching({"closed"}, "opacity", 1)
              + matching({"sclera", "iris"}, "opacity", -1), 0)
    parameter(recipe, "breath", [(p["id"], "y", -2.2) for p in recipe["parts"] if p["id"].startswith("Breath")])
    parameter(recipe, "jaw", matching({"mouthOpen"}, "opacity", 0.8), 0)
    parameter(recipe, "lag", matching({"hairLag"}, "rotate", 1.5))
    recipe["physics"] = [dict(driver="turn", output="lag", frequency_hz=3.0, damping=0.6)]
    for name, kind, probe in [
        ("head-tilt", "head", {"turn": 1}), ("look-left", "gaze", {"gaze": 1}),
        ("blink", "blink", {"blink": 1}), ("breathe", "breath", {"breath": 1}),
        ("open-mouth", "lip_sync", {"jaw": 1}), ("hair-response", "physics", {"turn": 1}),
    ]:
        action(recipe, name, kind, **probe)
    # The frozen renderer implements closed-eye masking and respiration independently.
    # Keep these affine probes as diagnostics without declaring equivalent CPU capability.
    recipe["declared_capabilities"] = [kind for kind in recipe["declared_capabilities"]
                                       if kind not in ("blink", "breath")]
    recipe["renderer_mappings"] = {
        "langcore": dict(adapter_version="spike-r01", status="experimental",
                         channels=dict(turn="ParamAngleZ", gaze="ParamEyeBallX", blink="pairedEyeOpen",
                                       breath="ParamBreath", jaw="ParamMouthOpenY"),
                         entrypoints=dict(rig="packs/C03/rig.json")),
        "cubism": dict(adapter_version="planned-v1", status="candidate", channels={},
                       entrypoints={}),
    }
    recipe["embodied_states"] = ["DoubleSupport", "Staggered", "Neutral", "Idle"]
    recipe["notes"] = ["Hidden paint is traceable to the prior accepted PSD extraction.",
                       "Frozen PSD and E02 identity checked before importing prior registered cutouts."]
    return recipe


def verify_langcore_pack(compiled, spike, host):
    """Materialize the fixed, separately licensed adapter contract from v1 output."""
    import subprocess

    revision = subprocess.check_output(["git", "-C", str(spike / "upstream"), "rev-parse", "HEAD"], text=True).strip()
    if revision != UPSTREAM:
        raise ValueError("wrong LangCore pin")
    dist = spike / "lab/studio/dist"
    adapter = dist / "packs/C03"
    manifest_data = (adapter / "rig.json").read_bytes()
    expected = read_json((spike / "lab/studio/pack-identities.json").read_bytes())["C03"]
    if digest(manifest_data) != expected:
        raise ValueError("unaccepted LangCore adapter manifest")
    rig = read_json(manifest_data)
    geometry = read_json(compiled["geometry.json"])["parts"]
    by_id = {p["id"]: p for p in geometry}
    if set(by_id) != {p["id"] for p in rig["parts"]}:
        raise ValueError("compiled Studio parts differ from fixed adapter mapping")

    destination = host / "packs/C03"
    destination.mkdir(parents=True)
    for spec in rig["parts"]:
        item = by_id[spec["id"]]
        x, y, right, bottom = item["bounds"]
        texture = compiled[item["texture"]]
        if (spec["bounds"] != dict(x=x, y=y, w=right-x, h=bottom-y)
                or spec["zIndex"] != item["z"] or spec["pivot"] != item["pivot_point"]
                or [spec["meshCols"], spec["meshRows"]] != item["geometry"]["grid"]
                or spec["neutralOpacity"] != item["neutral_opacity"]
                or digest(texture) != spec["sha256"]):
            raise ValueError(f"fixed adapter identity or registration mismatch: {item['id']}")
        (destination / spec["src"]).write_bytes(texture)
    transparent = (adapter / "alpha0.rgb.z").read_bytes()
    canonical = read_json(compiled["recipe.json"])
    if digest(transparent) != canonical["sources"][canonical["transparent_rgb"]]["sha256"]:
        raise ValueError("transparent RGB differs from compiled Studio source")
    (destination / "alpha0.rgb.z").write_bytes(transparent)
    (destination / "rig.json").write_bytes(manifest_data)
    shutil.copytree(dist / "packs/S04Leg", host / "packs/S04Leg")
    for path in ("spike.html", "review-filter.js"):
        shutil.copyfile(dist / path, host / path)
    assets = host / "assets"
    assets.mkdir()
    for item in (dist / "assets").glob("*.js"):
        if item.name.startswith(("spike-", "pack-identities-", "preload-helper-")):
            shutil.copyfile(item, assets / item.name)
    return expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("spike", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    inputs = args.output / "input"
    recipe = prepare(args.spike, inputs)
    (inputs / "recipe.json").write_bytes(json_bytes(recipe))
    compiled = compile_recipe(recipe, inputs)
    print(publish(compiled, args.output / "packages"))
    print("LangCore rig:", verify_langcore_pack(compiled, args.spike, args.output / "host"))
