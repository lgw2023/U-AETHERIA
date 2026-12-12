"""Offline R17 ablations and repeatable historical draw regressions."""

from hashlib import sha256
import resource
from time import perf_counter
import cv2
import numpy as np
from PIL import Image
from . import r14_witness as w
from .r14_assets import load_json
from . import r16_witness as old
from .r16_attribution import CASES, boundary, pose
from .r16_surfaces import over
from .r17_head import Head, Candidate
from .r17_trace import arguments, metric, FACE
from .turn_parts import unpremultiply


def layers(rig, draws):
    result = {}
    for n, q, v, b in draws:
        im = np.zeros((*w.SIZE[::-1], 4), "f")
        rig.renderer.tracks[n].sample_into(im, q, v, b)
        result[n] = im
    return result


def spacing(rig, args):
    """Review the actual upper endpoints and all adjacent material contributions."""
    rows = []
    for group, file, bounds in [*CASES, ("front-right-4step-R", "0131.png", (246, 564, 4, 8, 12))]:
        yaw, origin, kw = pose(group, file, args.history)
        draws, _ = rig.pose_parts(yaw, origin, 620, **kw)
        pix, _ = rig.renderer.draw(draws)
        parts = layers(rig, draws)
        cells, d = boundary(pix, parts, bounds)
        assert int(cells.sum()) == bounds[-1]
        evidence = []
        for y, left, r in d["halfOpenSpans"]:
            scan = []
            for x in range(left - 1, r + 1):
                transmission = 1.0
                contributions = {}
                for n, layer in reversed(parts.items()):
                    alpha = float(layer[y, x, 3]) / 255
                    if alpha:
                        contributions[n] = round(alpha * transmission * 255, 3)
                    transmission *= 1 - alpha
                scan.append(dict(x=x, alpha=int(pix[y, x, 3]), coverage=contributions))
            evidence.append(dict(y=y, pixels=scan))
        rows.append(dict(group=group, file=file, yaw=yaw, rows=evidence, **d))
    w.save_json(args.out / "spacing.json", rows)


