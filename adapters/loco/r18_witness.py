"""C03-R18 offline witness. Same origin, face box and 8-neighbour convention as C."""

from hashlib import sha256
from functools import partial
import cv2
import numpy as np
from PIL import Image
from . import r14_witness as w, r17_witness as old
from . import r18_cloth as cloth
from .r16_attribution import pose, CASES, boundary
from .r16_surfaces import over
from .r17_trace import arguments, metric, FACE, stats
from .r17_head import Head
from .r18_head import Strands, bind
from .turn_parts import unpremultiply

RANGES = (
    (45000, 90000, 250),
    (55000, 59000, 100),
    (56600, 57200, 25),
    (78400, 78900, 25),
    (84000, 86000, 50),
)
KEYS = (
    45000,
    56000,
    56800,
    56900,
    57000,
    60000,
    65000,
    67500,
    70000,
    74000,
    76000,
    78500,
    78750,
    81000,
    84500,
    85000,
    90000,
)
BOX = np.s_[260:409, 210:409]
NECK = np.s_[390:445, 182:391]


def measure(im, layer, torso):
    a = im[..., 3]
    n, labels, t, _ = cv2.connectedComponentsWithStats((a >= 128).astype("uint8"), connectivity=8)
    extra = []
    main = 1 + t[1:, 4].argmax()
    for i in range(1, n):
        if i == main:
            continue
        sel = labels == i
        raw = layer[sel][:, 3]
        base = torso[sel][:, 3]
        extra.append(
            dict(
                box=t[i].tolist(),
                head=float(raw.mean()),
                torso=float(base.mean()),
                torsoVisible=float((base * (1 - raw / 255)).mean()),
            )
        )
    band = a[NECK]
    # A fixed inner throat cross-section, independent of segmentation.
    column = a[399:425, 244:273]
    return dict(
        extra=extra,
        throatMin=int(column.min()),
        throatBelow128=int((column < 128).sum()),
        low=int(((band >= 8) & (band < 128)).sum()),
        translucent=int(((band >= 128) & (band < 240)).sum()),
        holes=[h for h in w.topology(a, 8)["holes"] if h[1] < 445],
    )


def contours(proxy, im):
    d = proxy.fields
    if "profileVisible" not in d:
        return {}
    x, y = d["x"], d["y"]
    roi = (y >= 329) & (y <= 382)
    nose = d["profileVisible"]
    far = d["farVisible"] * d["temple"]
    rows = []
    for j in np.flatnonzero(roi[:, 0]):

        def last(a):
            active = np.flatnonzero(a[j] >= 127.5)
            if len(active):
                return int(active[-1])

        a, b = last(nose), last(far)
        xs = int(x[j, a]) if a is not None else None
        yy = int(y[j, 0])
        # Native dark stroke within three pixels of the measured profile.
        ink = xs is not None and bool(
            ((im[yy, xs - 2 : xs + 1, 0] < 142) & (im[yy, xs - 2 : xs + 1, 3] >= 128)).any()
        )
        rows.append(
            [
                yy,
                xs,
                None if b is None else int(x[j, b]),
                None if a is None else float(d["profileZ"][j, a]),
                None if b is None else float(d["farZ"][j, b]),
                ink,
            ]
        )
    return dict(
        rows=rows,
        inkRows=sum(r[-1] for r in rows),
        profileArea=float(nose[roi].sum() / 255),
        templeArea=float(far[roi].sum() / 255),
        templeOccludedByProfile=float(((d["farRaw"] * d["temple"] * d["own"] - far) * roi).sum() / 255),
    )


