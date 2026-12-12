"""Read-only R16 pixel audit. No interception in production or in timed runs."""

import sys
from pathlib import Path
import argparse
import cv2
import numpy as np
from PIL import Image

from . import r16_surfaces as s
from .r14_witness import SIZE, STAGE, save_json
from .r16_assets import build
from .turn_parts import unpremultiply
from .multiview import smooth

FACE = (210, 260, 409, 409)
CASES = [
    (24.25, (157, 420, 401, 591)),
    (56.0, FACE),
    (65.0, (172, 420, 377, 617)),
    (67.5, (172, 420, 377, 617)),
    (69.75, (172, 420, 377, 617)),
    (78.5, FACE),
]
VIEWS = (("E02", 0), ("G01", 45), ("S05", 90))


def arguments(builder=build):
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("front", "side", "middle", "package", "g02", "art", "history", "out"):
        p.add_argument(key, type=Path)
    p.add_argument("--groups", nargs="+")
    p.add_argument("--perf", action="store_true")
    args = p.parse_args()
    args.out.mkdir(mode=0o700, parents=True, exist_ok=bool(args.groups))
    cv2.setNumThreads(1)
    return builder(
        args.front, args.side, args.middle, args.package, SIZE, head_reference=args.g02, art=args.art
    )[0], args


def metric(a, b):
    def pm(p):
        v = p.astype(np.float32)
        v[..., :3] *= v[..., 3:] / 255
        return v

    return stats(np.abs(pm(a) - pm(b)).max(2))


def stats(d):
    return dict(
        mean=float(d.mean()),
        p95=float(np.percentile(d, 95)),
        peak=float(d.max()),
        **{f"gt{n}": int((d > n).sum()) for n in (8, 16, 32)},
    )


def sources(name, d, arrays):
    tr = d["track"]
    x, y = d["x"], d["y"]
    k = d.get("k", 0)
    if name == "far-lining":
        arrays["nativeUV"] = np.stack((4 * d["sx"], 4 * d["sy"]), -1)
        return dict(
            rows=d["rows"].tolist(),
            views=[["FAR-SLEEVE-G01", 45]],
            reveal=d["reveal"],
            reason="back layer with angular reveal and shoulder cutoff",
        )
    chart = d["chart"]
    u = d["u"]
    if name == "head":
        ids = (("G01", 45), ("G03", 67.5), ("S05", 90))[k : k + 2]
        maps = d["maps"]
        w = d["amount"][..., 0]
        arrays.update(hard=d["skin"], blend=d["blend"], owner=d["ownership"])
        reason = "skin threshold 0.5 near, offset outside; k=1 from column 6 uses 0.49; smooth gate elsewhere"
    else:
        ids = VIEWS[k : k + 2]
        maps = [src.inverse(chart, x, y) for src in tr.panels[k : k + 2]]
        w = np.broadcast_to(d["w"], x.shape)
        if k:
            high = d["high"][..., 0]
            w = (w * (1 - high) + high * smooth(np.clip((u - 0.38) / 0.24, 0, 1))) * (1 - d["wside"]) + d[
                "wside"
            ]
        arrays.update(middle=d["middle"])
        reason = "smooth coat .38-.62, far seam and side .425-.575, opaque seam fallback and R15 cap"
    for i, ((art, _), (a, b)) in enumerate(zip(ids, maps, strict=True)):
        if art == "G03":
            coords = ((a - 73) / 0.196, (b - 42) / 0.196)
        else:
            patch = tr.patches[["E02", "G01", "S05"].index(art)]
            coords = [v + o for v, o in zip(s.uv(patch, a, b), patch.crop_origin, strict=True)]
        arrays[art] = np.stack(coords, -1).astype("f")
        arrays[art + "Alpha"] = d["colors"][i][..., 3]
    arrays["weight"] = w
    return dict(views=ids, rows=chart.rows.tolist(), u=u, reason=reason)


def inspect(rig, yaw, out):
    draws, pose = rig.pose_parts(yaw, np.asarray(STAGE.origin_xy_px), 620)
    record = dict(body=yaw, head=pose["head"], order=rig.order, parts={})
    layers = {}
    data = {}

    def trace(frame, event, _):
        if event == "return" and frame.f_code in codes:
            data[name] = dict(frame.f_locals)

    codes = {f.__code__ for f in (s.paint_head, s.garment, s.sleeve)}
    for name, q, v, b in draws:
        tr = rig.renderer.tracks[name]
        a = layers[name] = np.zeros((*SIZE[::-1], 4), np.float32)
        prev = sys.getprofile()
        try:
            sys.setprofile(trace)
            tr.sample_into(a, q, v, b)
        finally:
            sys.setprofile(prev)
        k, u = tr.locate(q)
        arrays = dict(target=v, triangles=tr.triangles)
        part = record["parts"][name] = dict(
            materialYaw=q,
            meshSources=[
                ("G02" if angle == 67.5 else dict((v, n) for n, v in VIEWS).get(angle, "other"))
                for angle in tr.yaws[k : k + 2]
            ],
            reason="registered mesh weights and native contour coverage",
            backing=b,
            meshViews=tr.yaws[k : k + 2].tolist() if isinstance(tr.yaws, np.ndarray) else tr.yaws[k : k + 2],
        )
        for i in (k, k + 1):
            arrays[f"meshUV{i}"] = tr.uv[i] + tr.patches[i].crop_origin
        if name in data and "x" in data[name]:
            d = data[name]
            arrays.update(x=d["x"], y=d["y"])
            if "rows" in d or "chart" in d:
                part.update(sources(name, d, arrays))
            else:
                part["reason"] = "R15 residual UV and crown underlay before 45"
        np.savez_compressed(out / f"{yaw}-{name}.npz", **arrays)
    trans = np.ones(SIZE[::-1], np.float32)
    maps = {}
    for name, a in reversed(layers.items()):
        alpha = a[..., 3] / 255
        vis = alpha * trans
        part = record["parts"][name]
        part.update(
            painted=float(alpha.sum()),
            visible=float(vis.sum()),
            blockedBy={n: float((alpha * w).sum()) for n, w in maps.items() if (w * alpha).any()},
        )
        maps[name] = vis
        trans *= 1 - alpha
    np.savez_compressed(
        out / f"{yaw}-coverage.npz", **maps, **{n + "Raw": a[..., 3] for n, a in layers.items()}
    )
    return layers, data, record


