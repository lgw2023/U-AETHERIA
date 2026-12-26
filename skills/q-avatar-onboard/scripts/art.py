"""Prepare registered artwork and assemble independent gaze and speech layers."""

import json
import shutil
import tempfile
from pathlib import Path

import cv2
import numpy as np
from assemble_rig import align_layer_to_master, write_layered_psd
from ensure_workbench import ENV, HERE, VENDOR, digest, require, run
from nb3_parts import warp_rgba
from PIL import Image, ImageDraw, ImageOps
from portrait_atlas import EYES, MOUTH, put_lids, stack
from psd_tools import PSDImage

SIZE = (1086, 1448)
LABELS = {
    "full": "开心 平静 惊讶 害羞 鼓腮 闭眼轻笑 认真 难过",
    "primary": "托盘 举起甜点 咬一口 满足咀嚼",
    "secondary": "捧书 开书 翻页 阅读 合书",
    "stroll": "正面左步 正面右步 背面站立 背面左步 背面右步 左侧站立 左侧左步 左侧右步",
}
TASKS = {}
for group, labels in LABELS.items():
    for i, label in enumerate(labels.split()):
        key = f"E{i + 1:02}" if group == "full" else "rest" if group == "secondary" and i == 4 else str(i)
        TASKS[group + "/" + key] = label