def regression(rig, args, *, bound=False):
    """Supply the historical pose lists directly, retaining the original clocks."""
    out = args.out
    if not bound:
        rig.renderer.tracks["head"] = Candidate(rig.renderer.tracks["head"])
    observer = old.Contacts(rig)
    total = 0
    for name in args.groups:
        observer.events.clear()
        folder = out / name
        if name == "neutral":
            folder.mkdir()
            rows = []
            for rec in load_json(args.history / "neutral.json")["frames"]:
                y = rec["yaw"]
                pix, data = rig.draw(y, np.array(w.STAGE.origin_xy_px), 620)
                Image.fromarray(pix).save(folder / rec["file"])
                if y in (0, 45, 90):
                    with Image.open(args.history / name / rec["file"]) as ref:
                        np.testing.assert_array_equal(pix, np.asarray(ref))
                rows.append(dict(yaw=y, file=rec["file"], **w.measure(pix, data)))
        elif name == "tenths":
            folder.mkdir()
            rows = []
            for i in range(550, 591):
                pix, data = rig.draw(i / 10, np.array(w.STAGE.origin_xy_px), 620)
                Image.fromarray(pix).save(folder / f"{i}.png")
                rows.append(dict(yaw=i / 10, file=f"{i}.png", **w.measure(pix, data)))
        elif name.startswith("extra-"):
            rows = old.supplement(rig, name[6:] + "-4step-R", folder)
        else:
            a, b, count, lead = name.split("-")
            rows = w.dynamic(rig, old.plan_for(name).profile, folder, int(count[0]) // 2, lead, (a, b))
        if name not in ("neutral", "tenths"):
            base = args.history / ("supplement" if name.startswith("extra-") else "") / name
            for row, prior in zip(rows, load_json(base / "frames.json"), strict=True):
                for key in ("time", "yaw", "file"):
                    assert row[key] == prior[key]
                for side in ("L", "R"):
                    foot = row["feet"][side]
                    historical = prior["feet"][side]
                    assert list(foot["world"]) == historical["world"]
                    assert foot["yaw"] == historical["yaw"] and foot["support"] == historical["support"]
                    if foot["support"]:
                        assert foot["lock"] == 0 and foot["yaw"] == foot["contactYaw"]
        w.save_json(folder / "frames.json", rows)
        w.save_json(folder / "contact.json", observer.events)
        assert len(rows) == len(observer.events)
        total += len(rows)
        print(name, len(rows), total, flush=True)


def anchors(head, tuft):
    mesh = head.mesh
    lm = {
        name: mesh[i, j, :2].tolist()
        for name, i, j in [
            ("nearIris", 5, 6),
            ("lash", 4, 4),
            ("ear", 6, 2),
            ("fringe", 4, 8),
            ("bridge", 6, 9),
        ]
    }
    ys, xs = np.nonzero(tuft[..., 3] >= 127.5)
    lm["tip"] = [float(xs[ys == ys.min()].mean()), float(ys.min())]
    lm["seat"] = [float(xs[ys == ys.max()].mean()), float(ys.max())]
    return lm


def arc(layer, tuft, full):
    solid = tuft[..., 3] >= 127.5
    hair = (layer[..., 3] >= 127.5).astype("uint8")
    _, labels, parts, _ = cv2.connectedComponentsWithStats(
        (full[..., 3] >= 128).astype("uint8"), connectivity=8
    )
    body = int(parts[1:, 4].argmax()) + 1
    coords = np.argwhere(solid[:112])
    return dict(
        detached=int((solid & (labels != body)).sum()),
        overlap=int((solid & hair).sum()),
        adjacent=int((solid & cv2.dilate(hair, np.ones((3, 3), "uint8"))).sum()),
        upperWidth=int(np.ptp(coords[:, 1])) + 1 if len(coords) else 0,
        stemMedian=float(np.median(solid[90:109].sum(1))),
    )


def scan(rig, args):
    out = args.out
    head = Head(rig.renderer.tracks["head"])
    w.save_json(out / "surfaces.json", head.contract())
    np.savez_compressed(out / "flow.npz", *[a for pair in head.flows for a in pair])
    ranges = [
        (45000, 90000, 250),
        (55000, 59000, 100),
        (60000, 80000, 100),
        (56000, 56500, 25),
        (78400, 78900, 25),
    ]
    points = sorted({v for a, b, h in ranges for v in range(a, b + 1, h)})
    left, t, r, b = FACE
    previous = {}
    results = []
    hashes = {}
    for i in points:
        y = i / 1000
        draws, _ = rig.pose_parts(y, np.asarray(w.STAGE.origin_xy_px), 620)
        assert [d[0] for d in draws[-2:]] == ["head", "forelock"]
        # Use the exact floating underlayers, without an intermediate RGBA8 conversion.
        backdrop = np.zeros((*w.SIZE[::-1], 4), dtype="f")
        for name, q, v, amount in draws[:-2]:
            rig.renderer.tracks[name].sample_into(backdrop, q, v, amount)
        planes = layers(rig, draws[-2:])
        _, q, v, _ = draws[-2]
        record = dict(yaw=y, delta={}, part={})
        for mode in "ABC":
            layer = planes["head"].copy()
            if mode != "A":
                head.render(q, v, layer, mode)
            raw = backdrop.copy()
            over(raw, layer)
            over(raw, planes["forelock"])
            full = unpremultiply(raw)
            if mode == "A" and i % 250 == 0:
                src = args.history / f"neutral/neutral-{y:05.2f}.png"
                if src.exists():
                    with Image.open(src) as reference:
                        np.testing.assert_array_equal(full, np.asarray(reference))
            patch = full[t:b, left:r]
            info = w.topology(full[..., 3], 8)
            record["part"][mode] = dict(
                extra=info["islands"][1:], holes=[h for h in info["holes"] if h[1] < 444]
            )
            if mode == "C":
                hashes[i] = sha256(layer.tobytes()).hexdigest()
                record.update(
                    occlusion=head.visibility,
                    landmarks=anchors(head, planes["forelock"]),
                    crown=arc(layer, planes["forelock"], full),
                )
                if i % 250 == 0:
                    pose = dict(shared=head.mesh)
                    if head.projected is not None:
                        pose.update(far=head.projected[0], profile=head.projected[1])
                    np.savez(out / f"{i}-geometry.npz", **pose)
            for start, end, step in ranges:
                if start < i <= end and (i - start) % step == 0:
                    record["delta"].setdefault(str(step), {})[mode] = metric(previous[i - step, mode], patch)
            previous[i, mode] = patch.copy()
            Image.fromarray(full[:452]).save(out / f"{mode}-{i}.png", compress_level=1)
        for key in list(previous):
            if key[0] < i - 250:
                del previous[key]
        results.append(record)
        if len(results) % 50 == 0:
            print(len(results), y, flush=True)
    w.save_json(out / "forward.json", results)
    reverse = []
    for i in reversed(points):
        draws, _ = rig.pose_parts(i / 1000, np.asarray(w.STAGE.origin_xy_px), 620)
        _, q, v, _ = draws[-2]
        layer = layers(rig, draws[-2:-1])["head"]
        head.render(q, v, layer, "C")
        digest = sha256(layer.tobytes()).hexdigest()
        assert hashes[i] == digest
        reverse.append(dict(yaw=i / 1000, headFloat32=digest))
    w.save_json(out / "reverse.json", reverse)


def performance(rig, args, factory=Head):
    head = factory(rig.renderer.tracks["head"])
    rows = []
    for yaw in [70, 75, *np.linspace(68, 89.5, 24)]:
        start = perf_counter()
        draws, _ = rig.pose_parts(yaw, np.asarray(w.STAGE.origin_xy_px), 620)
        _, q, v, _ = draws[-2]
        pose = perf_counter()
        im = layers(rig, draws[-2:-1])["head"]
        base = perf_counter()
        head.render(q, v, im, "C")
        composite = np.zeros_like(im)
        over(composite, im)
        unpremultiply(composite)
        end = perf_counter()
        rows.append(
            dict(
                yaw=float(yaw),
                pose=pose - start,
                baseline=base - pose,
                total=end - start,
                resolve=end - base - sum(head.timing.values()),
                **head.timing,
            )
        )
    times = {
        key: np.percentile([r[key] * 1000 for r in rows[2:]], [50, 95]).tolist()
        for key in rows[0]
        if key != "yaw"
    }
    w.save_json(
        args.out / "performance.json",
        dict(
            seconds=rows,
            medianAndP95ms=times,
            rssHighWaterMacBytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            flowBytes=sum(a.nbytes for pair in head.flows for a in pair),
            sampledViewBytes=sum(v[0].nbytes for v in head.textures),
        ),
    )


if __name__ == "__main__":
    rig, args = arguments()
    if args.groups:
        regression(rig, args)
    elif args.perf:
        performance(rig, args)
    else:
        spacing(rig, args)
        scan(rig, args)
