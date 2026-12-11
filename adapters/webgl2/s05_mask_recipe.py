# Public history archive. Ellipses replace local character registration data.
"""Author the R05 S05 zero-ankle mask recipe from verified registered inputs."""

from r04_assets import ASSET_IDS, G03_BOX

X, Y = ["x"], ["y"]


def sub(a, b):
    return ["-", a, b]


def mul(a, b):
    return ["*", a, b]


def div(a, b):
    return ["/", a, b]


def maximum(*args):
    if len(args) == 1:
        return args[0]
    return ["max", maximum(*args[:-1]), args[-1]]


def smooth(x, scale):
    return ["smooth", div(x, scale)]


def state(side, axis):
    return ["state", side, axis]


def delta(group, axis, joints=False):
    if group is None:
        return 0
    side, kind = group.split("-")
    value = state(side, axis)
    fallback = mul(["curve", "hip", Y], value) if kind == "leg" else value
    return ["jointDelta", group, axis, fallback] if joints else fallback


def reveal_rules(n, joints=False):
    def gap(a, b=None):
        return ["length", *(sub(delta(a, axis, joints), delta(b, axis, joints)) for axis in range(2))]

    rules = {
        n.L_SKIN: maximum(gap("L-leg", "R-leg"), mul(gap("L-leg", "L-cuff"), smooth(sub(Y, 1169), 22)),
                          mul(mul(gap("L-leg", "R-cuff"), smooth(sub(Y, 1186), 10)), smooth(sub(X, 621), 7))),
        n.L_HIP: maximum(gap("L-leg", "R-leg"), gap("L-leg")),
        n.HEM: maximum(gap("R-leg"), gap("L-leg")),
        n.R_HIP: gap("R-leg"),
        n.FAR_BODY: maximum(gap("L-shaft", "R-shaft"), mul(gap("L-shaft", "L-cuff"), smooth(sub(1270, Y), 20))),
        n.FAR_CUFF: maximum(gap("L-cuff", "R-cuff"), gap("L-cuff", "L-shaft")),
    }
    rules.update({n.FOLD: rules[n.L_HIP], n.LINING: rules[n.L_HIP], n.FAR_JOIN: rules[n.FAR_BODY]})
    for side in "RL":
        leg, cuff, shaft = (f"{side}-{group}" for group in ("leg", "cuff", "shaft"))
        rules[n.DEF_SHIN[side]] = gap(leg, cuff)
        rules[n.DEF_WALL[side]] = maximum(gap(leg, cuff), gap(shaft, cuff))
        rules[n.DEF_SHAFT[side]] = gap(shaft, cuff)
    travel = gap("R-cuff")
    lip = mul(mul(mul(1.45, smooth(travel, .8)), smooth(sub(4, travel), 2)),
              mul(smooth(sub(560, X), 7), smooth(sub(1207, Y), 5)))
    wall, shin = n.DEF_WALL["R"], n.DEF_SHIN["R"]
    rules[wall] = maximum(rules[wall], lip)
    result = {name: ["alpha8", smooth(expr, 1.45)] for name, expr in rules.items()}
    x, y = sub(X, state("R", 0)), sub(Y, state("R", 1))
    heel = mul(mul(smooth(sub(566, x), 8), smooth(sub(1218, y), 9)), smooth(sub(y, 1187), 4))
    boost = ["alpha8", mul(smooth(travel, .85), heel)]
    for name in (wall, shin):
        result[name] = maximum(result[name], boost)
    return [dict(kind="reveal", target=name, alpha=expression) for name, expression in result.items()]


def build_mask_recipe(rig, limit=16, *, joints=False):
    n = rig.native
    rules = reveal_rules(n, joints)
    seams = ...
    rules.extend(dict(kind="seam", target=target, donor=donor, strength=k, protectRows=protect,
                      minSolid=6, edgeAlpha=128, donorFloor=152, edgeWidth=3.4)
                 for target, donor, k, protect in seams)
    g03 = ASSET_IDS["s05"]
    neutral = "frozen-neutral-a128"
    opacity = maximum(smooth(sub(sub(state("R", 0), state("L", 0)), 2), 2),
                      smooth(["abs", sub(state("L", 1), state("R", 1))], 6))
    rules.append(dict(kind="coverage", target=g03, donor=neutral, threshold=128, opacity=opacity))

    names = {rule["target"] for rule in rules}
    layers = {}
    alpha = {}
    needed_alpha = {name for seam in seams for name in seam[:2]}
    for name in sorted(names - {g03}):
        part = rig.scene.parts[name]
        x, y = part.xy
        entry = dict(box=[x, y, x + part.image.width, y + part.image.height])
        group = n.ATTACHMENT.get(name)
        if group:
            entry["input"] = group[0]
            if group.endswith("-leg"):
                entry["curve"] = "hip"
        layers[name] = entry
        if name in needed_alpha:
            alpha[name] = part.image.getchannel("A").tobytes()
    layers[g03] = dict(box=list(G03_BOX), input="L", curve="hip", padRest=True)
    pad = limit + 2
    x, y, r, b = G03_BOX
    x, y, r, b = x - pad, y - pad, r + pad, b + pad
    layers[neutral] = dict(box=[x, y, r, b])
    alpha[neutral] = rig.scene.expected[y:b, x:r, 3].tobytes()
    recipe = dict(version=1, inputs=dict(L=limit, R=limit), layers=layers, rules=rules,
                  curves=dict(hip=[[y, w] for y, w in zip(n.HIP_PROFILE_Y.tolist(), n.HIP_PROFILE_W.tolist(), strict=True)]))
    return recipe, alpha
