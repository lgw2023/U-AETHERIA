"""S04 candidate package using the original R09 registration and R12 ankle masks."""
from hashlib import sha256
import json

from r05_live import HERE, load_profile
from r09_full_body import PROFILE_PATH
from s05_mask_recipe import delta, smooth

S04_SOLE = HERE.parent / "loco/profiles/s04-r12-sole-v1.json"
S04_JOINTS = HERE.parent / "loco/profiles/s04-r12-ankles-v1.json"
S04_WINDOW = (350, 1140, 620, 1360)


def rolling_mask(data):
    masks = json.loads(data)
    definition = json.loads(S04_JOINTS.read_bytes())
    shafts = {name: f"{side[0].upper()}-shaft" for side, leg in definition["sides"].items()
              for name in leg["bindings"]["shaft"]}
    for rule in masks["recipe"]["rules"]:
        group = shafts.get(rule["target"])
        if rule["kind"] != "reveal" or not group:
            continue
        side = group[0]
        caster = f"{'L' if side == 'R' else 'R'}-shaft"
        gap = ["length", *(["-", delta(group, axis, True), delta(caster, axis, True)] for axis in range(2))]
        rule["alpha"] = ["max", rule["alpha"], ["alpha8", smooth(gap, 3)]]
    return json.dumps(masks).encode()


def s04_catalog(materials, registration):
    candidate, rig, _, _ = load_profile("s04", materials, "d36")
    path = registration / "package"
    files = {p.name: p.read_bytes() for p in path.iterdir() if p.suffix in (".png", ".json")}
    expected = json.loads(PROFILE_PATH.read_bytes())["views"]["left"]
    for name, key in (("chart.json", "chartSha256"), ("mask-recipe.json", "maskRecipeSha256")):
        if sha256(files[name]).hexdigest() != expected[key]:
            raise ValueError(f"Frozen S04 {name} identity mismatch")
    for part in json.loads(files["chart.json"])["parts"]:
        if sha256(files[part["texture"]]).hexdigest() != part["padded_png_sha256"]:
            raise ValueError(f"Frozen S04 texture identity mismatch: {part['id']}")
    joints = {**files, "mask-recipe.json": rolling_mask(files["mask-recipe.json"])}
    return {key: dict(name=key, files=data) for key, data in
            (("baseline", files), ("legs", joints))}, rig, candidate
