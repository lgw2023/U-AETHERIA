"""A source-locked front, in the coordinate system of the FLOATMT1 portrait."""

import io
import json
import struct

import numpy as np
from PIL import Image
from ensure_workbench import require, digest

SIZE = (1086, 1448)
LANCZOS = Image.Resampling.LANCZOS
EYE_BOX = (348, 384, 732, 576)
LIP_BOX = (498, 564, 594, 628)


def bounds(image):
    alpha = image.getchannel("A").point(lambda a: 255 if a > 127 else 0)
    box = alpha.getbbox()
    require(box, "empty silhouette")
    x, y, r, b = box
    return dict(box=list(box), width=r - x, height=b - y, ratio=(r - x) / (b - y))


def fit_front(front, box, points):
    """One similarity transform, with no independent vertical scale or limb alignment."""
    left, top, right, bottom = box
    for name in ("left_eye", "right_eye", "mouth", "chin", "shoulder", "waist", "knee"):
        x, y = points[name]
        require(left <= x < right and top <= y < bottom, f"outside source: {name}")
    mx, my = points["mouth"]
    require(points["left_eye"][0] < points["right_eye"][0], "image-space eye order")
    for eye in ("left_eye", "right_eye"):
        require(points[eye][1] < my, "eye above mouth")
    require(
        my < points["chin"][1] < points["shoulder"][1] < points["waist"][1] < points["knee"][1],
        "check front landmarks",
    )
    scale = min(
        (546 - 10) / max(1, mx - left),
        (1086 - 546 - 10) / max(1, right - mx),
        (596 - 10) / max(1, my - top),
        (1448 - 596 - 32) / max(1, bottom - my),
        112 / max(1, my - (points["left_eye"][1] + points["right_eye"][1]) / 2),
    )
    w, h = round(front.width * scale), round(front.height * scale)
    dx, dy = round(546 - (mx - left) * scale), round(596 - (my - top) * scale)
    require(w > 0 and h > 0 and min(dx, dy, 1086 - dx - w, 1448 - dy - h) >= 4, "unfit portrait")
    result = Image.new("RGBA", SIZE)
    result.paste(front.resize((w, h), LANCZOS), (dx, dy))
    marks = {
        key: [round(dx + (x - left) * scale, 3), round(dy + (y - top) * scale, 3)]
        for key, (x, y) in points.items()
    }
    for key, x0 in (("left_eye", 348), ("right_eye", 540)):
        x, y = marks[key]
        require(x0 + 35 <= x <= x0 + 157 and 425 <= y <= 539, f"{key}: outside portrait tile, review lock")
    a, b = bounds(front), bounds(result)
    require(abs(b["ratio"] / a["ratio"] - 1) <= 0.01, "source aspect drift")
    return result, dict(
        source=a,
        canvas=b,
        scale=scale,
        offset=[dx, dy],
        points=marks,
        head_units=b["height"] / (marks["chin"][1] - b["box"][1]),
    )


def master(job):
    role = json.loads((job / "role.json").read_text())
    if role["mode"] == "procedural-fallback":
        return None
    from art import cutout

    require("landmarks" in role, "production requires --landmarks on the approved original")
    source = job / "locked-source"
    require(digest(source) == role["seed_sha256"], "locked source changed")
    front, box = cutout(source)
    ref, record = fit_front(front, box, role["landmarks"])
    require(record == json.loads((job / "geometry-lock.json").read_text()), "geometry lock changed")
    require(np.array_equal(np.asarray(ref), np.asarray(Image.open(job / "seed.png"))), "seed changed")
    return ref


def compare(ref, image, key, neutral=False):
    require(image.size == SIZE and image.mode == "RGBA", key)
    a, b = np.asarray(ref), np.asarray(image)
    if neutral:
        require(np.array_equal(a, b), f"{key}: E02 must equal the approved, uniformly fitted front")
    allowed = np.zeros(a.shape[:2], bool)
    for x, y, r, t in (EYE_BOX, LIP_BOX):
        allowed[y:t, x:r] = True
    require(np.array_equal(a[:, :, 3], b[:, :, 3]), f"{key}: silhouette changed")
    require(not np.any((a != b).any(2) & ~allowed), f"{key}: change outside expression tiles")
    return bounds(image)


def audit_front(job):
    ref = master(job)
    if ref is None:
        return
    check_atlas(ref, Image.open(job / "E02-atlas.png"))
    check_motion(job, ref)
    report = {}
    for key in ["faceless", *[f"full/E{i:02}" for i in range(1, 9)]]:
        report[key] = compare(ref, Image.open(job / (key + ".png")), key, key == "full/E02")
    require(len({digest(job / f"full/E{i:02}.png") for i in range(1, 9)}) == 8, "duplicate expressions")
    (job / "front-check.json").write_text(json.dumps(report, indent=2))


def packed_front(blob):
    size = struct.unpack_from("<Q", blob, 8)[0]
    offset, length, *_ = json.loads(blob[80 : 80 + size])["images"]["full/E02"]
    start = 80 + size + offset
    return Image.open(io.BytesIO(blob[start : start + length])).copy()


def verify_package(job, blob):
    ref = master(job)
    if ref is not None:
        expected = ref.resize((543, 724), LANCZOS)
        require(
            np.array_equal(np.asarray(packed_front(blob)), np.asarray(expected)), "packaged neutral drift"
        )


