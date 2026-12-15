# Public history archive. Ellipses replace local character registration data.
"""Front E02 shoulder, elbow, sleeve and wrist on the original R21 patch adapter."""

import numpy as np
from PIL import Image
from io import BytesIO
from adapters.loco.multiview import strip_triangles, areas, sort_out_alpha
from adapters.loco.r26_motion import ART, checked
from adapters.loco.turn_parts import premultiply, unpremultiply
from adapters.loco.r17_head import ramp

ORIGIN = np.array([610, 810])
SIZE = (264, 312)


def parts(psd, torso):
    from psd_tools import PSDImage

    doc = PSDImage.open(BytesIO(checked(psd, ART)))
    layers = {item.name: item for item in doc.descendants()}

    def layer(*names):
        tile = Image.new("RGBA", SIZE)
        for name in names:
            item = layers[name]
            tile.alpha_composite(item.topil(), tuple(np.array(item.bbox[:2]) - ORIGIN))
        return tile

    sleeve = layer("BreathShoulderL")
    # The skin-coloured extension is for the breathing deformer. Keep
    # it under the mantle, not on the exposed outer sleeve.
    sleeve_pixels = np.array(sleeve)
    yy, xx = np.indices(sleeve_pixels.shape[:2])
    sleeve_pixels[yy < np.interp(xx, [18, 49, 89, 140], [69, 80, 90, 96])] = 0
    sleeve_pixels[(yy < 111) & (xx > 114) & (xx + yy > 207)] = 0
    sleeve = Image.fromarray(sleeve_pixels)
    cuff = layer("CuffL")
    hand = layer("HandL")
    palm = layer("PalmOpenL", "PalmShadeL")
    collar = layer("Collar")
    seam = layer(
        "CoatSeamL", "Stage", "Coat backing (under moving wrists)", "BreathTorso"
    )
    # The neutral sheet has exclusive ownership cuts. Preserve its exact
    # torso outside the moving sleeve, and restore the actual hidden fold.
    base = unpremultiply(torso.samples[0][..., :4])
    x, y = ORIGIN - torso.patches[0].crop_origin
    roi = base[y : y + SIZE[1], x : x + SIZE[0]]
    w = np.asarray(layer("BreathShoulderL", "CuffL", "HandL"))[: len(roi), :, 3]
    moving = (w > 0) & (np.arange(len(roi))[:, None] >= 67)
    behind = np.asarray(seam)[: len(roi)]
    socket = (np.arange(len(roi))[:, None] < 107) & (np.arange(SIZE[0])[None, :] < 71)
    socket |= (np.arange(len(roi))[:, None] < 114) & (np.arange(SIZE[0])[None, :] > 103)
    moving &= ~socket
    roi[moving] = behind[moving]
    # Rejoin the E02 coat seam to the existing hem. Stage includes
    # a sliver of the stationary wrist at its outer cut, outside the
    # registered CoatSeamL contour.
    yy, xx = np.indices(moving.shape)
    boundary = np.interp(
        yy, ..., ...
    )
    lip = (yy > 214) & (yy <= 283) & (xx > 74)
    roi[lip & (xx > boundary + 1)] = 0
    overlap = lip & (xx <= boundary + 1) & (xx > boundary - 10)
    fold = np.asarray(layer("CoatSeamL"))[: len(roi)]
    roi[overlap] = fold[overlap]
    # Project the buried edge 6 native pixels into the stationary underlap.
    tucked = lip & (xx <= boundary - 5) & (xx > boundary - 17)
    use = tucked & (fold[yy, np.minimum(xx + 6, SIZE[0] - 1), 3] > 0)
    roi[use] = fold[yy[use], xx[use] + 6]
    # Restore the narrow stripe behind the sleeve from its own fabric.
    edge = (yy > 94) & (yy < 211) & (xx > 13) & (xx < boundary) & (fold[..., 3] > 0)
    roi[edge] = fold[edge]
    backing = Image.fromarray(base)
    return {
        "rest": backing,
        "sleeve": sleeve,
        "hand": hand,
        "palm": palm,
        "cuff": cuff,
        "cap": collar,
    }