def composite(layers):
    im = np.zeros_like(layers["head"])
    for a in layers.values():
        s.over(im, a)
    return unpremultiply(im)


def audit(rig, args):
    rows = []
    for start, (left, t, r, b) in CASES:
        crop = np.s_[t:b, left:r]
        la, da, a = inspect(rig, start, args.out)
        lb, db, c = inspect(rig, start + 0.25, args.out)
        before, after = map(composite, (la, lb))
        for im, rec in [(before, a), (after, c)]:
            with Image.open(args.history / f"neutral/neutral-{rec['body']:.2f}.png") as ref:
                np.testing.assert_array_equal(im, np.asarray(ref))
        rec = dict(frames=[a, c], box=[left, t, r, b], actual=metric(before[crop], after[crop]))
        part = "head" if start in (56, 78.5) else "torso"
        d = db[part]
        held = lb[part].copy()
        pos = np.s_[d["t"] : d["t"] + len(d["y"]), d["left"] : d["left"] + d["x"].shape[1]]
        if part == "head":
            # Keep B's geometry, UV, silhouette and smooth weights. Change
            # only hard ownership on B's skin, evaluated at A's material time.
            u = da[part]["u"]
            old = u >= d["threshold"]
            if d["k"]:
                old = np.where(d["x"] >= d["cuts"][:, 6:7], u >= 0.49, old)
            w = np.where(d["skin"], old, d["amount"][..., 0])[..., None].astype("f")
            held[pos] = s.resolved(d["old"], s.resolved(*d["colors"], w), d["blend"][..., None].astype("f"))
            rec["changedSelector"] = int(((old != d["ownership"]) & d["skin"]).sum())
        else:
            # Freeze smooth material time; retain B's moving seam and coverage tests.
            u = da[part]["u"]
            w = smooth(np.clip((u - 0.38) / 0.24, 0, 1))
            if d["k"]:
                w += (1 - w) * smooth(min(1, u / 0.29)) * d["far"]
                w = s.resolved(w, smooth(np.clip((u - 0.38) / 0.24, 0, 1)), d["high"][..., 0])
                w = s.resolved(w, 1, smooth(np.clip((u - 0.425) / 0.15, 0, 1)))
            p = s.resolved(*d["colors"], np.asarray(w, dtype="f")[..., None])
            if not d["k"]:
                p = s.resolved(p, d["base"][pos], d["cap"])
            aa, bb = [v[..., 3] for v in d["colors"]]
            use = d["middle"] & (p[..., 3] < 254) & (np.maximum(aa, bb) > 254) & (np.minimum(aa, bb) > 128)
            held[pos] = np.where(use[..., None], d["opaque"], p)
            if not d["k"]:
                raw = s.resolved(*d["colors"], np.float32(d["w"]))
                raw = s.resolved(raw, d["base"][pos], d["cap"])
                fallback = (
                    d["middle"]
                    & (raw[..., 3] < 254)
                    & (np.maximum(aa, bb) > 254)
                    & (np.minimum(aa, bb) > 128)
                )
                rec["fallbackFlips"] = int((use != fallback).sum())
                rec["alpha253to255"] = int(((use != fallback) & (aa == 253) & (bb == 255)).sum())

        fixed = composite({**lb, part: held})
        # Telescoping counterfactual. First change coverage only, carrying A's
        # straight colour wherever it exists. Newly exposed texels use B's
        # held paint. Next change UV, then the selector. Norms do not add.
        coverage = {}
        for n, layer in la.items():
            changed = held if n == part else lb[n]
            rgb = np.divide(
                layer[..., :3], layer[..., 3:], out=np.zeros_like(layer[..., :3]), where=layer[..., 3:] > 0
            )
            coverage[n] = np.where(
                layer[..., 3:] > 0, np.dstack((rgb * changed[..., 3:], changed[..., 3])), changed
            )
        covered = composite(coverage)
        rec["coverageAndOcclusion"] = metric(before[crop], covered[crop])
        rec["uvAndOtherPaint"] = metric(covered[crop], fixed[crop])
        np.savez_compressed(
            args.out / f"{start}-decomposition.npz",
            original=before[crop],
            coverage=covered[crop],
            held=fixed[crop],
            actual=after[crop],
        )
        rec["selectorEffect"] = metric(fixed[crop], after[crop])
        rec["remainingMotion"] = metric(before[crop], fixed[crop])
        rec["alphaOnly"] = stats(np.abs(after[crop][..., 3].astype(float) - before[crop][..., 3]))
        rec["layerReplacement"] = {n: metric(after[crop], composite({**lb, n: la[n]})[crop]) for n in lb}
        Image.fromarray(fixed[crop]).save(args.out / f"{start}-held.png")
        print(start, rec["actual"], rec["selectorEffect"], rec["remainingMotion"], flush=True)
        rows.append(rec)
    save_json(args.out / "trace.json", rows)


if __name__ == "__main__":
    audit(*arguments())
