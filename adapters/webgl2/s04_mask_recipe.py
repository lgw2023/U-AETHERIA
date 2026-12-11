"""Encode the independently registered S04 layers and disocclusion in Mask Recipe."""
from PIL import Image

from r04_assets import ASSET_IDS, G02_CROP
from s05_mask_recipe import maximum, mul, smooth, state, sub


def registration(rig, materials):
    n = rig.native
    originals = rig.rig.originals
    donors = rig.rig.candidates
    name = ASSET_IDS["s04"]
    with Image.open(materials / f"{name}.png") as image:
        increment = n.Part(name, image.convert("RGBA"), (G02_CROP[0], G02_CROP[1] + 2))
    stack = list(n.STACK)
    stack.insert(stack.index(n.G02_HEM), name)
    parts = originals | donors | {name: increment}
    bindings = {}
    for layer in n.STACK:
        # Query the frozen registration contract using a unit displacement.
        vector, _, field = n.dose_for(layer, n.Pose("binding", L=(1, 0), R=(2, 0)))
        mode = "row" if field else "rigid" if vector[0] else "fixed"
        side = {1: "L", 2: "R"}.get(vector[0])
        bindings[layer] = (mode, side, side if field else None)
    bindings[name] = ("fixed", None, None)
    curves = {side: n.CONFIG[f"{side}_motion_y_weight"] for side in "LR"}
    return [parts[name] for name in stack], bindings, curves


def build_s04_recipe(rig, parts, bindings, curves, limit):
    n = rig.native
    captured = [name for name in n.STACK if name in rig.rig.originals]
    layers, alpha = {}, {}
    for part in parts:
        x, y = map(int, part.xy)
        entry = dict(box=[x, y, x + part.image.width, y + part.image.height])
        _, side, curve = bindings[part.name]
        if side:
            entry["input"] = side
        if curve:
            entry["curve"] = curve
        layers[part.name] = entry
        alpha[part.name] = part.image.getchannel("A").tobytes()
    pairs = ((4, 21), (5, 22))
    seams = [dict(kind="seam", target=n.NAMES[original], donor=n.R_NAMES[donor],
                  strength=1, protectRows=[], minSolid=6, edgeAlpha=128, donorFloor=150,
                  edgeWidth=3.5, edgeRamp=4, edgeCeiling=.87, protectEnd=4, interpolation="linear")
             for original, donor in pairs]
    rules = []
    for name in n.OCCLUDERS:
        if name == n.R_NAMES[21]:
            caster = n.NAMES[6]
        elif name == n.R_NAMES[22]:
            caster = n.NAMES[7]
        elif name == n.G02_L:
            caster = n.NAMES[12]
        else:
            caster = n.NAMES[9] if name in (n.G02_R, n.G02_HEM, *(n.R_NAMES[i] for i in (24, 25, 26))) else n.NAMES[8]

        def translation(layer, axis):
            _, side, curve = bindings[layer]
            if not side:
                return 0
            weight = ["posedCurve", curve, side] if curve else 1
            return mul(weight, state(side, axis))

        distance = ["length", *(sub(translation(name, a), translation(caster, a)) for a in (0, 1))]
        rules.append(dict(kind="reveal", target=name, alpha=["alpha8", smooth(distance, 3)],
                          coverageLoss="captured"))
    near = smooth(sub(0, state("L", 1)), 3)
    strength = maximum(near, smooth(sub(sub(0, state("R", 1)), 2), 4)) if rig.lining_reveal == "both-legs" else near
    rules.append(dict(kind="reveal", target=ASSET_IDS["s04"], alpha=["alpha8", strength]))
    used = set(captured) | {rule["donor"] for rule in seams}
    recipe = dict(version=1, inputs=dict(L=limit, R=limit), layers=layers, curves=curves, rules=rules + seams,
                  coverageLoss=dict(captured=dict(layers=captured, targets=list(n.OCCLUDERS),
                                                  restFloor=192, restRamp=48, lossFloor=16, lossRamp=144)))
    return recipe, {name: data for name, data in alpha.items() if name in used}