def register(model, psd):
    t = model.rig.renderer.tracks["torso"].frozen
    tiles = parts(psd, t)
    images = {}
    fields = {}
    for name, tile in tiles.items():
        pixels = premultiply(np.asarray(tile)).astype("f")
        if name in ("hand", "palm"):
            pixels = np.pad(pixels, ...)
            fields[name] = model.image(
                "WaveL.distance." + name, sort_out_alpha(pixels[..., 3])
            )
        images[name] = model.image("WaveL." + name, pixels)
    import os
    if os.getenv("QG_OFFER") == "1":
        from .offer import register as register_offer
        register_offer(model, os.environ["QG_HALF"],
                       np.pad(premultiply(np.asarray(tiles["hand"])).astype("f"),
                              ...), ORIGIN)
    base = model.patch["torso-key"]
    model.patch["WaveL.rest"] = {
        **base,
        "views": [[images["rest"], None, None], *base["views"][1:]],
    }
    model.arm = {}
    for key in ("sleeve", "hand", "cuff", "cap"):
        x, y, r, b = tiles[key].getbbox()
        if key == "hand":
            x, y, r, b = 82, 160, 275, 335
        if key == "cap":
            y = 44
        xs = np.linspace(x - 2, r + 2, 10)
        ys = np.linspace(y - 2, b + 2, 15)
        uv = np.stack(np.meshgrid(xs, ys), -1).reshape(-1, 2)
        tri = strip_triangles(len(ys), len(xs))
        name = "WaveL." + key
        # The closed fingertip cluster is shorter and points down. Both
        # meshes share the painted wrist, including the cuff underlap.
        points = uv + ORIGIN
        first = closed(points) - ORIGIN + 44 if key == "hand" else uv
        second = uv + 44 if key == "hand" else uv
        model.arm[key] = (points, tri)
        model.spec["indices"][name] = tri.ravel()
        model.patch[name] = dict(
            indices=name,
            flat=key != "hand",
            origins=[[0, 0]] * 2,
            views=[
                [images[k], fields.get(k), None]
                for k in (key, "palm" if key == "hand" else key)
            ],
            pairs=[dict(uv=np.hstack((first, second, np.zeros_like(uv))), fields=[])],
        )


def turn(points, pivot, degrees):
    angle = np.deg2rad(degrees)
    c, s = np.cos(angle), np.sin(angle)
    x, y = (points - pivot).T
    return np.column_stack((x * c - y * s, x * s + y * c)) + pivot


def closed(points):
    pivot = np.array([755.0, 1047.0])
    return turn((points - pivot) * [0.66, 0.70], [0, 0], 36) + pivot


def aperture(hand):
    return np.clip((hand - 0.07) / 0.36, 0, 1)


def pose(points, key, arm, hand, offer=0):
    if key == "cap":
        return points
    # E02 pivots from ArmL. Follow the hand beat slightly at the elbow.
    y = points[:, 1]
    beat = max(0, hand - 0.5) * 4 - min(1, hand * 2)
    wrist = -5 * min(1, 2 * hand) - 15 * beat
    elbow = -15 * arm - 3 * beat
    if offer:
        # Supination follows elbow extension. Keep the painted wrist seated.
        wrist = -12 * offer
        elbow = -19 * offer
    p = points
    if key == "hand":
        p = turn(p, [755, 1047], wrist)
        p -= np.array([3.0, 5.0]) * min(1, 2 * hand)
    p = turn(p, [717, 959], elbow * ramp(y, 910, 1005))
    return turn(p, [680, 890], -28 * arm)


def apply(model, frame, channels):
    if "look" in channels or "arm" in channels:
        for layer in frame["layers"]:
            if layer["id"] in ("head", "forelock"):
                xy = layer["base"]["xy"]
                x, y = (xy - frame["shift"]).T
                depth = np.maximum(
                    0, 1 - ((x - 282) / 220) ** 2 - ((y - 290) / 192) ** 2
                )
                # Keep the same collar join as the seated idle. Remove the
                # neck roll from the low cut where hair meets the hood.
                roll = (
                    channels["tilt"] * np.clip((428 - y) / 62, 0, 1) * ramp(y, 305, 374)
                )
                xy[:, 0] -= (416 - y) * roll
                xy[:, 1] -= (x - 282) * roll
                xy[:, 0] += (
                    channels.get("look", 0) * 5 * depth * np.clip((391 - y) / 84, 0, 1)
                )
    arm, hand = channels.get("arm", 0), channels.get("hand", 0)
    if not arm:
        return
    layers = frame["layers"]
    idx = next(i for i, item in enumerate(layers) if item["id"] == "torso")
    layers[idx]["base"]["key"] = "WaveL.rest"
    extra = []
    for key, (points, tri) in model.arm.items():
        u = aperture(hand) if key == "hand" else 0
        invite = key == "hand" and channels.get("offer", 0) and hasattr(model, "invite")
        if invite:
            start, end, tri = model.invite
            u = min(1., hand/.46)
            points = start + (end-start)*u*u*(3-2*u)
        elif key == "hand":
            mix = u * u * (3 - 2 * u)
            points = closed(points) * (1 - mix) + points * mix
        dst = pose(points, key, arm, hand, channels.get("offer", 0))
        if areas(dst, tri).min() <= 0:
            raise ValueError("Invalid " + key + " deformation")
        xy = (dst - [551.5, 1322]) * 0.5 + [282, 680] + frame["shift"]
        name = "WaveL.invite" if invite else "WaveL." + key
        extra.append(
            dict(
                id=name,
                base=dict(key=name, i=0, u=u, xy=xy, back=0),
                passes=[],
                angle=0,
            )
        )
    layers[idx + 1 : idx + 1] = extra