def evidence(folder, angles, rig, tracks, head, reverse):
    result = []
    hashes = {}
    prev = {}
    left, top, right, bottom = FACE
    assert BOX == np.s_[top:bottom, left:right]
    for value in angles:
        yaw = value / 1000
        draws, _ = rig.pose_parts(yaw, np.array(w.STAGE.origin_xy_px), 620)
        _, q, v, b = draws[-2]
        base = old.layers(rig, draws[-2:-1])["head"]
        rec = dict(yaw=yaw, part={}, delta={})
        if not reverse:
            backs = {}
            for new in (False, True):
                lower = np.zeros_like(base)
                tr = rig.renderer.tracks if new else tracks
                for name, z, p, amount in draws[:-2]:
                    tr[name].sample_into(lower, z, p, amount)
                name, z, p, amount = draws[-1]
                tuft = np.zeros_like(base)
                tr[name].sample_into(tuft, z, p, amount)
                backs[new] = (lower, tuft)
            # Torso measured separately for ownership only.
            _, z, p, amount = draws[-3]
            torsos = []
            for tr in (tracks, rig.renderer.tracks):
                coat = np.zeros_like(base)
                tr["torso"].sample_into(coat, z, p, amount)
                torsos.append(coat)
        for mode, proxy in head.items():
            layer = base.copy()
            if 45000 < value < 90000:
                proxy.render(q, v, layer, "C")
            else:
                proxy.mesh = proxy.keys[int(yaw == 90) * 2]
                proxy.fields = {}
                proxy.visibility = {}
                proxy.projected = None
                proxy.fans = []
            hashes[f"{mode}-{value}"] = sha256(layer.tobytes()).hexdigest()
            if reverse:
                continue
            is_new = mode == "E"
            under, hair = backs[is_new]
            dst = under.copy()
            over(dst, layer)
            over(dst, hair)
            pix = unpremultiply(dst)
            data = measure(pix, layer, torsos[is_new])
            rec["part"][mode] = data
            data.update(
                landmarks=old.anchors(proxy, hair),
                occlusion=proxy.visibility,
                crown=old.arc(layer, hair, pix),
            )
            if is_new:
                data["nose"] = contours(proxy, pix)
            if value in KEYS:
                maps = dict(
                    head=layer[..., 3],
                    torso=torsos[is_new][..., 3],
                    shared=proxy.mesh,
                    torsoAfterHead=torsos[is_new][..., 3] * (1 - layer[..., 3] / 255),
                )
                if proxy.projected is not None:
                    maps.update(far=proxy.projected[0], profile=proxy.projected[1])
                if mode != "C":
                    maps.update(proxy.fields)
                    for j, xyz in enumerate(proxy.fans):
                        maps[f"fan{j}"] = xyz
                np.savez_compressed(folder / f"{mode}-{value}.npz", **maps)
            Image.fromarray(pix[:452]).save(folder / f"{mode}-{value}.png", compress_level=1)
            for start, end, step in RANGES:
                if start < value <= end and (value - start) % step == 0:
                    a = prev[value - step, mode]
                    rec["delta"].setdefault(str(step), {})[mode] = dict(
                        face=metric(a[BOX], pix[BOX]), neck=metric(a[NECK], pix[NECK])
                    )
            prev[value, mode] = pix
        for key in list(prev):
            if key[0] < value - 250:
                del prev[key]
        result.append(rec)
        if len(result) % 25 == 0:
            print(len(result), yaw, flush=True)
    if not reverse:
        w.save_json(folder / "scan.json", result)
    w.save_json(folder / "hashes.json", hashes)


def scan(rig, out, reverse):
    tracks = rig.renderer.tracks.copy()
    head = dict(C=Head(tracks["head"]), D=Strands(tracks["head"], False), E=Strands(tracks["head"]))
    bind(rig)
    rig.renderer.tracks["head"] = tracks["head"]
    if not reverse:
        w.save_json(out / "surfaces.json", head["E"].contract())
        np.savez_compressed(out / "flow.npz", *[a for pair in head["E"].flows for a in pair])
    points = sorted({i for a, b, h in RANGES for i in range(a, b + 1, h)}, reverse=reverse)
    evidence(out, points, rig, tracks, head, reverse)