def render_check(job, raw, phase, angle=0):
    ref = master(job)
    if ref is None:
        return
    image = Image.frombytes("RGBA", (576, 768), raw, "raw", "BGRa")
    measured = image.rotate(angle, Image.Resampling.BICUBIC) if angle else image
    box = bounds(measured)
    drift = box["ratio"] / bounds(ref)["ratio"] - 1
    require(abs(drift) <= 0.01, f"{phase}: aspect drift {drift:.4%}")
    (job / (phase + "-geometry.json")).write_text(
        json.dumps(dict(**box, angle=angle, drift=drift), indent=2)
    )
    image.save(job / (phase + ".png"))


def check_atlas(ref, atlas):
    """Neutral gaze must reconstruct the locked face including its actual eye spacing."""

    def tile(index):
        x, y = index % 3 * 384, index // 3 * 192
        return atlas.crop((x, y, x + 384, y + 192))

    iris = Image.alpha_composite(tile(1), tile(2))
    iris.putalpha(tile(5).getchannel("A"))
    face = tile(0)
    for layer in (iris, tile(4), tile(3), tile(15)):
        face = Image.alpha_composite(face, layer)
    # Compare each eye locally. A large transparent or flat field must not
    # dilute a moved pupil, a displaced eyebrow, or a substituted face.
    delta = np.abs(np.asarray(face).astype(float)[:, :, :3] - np.asarray(ref.crop(EYE_BOX))[:, :, :3])
    for panel in np.hsplit(delta, 2):
        require(
            panel.mean() <= 2 and (panel.max(2) > 24).mean() < 0.005,
            "neutral atlas differs from locked eyes",
        )
    mouth = tile(17)
    lips = Image.alpha_composite(mouth.crop((0, 0, 96, 64)), mouth.crop((96, 0, 192, 64)))
    diff = np.abs(np.asarray(lips).astype(float)[:, :, :3] - np.asarray(ref.crop(LIP_BOX))[:, :, :3])
    require(diff.mean() <= 2 and (diff.max(2) > 24).mean() < 0.005, "neutral mouth displaced")


def check_motion(job, ref):
    from art import plate_keys

    lock = json.loads((job / "geometry-lock.json").read_text())
    height = lock["canvas"]["height"]
    feet = lock["canvas"]["box"][3]
    cap = round((lock["points"]["chin"][1] - lock["canvas"]["box"][1]) * 0.68)

    def span(im):
        a = np.asarray(im)[:, :, 3] > 127
        top = bounds(im)["box"][1]
        xs = np.where(a[top : top + cap])[1]
        return int(np.ptp(xs)) + 1

    width = span(ref)
    poses = {}
    for key in plate_keys(job):
        if key.startswith("full/"):
            continue
        image = Image.open(job / (key + ".png"))
        item = bounds(image)
        view = "front"
        if key.startswith("stroll/"):
            view = ("front", "front", "back", "back", "back", "west", "west", "west")[int(key[-1])]
        item.update(view=view, head_band=span(image))
        if key.startswith(("primary/", "secondary/", "stroll/")):
            require(
                abs(item["height"] / height - 1) <= 0.05 and abs(item["box"][3] - feet) <= height * 0.04,
                f"{key}: unexpected standing height or floor",
            )
            if view == "front":
                require(abs(item["head_band"] / width - 1) <= 0.10, f"{key}: front head scale")
        poses[key] = item
    for view in ("west", "back"):
        group = [p["head_band"] for p in poses.values() if p["view"] == view]
        require(len(group) == 3 and max(group) / min(group) <= 1.1, f"{view}: inconsistent head scale")
    (job / "motion-check.json").write_text(json.dumps(poses, indent=2))


def comparison(job, slug):
    """Show the actual six stages with a single scalar per column."""
    from art import cutout
    from PIL import ImageDraw, ImageFont

    original, _ = cutout(job / "locked-source")
    stages = [
        ("锁型原画", original),
        ("无五官底板", Image.open(job / "faceless.png")),
        ("待机母版", Image.open(job / "full/E02.png")),
        ("签名包", packed_front((job / f"{slug}-q-portrait.avatar").read_bytes())),
        ("Metal 回读", Image.open(job / "metal-portrait.png")),
        ("宿主呈现帧", Image.open(job / "presented.png")),
    ]

    def font(size):
        return ImageFont.truetype("/System/Library/Fonts/Hiragino Sans GB.ttc", size, index=1)

    canvas = Image.new("RGB", (1956, 1120), "#f1f5f9")
    draw = ImageDraw.Draw(canvas)
    title = json.loads((job / "role.json").read_text())["name"]
    lock = json.loads((job / "geometry-lock.json").read_text())
    draw.text((50, 30), f"{title}    /    六阶段等高对比", fill="#16253f", font=font(42))
    draw.text(
        (53, 101),
        f"F-P2     ·     {lock['head_units']:.2f} 头身     ·     发顶与鞋底对齐，保持各阶段原始宽高比",
        fill="#315c67",
        font=font(23),
    )
    for i, (label, image) in enumerate(stages):
        x = 48 + 312 * i
        draw.rounded_rectangle((x, 165, x + 300, 1078), 15, fill="#fff")
        draw.text((x + 150, 207), label, anchor="mm", fill="#26394a", font=font(27))
        data = bounds(image)
        h = 708
        w = round(data["ratio"] * h)
        crop = image.crop(data["box"]).resize((w, h), LANCZOS)
        canvas.paste(crop, (x + (300 - w) // 2, 254), crop)
        for y in (249, 966):
            draw.line((x + 10, y, x + 290, y), fill="#99cfd1", width=2)
        draw.text(
            (x + 150, 999),
            f"{data['width']} × {data['height']} px",
            anchor="mm",
            font=font(20),
            fill="#535f76",
        )
        draw.text((x + 150, 1042), f"{data['ratio']:.4f}", anchor="mm", fill="#116b72", font=font(25))
    canvas.save(job / "six-stages.png")