VOWELS = "closed slight a i u e o".split()


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def cutout(path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGBA")
    pixels = np.array(im)
    if pixels[:, :, 3].min() > 200:
        mask = np.zeros((im.height + 2, im.width + 2), np.uint8)
        for x in (0, im.width - 1):
            for y in (0, im.height - 1):
                cv2.floodFill(
                    pixels[:, :, :3].copy(),
                    mask,
                    (x, y),
                    0,
                    (16,) * 3,
                    (16,) * 3,
                    4 | cv2.FLOODFILL_FIXED_RANGE | cv2.FLOODFILL_MASK_ONLY,
                )
        pixels[mask[1:-1, 1:-1] > 0] = 0
    # Prefer the tallest isolated figure, breaking comparable ties toward the left.
    alpha = (pixels[:, :, 3] > 64).astype("uint8")
    occupied = cv2.dilate(alpha.max(axis=0)[None, :], np.ones((1, max(3, im.width // 100)), np.uint8))[0]
    spans = np.flatnonzero(np.diff(np.r_[0, occupied, 0])).reshape(-1, 2)
    boxes = []
    for left, right in spans:
        y, x = np.where(alpha[:, left:right])
        if x.size:
            boxes.append((int(left + x.min()), int(y.min()), int(left + x.max() + 1), int(y.max() + 1)))
    require(boxes, "empty seed")
    box = max(boxes, key=lambda b: (round((b[3] - b[1]) / im.height, 1), -b[0]))
    return Image.fromarray(pixels).crop(box), box


def seed_job(job, seed, role):
    front, box = cutout(seed)
    master = Image.new("RGBA", SIZE)

    if role["mode"] == "codex-hybrid":
        from geometry import fit_front

        shutil.copyfile(seed, job / "locked-source")
        master, lock = fit_front(front, box, role["landmarks"])
        save(job / "geometry-lock.json", lock)
    else:
        front = ImageOps.contain(front, (940, 1320), Image.Resampling.LANCZOS)
        master.paste(front, ((1086 - front.width) // 2, (1448 - front.height) // 2))
    master.save(job / "seed.png")
    a = np.asarray(master)
    palette = Image.fromarray(a[a[:, :, 3] > 200, :3].reshape(-1, 1, 3)[::25]).quantize(8).getpalette()
    colors = ["#%02x%02x%02x" % tuple(palette[i : i + 3]) for i in range(0, len(palette), 3)]
    _, _, stats, centers = cv2.connectedComponentsWithStats(
        ((a[:, :, :3].min(2) > 220) & (a[:, :, 3] > 220)).astype("uint8")
    )
    dots = [
        (x, y)
        for (x, y), (_, _, w, h, n) in zip(centers[1:], stats[1:])
        if 500 < n < 10000 and 0.75 < w / h < 4 and 300 < y < 740
    ]
    pairs = [
        (abs(y - v) + abs(x + u - 1086) / 4 + abs(y - 520) / 8, x, u, (y + v) / 2)
        for x, y in dots
        for u, v in dots
        if x < 543 < u and 120 < u - x < 390
    ]
    _, left, right, y = min(pairs, default=(0, 440, 648, 512))
    role.update(
        seed_sha256=digest(seed),
        box=box,
        palette=colors,
        detected=bool(pairs),
        eyes=[[left, y], [right, y]],
    )
    anchors = {"eyes": role["eyes"], "size": SIZE}
    if role["mode"] == "codex-hybrid":
        anchors.update(lock["points"])
        anchors["eyes"] = role["eyes"] = [anchors[k] for k in ("left_eye", "right_eye")]
        anchors["feet_y"] = lock["canvas"]["box"][3]
    save(job / "role.json", role)
    save(
        job / "art_tasks.json",
        dict(
            reference="seed.png",
            palette=colors,
            plates=TASKS,
            anchors=anchors,
            components={
                "iris": "eyes/E01..E08.png, transparent RGBA 384x192",
                "mouth": [f"mouth/{v}.png, transparent RGBA 96x64" for v in VOWELS],
            },
        ),
    )
    (job / "redraw").mkdir()


def fallback(master, role, key):
    (left, y), (right, _) = role["eyes"]
    x = np.interp(np.arange(1086), [0, 440, 648, 1085], [0, left, right, 1085])
    ymap = np.interp(np.arange(1448), [0, 512, 596, 1447], [0, y, y + 0.4 * (right - left), 1447])
    im = Image.fromarray(
        cv2.remap(np.array(master), *np.meshgrid(x.astype("f"), ymap.astype("f")), cv2.INTER_CUBIC)
    )
    draw = ImageDraw.Draw(im)
    group, k = key.split("/")
    if group == "full":
        i = int(k[1:])
        for cx in (440, 648):
            draw.line((cx - 35, 431 + i * 3, cx + 35, 457 - i * 3), "#583947", 6)
            if i == 6:
                draw.arc((cx - 50, 492, cx + 50, 545), 180, 355, "#463345", 10)
        draw.ellipse((530, 581, 561, 593 + i * 2), "#853848")
    elif group == "stroll":
        im = im.rotate(int(k) - 4, Image.Resampling.BICUBIC)
    else:
        i = 4 if k == "rest" else int(k)
        draw.rounded_rectangle(
            (450, 750 - i * 25, 635, 880 - i * 25),
            15,
            role["palette"][i % len(role["palette"])],
            "#675372",
            5,
        )
    return im


def plate_keys(job):
    keys = set(TASKS)
    path = job / "motion.json"
    if path.is_file():
        tracks = json.loads(path.read_text())
        standard = {"primary", "secondary", "stroll"}
        require(set(tracks) in (standard, standard | {"tap", "left", "right"}), "motion tracks")
        extra = {"primary/4", "primary/5", "secondary/4", "secondary/5", "tap/0", "tap/1", "left", "right"}
        used = {row[0] for track in tracks.values() for row in track}
        require(used <= keys | extra, "unknown plate")
        require({f"stroll/{i}" for i in range(8)} <= used, "missing walk direction")
        for name, rows in tracks.items():
            for key, ms, flip, dx in rows:
                require(key == "full/E02" or key.split("/")[0] == name, "wrong clip")
                if flip:
                    require(
                        key in {"stroll/5", "stroll/6", "stroll/7"} and dx > 0, "only mirror west to east"
                    )
        keys = {key for key in keys if key.startswith("full/")} | used
    return sorted(keys)


def register(job, role, art):
    from geometry import master as reference, compare

    locked = reference(job)
    master = Image.open(job / "seed.png")
    ref = None
    scores = {}
    for key in ["full/E02", *(k for k in plate_keys(job) if k != "full/E02")]:
        path = art / (key + ".png")
        im = Image.open(path) if path.exists() else fallback(master, role, key)
        require(im.mode == "RGBA" and im.size == SIZE, key)
        if locked is not None and key.startswith("full"):
            compare(locked, im, key, key == "full/E02")
        a = np.asarray(im)
        if key.startswith("full"):
            if ref is None:
                ref = a
            if locked is None:
                _, shift = align_layer_to_master(a, ref, max_shift=16)
            else:
                shift = dict(aligned=False, dx=0, dy=0)
            dx, dy = (shift["dx"], shift["dy"]) if shift["aligned"] else (0, 0)
            if abs(dx) + abs(dy) > 0.1:
                a = warp_rgba(a, [[1, 0, dx], [0, 1, dy]], SIZE)
            mask = a[:, :, 3] > 127
            neutral = ref[:, :, 3] > 127
            iou = float((mask & neutral).sum() / (mask | neutral).sum())
            scores[key] = dict(shift=shift, iou=iou)
            require(iou >= 0.995, f"registration {key}: {iou}")
        alpha = a[:, :, 3]
        require(
            alpha.max() >= 128
            and not any(x.any() for x in [alpha[:2], alpha[-2:], alpha[:, :2], alpha[:, -2:]]),
            f"border {key}",
        )
        dest = job / (key + ".png")
        dest.parent.mkdir(exist_ok=True)
        Image.fromarray(a).save(dest)
    save(job / "registration.json", scores)


def fill(job, picture, mask):
    with tempfile.TemporaryDirectory(dir=job) as tmp:
        source, alpha, result = [Path(tmp) / (name + ".png") for name in ("source", "alpha", "result")]
        picture.save(source)
        layer = Image.new("RGBA", picture.size)
        layer.putalpha(Image.fromarray(mask.astype("uint8") * 255))
        layer.save(alpha)
        run(ENV / "underpaint", *map(str, picture.size), source, alpha, result)
        return Image.open(result).copy()


def component(path, size):
    image = Image.open(path)
    require(image.mode == "RGBA" and image.size == size and image.getbbox(), path)
    return image


def automatic_eyes(job, eye, art, slot, curve):
    grid = np.array(eye)
    y, x = np.indices(grid.shape[:2])
    u = np.where(x < 192, x - 92, x - 300)
    v = y - 128
    aperture = (u / 48) ** 2 + (v / 26) ** 2 <= 1
    region = (u / 62) ** 2 + (v / 38) ** 2 < 1

    def solid(rgb, area):
        im = Image.new("RGBA", eye.size, rgb)
        im.putalpha(Image.fromarray(area.astype("uint8") * 255))
        return im

    iris = art / f"eyes/E{slot:02}.png"
    if iris.exists():
        gaze = component(iris, eye.size)
    else:
        gaze = solid("#615389", aperture & (abs(u) < 24))
        shaded = np.array(gaze)
        shaded[:, :, 2] = np.clip(150 + 3 * v, 0, 255)
        gaze = Image.fromarray(shaded)
        shine = solid("#cdbeff", aperture & (abs(u) < 14) & (v > 2))
        gaze = stack(gaze, shine, solid("white", ((u + 9) ** 2 + (v + 4) ** 2) < 40))
    lids = []
    for amount in curve[:4]:
        half = 26 * (1 - amount) * np.sqrt(np.clip(1 - (u / 48) ** 2, 0, 1))
        chord = v - amount * (0.003 * u * u - 4)
        upper = solid("#452938", (abs(u) < 51) & (abs(chord + half) < 4))
        lower = solid("#693f49", (abs(u) < 51) & (abs(chord - half) < 2))
        lids.append((upper, lower, solid("white", (abs(chord) < half) & aperture)))
    brow = solid("#724558", (abs(u) < 32) & (abs(v + 53 + 0.004 * u * u) < 2))
    return [fill(job, eye, region), solid("white", region), gaze, brow, Image.new("RGBA", eye.size)], lids


def cached_eyes(folder):
    def pair(group, pattern):
        return stack(
            *(
                Image.open(folder / group / "layers" / f"P0-{group}-{pattern.format(side)}.png").crop(EYES)
                for side in "LR"
            )
        )

    layers = [
        pair("E1", "{}-" + tag) for tag in ("01-Skin", "02-Sclera", "03-Iris", "04-Brow", "07-Fringe")
    ]
    lids = [tuple(pair("E1", "{}-" + tag) for tag in ("05-UpperLid", "06-LowerLid", "08-ApertureMask"))]
    for label in ("C33", "C67", "C100"):
        lids.append(
            tuple(pair("E2", label + "-{}-" + tag) for tag in ("UpperLid", "LowerLid", "ApertureMask"))
        )
    return layers, lids


def lips(job, art, base, curve):
    tile = Image.new("RGBA", (384, 192))
    y, x = np.indices((64, 96))
    blank = art / "neutral_face_blank.png"
    if blank.is_file():
        tile.paste(component(blank, SIZE).crop(MOUTH))
    else:
        tile.paste(fill(job, base.crop(MOUTH), (abs(x - 48) < 32) & (abs(y - 32) < 13)))
    for i, name in enumerate(VOWELS):
        parts = sorted((art / "P0").glob(f"M*/layers/P0-M?-{i}-*.png"))
        if parts:
            require(len(parts) == 4, name)
            image = stack(*(Image.open(p).crop(MOUTH) for p in parts))
        elif (art / "mouth" / (name + ".png")).exists():
            image = component(art / "mouth" / (name + ".png"), (96, 64))
        else:
            image = Image.new("RGBA", (96, 64))
            w = [22, 17, 21, 26, 8, 24, 13][i]
            h = max(2, int(curve[i] * 15))
            ImageDraw.Draw(image).ellipse((48 - w, 32 - h, 48 + w, 32 + h), "#b45b70", "#67263e", 3)
        tile.paste(image, ((i + 1) % 4 * 96, (i + 1) // 4 * 64))
    return tile


def editable(job, base, layers, opened, mouth):
    from PIL import ImageChops

    skin, white, iris, brow, fringe = layers
    up, down, mask = opened
    back = base.copy()
    back.paste(skin, EYES[:2])
    back.paste(mouth.crop((0, 0, 96, 64)), MOUTH[:2])
    back.putalpha(base.getchannel("A"))
    back.save(job / "faceless.png")
    rows = [("Underpaint", np.array(back), True)]
    for side, offset in (("L", 0), ("R", 192)):
        for name, layer in zip(
            ("Sclera", "Iris", "Upper", "Lower", "Brow", "Fringe", "Mask"),
            (white, iris, up, down, brow, fringe, mask),
        ):
            canvas = Image.new("RGBA", SIZE)
            im = layer.copy()
            if name in ("Sclera", "Iris"):
                im.putalpha(ImageChops.darker(im.getchannel("A"), mask.getchannel("A")))
            canvas.paste(im.crop((offset, 0, offset + 192, 192)), (348 + offset, 384))
            rows.append((side + "-" + name, np.array(canvas), name != "Mask"))
    lip = Image.new("RGBA", SIZE)
    lip.paste(mouth.crop((96, 0, 192, 64)), MOUTH[:2])
    rows.append(("Lip", np.array(lip), True))
    path = job / "editable.psd"
    write_layered_psd(*SIZE, rows, path)
    require(len(PSDImage.open(path)) == 16, "editable PSD")


def atlases(job, art):
    curves = json.loads(run("node", HERE / "tools.mjs", VENDOR, job, cwd=job, stdout=-1).stdout)
    save(job / "curves.json", curves)
    base = Image.open(job / "full/E02.png")
    mouth = lips(job, art, base, curves[1])
    for i in range(1, 9):
        folder = art / ("P0" if i == 2 else f"expressions/E{i:02}")
        eye = Image.open(job / f"full/E{i:02}.png").crop(EYES)
        if (folder / "E1").exists():
            layers, lids = cached_eyes(folder)
        else:
            layers, lids = automatic_eyes(job, eye, art, i, curves[0])
        skin, white, iris, brow, fringe = layers
        if i == 2:
            editable(job, base, layers, lids[0], mouth)
        atlas = Image.new("RGBA", (1152, 1152))

        def put(n, im):
            if n in (5, 8, 11, 14):
                im = im.copy()
                ImageDraw.Draw(im).rectangle((0, 0, 383, 191), outline=(0, 0, 0, 0))
            atlas.paste(im, (384 * (n % 3), 192 * (n // 3)))

        put(0, stack(skin, fringe))
        put(1, white)
        put(2, iris)
        put(15, brow)
        put_lids(put, lids)
        put(17, mouth)
        # Restrict extrapolated lid centers to a nonnegative gap outside the open aperture.
        pixels = np.array(atlas)
        for k in range(3):
            upper, lower = pixels[960 + 2 * k : 962 + 2 * k, 384:768, 3]
            cross = upper > lower
            require(
                not pixels[(k + 1) * 192 : (k + 2) * 192, 768:, 3][:, cross].any(),
                "lid crossing inside aperture",
            )
            mid = (upper.astype(int) + lower + 1) // 2
            upper[cross] = lower[cross] = mid[cross]
        atlas = Image.fromarray(pixels)
        a = pixels[:, :, 3]
        for side in (0, 192):
            counts = []
            for k in range(4):
                aperture = a[(k + 1) * 192 : (k + 2) * 192, 768 + side : 960 + side] > 127
                counts.append(int(aperture.sum()))
                require(
                    not (
                        aperture
                        & ((a[:192, side : 192 + side] < 128) | (a[:192, 384 + side : 576 + side] < 128))
                    ).any(),
                    "aperture coverage",
                )
            require(counts[0] > counts[1] > counts[2] > 0 == counts[3], counts)
        atlas.save(job / f"E{i:02}-atlas.png")


def perch(job):
    slots = job / "perch"
    slots.mkdir(exist_ok=True)
    for pose, variants, offset, alias in [
        ("perch", dict(happy=1, blink=6, curious=3), (265, 238), "qiguang-perch-peek"),
        ("rest", dict(happy=1, blink=6, listening=7, thinking=5), (115, 325), "qiguang-dock-rest"),
    ]:

        def frame(slot):
            canvas = Image.new("RGBA", (1320, 1600))
            source = Image.open(job / f"full/E{slot:02}.png")
            # Preserve the entire silhouette; put the mouth at the slot anchor.
            cx, cy = offset[0] + 546, offset[1] + 596
            left, t, right, b = source.getbbox()
            scale = min(
                1,
                (1590 - cy) / max(1, b - 596),
                (1310 - cx) / max(1, right - 546),
                (cx - 10) / max(1, 546 - left),
            )
            tile = source.resize(tuple(round(d * scale) for d in SIZE), Image.Resampling.LANCZOS)
            canvas.paste(tile, (round(cx - 546 * scale), round(cy - 596 * scale)))
            return canvas

        base = frame(2)
        base.save(slots / (pose + ".png"))
        shutil.copyfile(slots / (pose + ".png"), job / (alias + ".png"))
        y, x = np.indices((1600, 1320), dtype="f")
        x /= 1320
        y /= 1600
        if pose == "perch":
            area = (
                (x > 0.425)
                & (x < 0.765)
                & (y > 0.365)
                & (y < 0.595)
                & (y + 0.34 * x > 0.615)
                & (y + 0.34 * x < 0.765)
            ) | ((x > 0.565) & (x < 0.695) & (y > 0.555) & (y < 0.635))
        else:
            area = ((x > 0.295) & (x < 0.705) & (y > 0.425) & (y < 0.615)) | (
                (x > 0.435) & (x < 0.565) & (y > 0.605) & (y < 0.685)
            )
        mask = Image.fromarray(cv2.GaussianBlur(area.astype("uint8") * 255, (11, 11), 2))
        for name, slot in variants.items():
            im = Image.composite(frame(slot), base, mask)
            im.putalpha(base.getchannel("A"))
            require(np.any(np.asarray(im) != np.asarray(base)), name)
            im.save(slots / f"{pose}-{name}.png")


def decompose(job, role, art):
    if role["mode"] == "codex-hybrid":
        missing = [k for k in plate_keys(job) if not (art / (k + ".png")).is_file()]
        for i in range(1, 9):
            layers = art / ("P0" if i == 2 else f"expressions/E{i:02}")
            if not (layers / "E1").exists() or not (layers / "E2").exists():
                missing.append(f"eyes/E{i:02}")
        if not (art / "neutral_face_blank.png").is_file():
            missing.append("neutral_face_blank")
        for i, vowel in enumerate(VOWELS):
            if (
                len(list((art / "P0").glob(f"M*/layers/P0-M?-{i}-*.png"))) != 4
                and not (art / f"mouth/{vowel}.png").is_file()
            ):
                missing.append("mouth/" + vowel)
        require(not missing, f"complete art_tasks.json first: {missing}")
    save(
        job / "inputs.json",
        {
            str(p.relative_to(art)): digest(p)
            for p in art.rglob("*.png")
            if p.parts[len(art.parts)]
            in {
                *LABELS,
                "eyes",
                "mouth",
                "P0",
                "expressions",
                "left.png",
                "right.png",
                "tap",
                "neutral_face_blank.png",
            }
        },
    )
    register(job, role, art)
    atlases(job, art)
    from geometry import audit_front

    audit_front(job)
    perch(job)