def audit(rig, args):
    out = args.out
    baseline = rig.renderer.tracks.copy()
    bind(rig)
    tr = rig.renderer.tracks
    records = []
    for yaw in (24.25, 24.5, 56.9, 60, 65, 67.5, 70, 78.5, 81, 84.5, 85):
        d = {}
        tr["torso"].project = partial(cloth.garment, trace=d)
        tr["far-lining"].project = partial(cloth.lining, trace=d)
        draws, _ = rig.pose_parts(yaw, np.array(w.STAGE.origin_xy_px), 620)
        im, _ = rig.renderer.draw(draws)
        layers = old.layers(rig, draws)
        trans = np.ones(im.shape[:2], "f")
        blockers = {}
        for n, part in reversed(layers.items()):
            alpha = part[..., 3]
            d[n + "Raw"] = alpha
            d[n + "Visible"] = alpha * trans
            blockers[n] = float((d[n + "Visible"] * layers["far-lining"][..., 3] / 255).sum() / 255)
            trans *= 1 - alpha / 255
        row = dict(
            yaw=yaw,
            sleeve=float(d["far-liningVisible"].sum() / 255),
            painted=float(d["far-liningRaw"].sum() / 255),
            blockedByTorso=blockers["torso"],
        )
        Image.fromarray(im).save(out / f"{yaw}.png")
        d["hem"] = tr["rear-hem"].projected
        for name, z, points, _ in draws:
            if name not in ("leg.R", "leg.L", "rear-hem"):
                continue
            track = tr[name]
            xy = d["hem"] if name == "rear-hem" else points
            d[name + "XYZ"] = np.column_stack((xy, np.full(len(xy), -2 if name == "rear-hem" else 0)))
            d[name + "Triangles"] = track.triangles
            for i, uv in enumerate(track.uv):
                d[name + f"UV{i}"] = uv + track.patches[i].crop_origin
        from .multiview import strip_triangles

        for name in ("coat", "lining", "socket"):
            if name + "XYZ" in d:
                d[name + "Triangles"] = strip_triangles(*d[name + "XYZ"].shape[:2])
        if yaw < 45:
            region = np.s_[420:591, 157:401]
            with Image.open(args.history / f"neutral/neutral-{yaw:.2f}.png") as src:
                oldim = np.array(src)
            if yaw == 24.25:
                first = im
                orig = oldim
                weight = d["coatWeight"]
            else:
                # Keep the new UV, both donors and ownership. Only rewind
                # the continuous material clock inside the registered panel.
                a, b = d["coatA"], d["coatB"]
                held = cloth.material(a, b, weight, d["interior"])
                now = cloth.material(a, b, d["coatWeight"], d["interior"])
                row.update(
                    before=metric(orig[region], oldim[region]),
                    after=metric(first[region], im[region]),
                    gold=metric(first[440:525, 255:331], im[440:525, 255:331]),
                    heldInterior=stats(np.abs(now - held).max(2)[d["interior"] > 0.99]),
                    alpha=stats(np.abs(first[region][..., 3].astype(float) - im[region][..., 3])),
                    colors=stats(
                        np.abs(first[region][..., :3].astype(float) - im[region][..., :3]).max(2)[
                            (first[region][..., 3] >= 250) & (im[region][..., 3] >= 250)
                        ]
                    ),
                )
        np.savez_compressed(out / f"{yaw}.npz", **d)
        records.append(row)
    w.save_json(out / "audit.json", records)
    spaces = []
    for group, file, box in [*CASES, ("front-right-4step-R", "0131.png", (246, 564, 4, 8, 12))]:
        yaw, origin, kwargs = pose(group, file, args.history)
        draws, _ = rig.pose_parts(yaw, origin, 620, **kwargs)
        rig.renderer.tracks = baseline
        before, _ = rig.renderer.draw(draws)
        cells, prior = boundary(before, old.layers(rig, draws), box)
        rig.renderer.tracks = tr
        after, _ = rig.renderer.draw(draws)
        parts = old.layers(rig, draws)
        trans = np.ones(after.shape[:2], "f")
        visible = {}
        for n, part in reversed(parts.items()):
            visible[n] = part[..., 3] * trans
            trans *= 1 - part[..., 3] / 255
        data = dict(
            yaw=yaw,
            before=prior,
            below128=int((after[cells][:, 3] < 128).sum()),
            minAlpha=int(after[cells][:, 3].min()),
        )
        if box[-1] != 12:
            current, data["after"] = boundary(after, parts, box)
            np.testing.assert_array_equal(current, cells)
        else:
            data["replay"] = [
                dict(
                    x=int(x),
                    y=int(y),
                    alpha=int(after[y, x, 3]),
                    visible={k: float(a[y, x]) for k, a in visible.items() if a[y, x] > 0},
                )
                for y, x in np.argwhere(cells)
            ]
            data["holes"] = [h for h in w.topology(after[..., 3], 8)["holes"] if h[1] > 540]
        spaces.append(data)
    w.save_json(out / "spaces.json", spaces)


if __name__ == "__main__":
    rig, args = arguments()
    if args.perf:
        old.performance(rig, args, Strands)
    elif args.groups == ["audit"]:
        audit(rig, args)
    elif args.groups == ["reverse"]:
        scan(rig, args.out, True)
    elif args.groups:
        old.regression(bind(rig), args, bound=True)
    else:
        scan(rig, args.out, False)
