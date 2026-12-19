"""Offline conversion of pinned C03 artwork to independently decodable PNG records."""
import base64
import hashlib
import io
import json
from pathlib import Path
import plistlib
import struct
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT), str(ROOT / "spikes/avatar")]
import base_expressions as expressions
import work_motion


def require(ok):
    if not ok:
        raise ValueError("invalid C03 registration")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def image(data):
    im = Image.open(io.BytesIO(data))
    require(im.format == "PNG" and im.width * im.height <= 2097152)
    return im.convert("RGBA")


def half(im):
    require(im.size == (1086, 1448))
    return im.resize((543, 724), Image.Resampling.LANCZOS)


class Archive:
    def __init__(self):
        self.data = bytearray(b"\0")
        self.images = {}
        self.meta = dict(adapter="c03-stage-v1", version=1, images=self.images)

    def add(self, name, im):
        stream = io.BytesIO()
        im.save(stream, "PNG", compress_level=2)
        data = stream.getvalue()
        require(name not in self.images)
        self.images[name] = [len(self.data), len(data), sha(data), *im.size]
        self.data.extend(data)

    def write(self, output):
        raw = json.dumps(self.meta, separators=(",", ":"), allow_nan=False).encode()
        require(len(raw) <= 2 << 20 and len(raw) + len(self.data) + 80 <= 96 << 20)
        with output.open("xb") as f:
            f.write(b"C03METAL" + struct.pack("<Q", len(raw)) + sha(raw).encode() + raw)
            f.write(self.data)


def optics(pack, rig):
    """Registered C03 source planes. Never bake gaze or whole blink frames."""
    profile = rig["profile"]
    require(profile["recipe"] == rig["link"]["base"] and profile["version"] == 1)
    require(profile["limits"] == [6, 4] and profile["transition"] == .055)
    atlas = Image.new("RGBA", (416, 1740))
    columns, curves, optics = [], [], []
    for side, (eye, arch) in enumerate(zip(profile["eyes"], rig["link"]["arches"], strict=True)):
        require(side < 2 and eye["side"] == arch["side"] == ("right", "left")[side])
        x, y, X, Y = eye["box"]
        w, h = X-x, Y-y
        require(0 < w <= 208 and 0 < h <= 150 and len(eye["keys"]) == 3)
        def put(row, pixels):
            atlas.paste(Image.fromarray(pixels), (208*side, row))

        def plane(data, key, n=4):
            return np.frombuffer(base64.b64decode(data[key], validate=True), np.uint8).reshape(h, w, n)

        edit, gate = plane(eye, "edit", 1), plane(eye, "gate", 1)
        require(np.all((gate == 0) | (edit != 0)) and np.all(plane(eye, "skin")[edit[..., 0] != 0, 3] == 255))
        put(0, np.concatenate((edit*255, gate*255, edit*0), axis=2))
        for i, name in enumerate(("base", "skin", "sclera", "iris", "lower", "upper"), 1):
            a = plane(eye, name)
            put(i*150, a[:, :, :3] if i <= 3 else a)
        for i, key in enumerate(eye["keys"]):
            put((7+i)*150, plane(key, "ink", 3))
            table = np.array([key[k] for k in ("top", "bottom", "upper", "lower", "fold")]).T
            require(table.shape == (w, 5) and np.all(table[:, 1] > table[:, 0]))
            columns.extend(np.pad(table, ((0, 208-w), (0, 3))).ravel().tolist())
            curve = np.zeros((275, 6))
            curve[:, :2] = key["contour"]
            for corr in eye.get("corrections", []):
                j = 2 + 2*corr["segment"]
                weights = np.exp(-.5*((np.arange(275)-corr["at"])/corr["sigma"])**2)
                curve[:, j:j+2] += weights[:, None]*corr["offset"]
            curves.extend(curve.ravel().tolist())
        optics.extend([x, y, w, h, *eye["gain"], *eye["foldSpan"][0], *eye["foldSpan"][1],
                       *eye["foldColor"], *arch["rgb"]])
        x, y, X, Y = arch["box"]
        w, h = X-x, Y-y
        require(0 < w <= 208 and 0 < h <= 80 and 0 <= arch["span"][0] < arch["span"][1] < w)
        optics.extend([x, y, w, h, *arch["span"], 0, 0])
        put(1500, plane(arch, "base")[:, :, :3])
        put(1580, plane(arch, "back", 3))
        put(1660, np.concatenate([plane(arch, k, 1) for k in ("ink", "front", "edit")], axis=2))
    require(len(optics) == 48)
    pack.meta.update(optics=optics, columns=columns, curves=curves)
    pack.add("eyes", atlas)


def face(pack, root, rig, lips):
    for outfit in ("base", "work"):
        spec = expressions.ExpressionPackage(SimpleNamespace(root=root), outfit)
        record = plistlib.loads((root / (spec.identity + ".plist")).read_bytes())
        spec.validate_content(record, None)
        for key, data in record["images"].items():
            pack.add(outfit + key, half(image(data)))
            if outfit == "base" and key == "E02":
                neutral = image(data)
    optics(pack, rig)
    require(len(lips) == 34)
    mouth = Image.new("RGBA", (17*80, 80))
    for i, data in enumerate(lips):
        mouth.paste(Image.frombytes("RGBA", (80, 40), base64.b64decode(data)), (i%17*80, i//17*40))
    pack.add("mouth", mouth)
    return neutral


def body(pack, doc, charts, neutral):
    rig = doc["rig"]  # The original costume is shared with the expression and book packs.
    interaction = doc["interaction"]
    require("front" in interaction["wave"] and "front" in interaction["touch"])
    pack.meta.update(walk=charts["walk"], wave=charts["wave"], left=charts["left"],
                     resume=interaction["resumeWalk"], touch=interaction["touch"])

    def decode(url, digest=None):
        data = base64.b64decode(url.split(",", 1)[1], validate=True)
        require(not digest or sha(data) == digest)
        return image(data)

    for route, frames in rig["bank"].items():
        require(len(frames) == 43)
        for i, url in enumerate(frames):
            key = route + str(i)
            frame = decode(url)
            require(frame.size == (564, 728))
            pack.add(key, frame)
    for i, url in enumerate(rig["right"]):
        pack.add("right"+str(i), half(decode(url)))
    for key, url in rig["left"].items():
        im = decode(url)
        pack.add(key, half(im) if key == "original" else im)

    # Reconstruct the exclusive rest surface without the limbs being replaced.
    # Preserve the original alpha at boundaries shared by the replacement parts.
    model = rig["model"]
    parts = {p["id"]: p for p in model["geometry"]["parts"]}
    def without(ids):
        result = np.array(neutral)
        for name in ids:
            x, y, X, Y = parts[name]["bounds"]
            alpha = np.asarray(decode(model["textures"][name]))[:, :, 3]
            dst = result[y:Y, x:X, 3]
            dst[:] = np.maximum(0, dst.astype(int)-alpha)
        return Image.fromarray(result)

    arms = rig["link"]["arms"]["layers"]
    legs = rig["link"]["legs"]["layers"]
    def piece(group, key):
        part = group[key]
        im = decode(part["url"], part["sha256"])
        x, y, X, Y = part["bounds"]
        require(im.size == (X-x, Y-y))
        return im, (x, y)

    def behind(base, group, name):
        layer = Image.new("RGBA", neutral.size)
        layer.paste(*piece(group, name))
        return Image.alpha_composite(layer, base)

    torso = without(["HandL", "CuffL", "BreathShoulderL"])
    pack.add("torsoWave", half(behind(torso, arms, "SeamL")))
    origins = []
    for key in ["UpperL", "ForeL", "RestL", "PalmL", "BandL"]:
        im, origin = piece(arms, key)
        pack.add(key, im)
        origins.extend(origin)
    pack.meta["arms"] = origins + list(parts["Collar"]["bounds"][:2])
    pack.add("cape", decode(model["textures"]["Collar"]))
    trunk = without([key+s for s in "LR" for key in ("Thigh", "Calf", "Boot", "BootLip")])
    pack.add("torsoFront", half(behind(trunk, legs, "UnderSkirt")))
    origins = []
    for key in ["StrideL", "StrideR", "ShortsFront"]:
        im, origin = piece(legs, key)
        pack.add(key, im)
        origins.extend(origin)
    pack.meta["legs"] = origins + [0, 0]


WP02 = "640b1bf72ad4c09026760baf54eb6a9ce828fc0fbe52b35fd7f848c4dfcab5b7"


def books(pack, root):
    for motion in (work_motion.BASE, work_motion.WORK):
        spec = work_motion.MotionPackage(SimpleNamespace(root=root), motion)
        data = plistlib.loads((root / (motion.digest + ".plist")).read_bytes())
        spec.validate_content(data, None)
        entries = work_motion.image_sources(data["spec"])
        for entry, png in zip(entries, data["images"], strict=True):
            pack.add(entry["sha256"], half(image(png)))
        pack.meta[motion.outfit] = [[step["sha256"], step["ms"]] for step in data["spec"]["phases"]]

    reading = (root / "qiguang-work-reading-c03-wp02-read-raw.png").read_bytes()
    require(sha(reading) == WP02)
    pack.add(WP02, half(image(reading)))
    # Return to WP01 before the original 14-step closure.
    work = pack.meta["work"]
    work[:0] = [work[0], [WP02, 2800]]


# Pin both approved, unrestricted Lab29 exports. The pack never reads sibling
# files unless the caller explicitly supplies the second export.
STAR = "e09eaa37b0cc60c43acd793dc0b556365c725daa7274cadbe3fe96bebcaea7b3"
GROUP = "8371b33e6cd3be15787dfa26190430e92c96fecbe899d2c554eff4e4cad0cbee"


def accessories(pack, doc, other):
    from PIL import ImageChops, ImageFilter

    def decode(url):
        return image(base64.b64decode(url.split(",", 1)[1], validate=True))

    rig = doc["rig"]
    model = rig["model"]
    parts = {p["id"]: p["bounds"] for p in model["geometry"]["parts"]}
    # Use the original part coverage for motion weights. Feather the influence
    # outside silhouettes so displaced hair carries its own antialiasing.
    masks = []
    for names in (("FringeCrown", "FringeR", "FringeL", "Ahoge"),
                  ("SideLockR", "SideLockL", "InnerLockR", "InnerLockL"), ("NapeHair",)):
        mask = Image.new("L", (1086, 1448))
        for name in names:
            layer = Image.new("L", mask.size)
            layer.paste(decode(model["textures"][name]).getchannel("A"), parts[name])
            mask = ImageChops.lighter(mask, layer)
        masks.append(mask.resize((543, 724)).crop((0, 0, 543, 480)).filter(ImageFilter.GaussianBlur(6)))
    pack.add("hair", Image.merge("RGB", masks))
    if not other:
        pack.meta["colors"] = False
        return
    raw = other.read_bytes()
    require(sha(raw) == GROUP)
    group = json.loads(raw[81:])
    require(group["rig"] == rig)
    variants = [doc["variant"], group["variant"]]
    require([set(v["textures"]) for v in variants] == [{"Star"}, {"Star", "Charm", "Ribbon"}])
    views = {"left"} | {f"out{i}" for i in range(31)} | {f"in{i}" for i in range(7, 43)}
    require(all(set(v["views"]) == views for v in variants))
    pack.meta.update(colors=True, group=GROUP)

    def pair(name, patches):
        w, h = patches[0].size
        atlas = Image.new("RGBA", (w, h*2))
        for i, patch in enumerate(patches):
            require(patch.size == (w, h))
            atlas.paste(patch, (0, i*h))
        pack.add("ice"+name, atlas)

    # Preserve the per-frame originals, including alpha, around the edited
    # artwork. Only a local crop per palette enters the texture pool.
    box = (325, 125, 475, 290)
    layers = []
    for variant in variants:
        patch = Image.new("RGBA", (300, 330))
        for name in ("Ribbon", "Charm", "Star"):
            if name not in variant["textures"]:
                continue
            old = np.array(decode(model["textures"][name]))
            new = np.array(decode(variant["textures"][name]))
            require(np.array_equal(old[:, :, 3], new[:, :, 3]))
            new[np.all(old == new, axis=2), 3] = 0
            x, y = parts[name][:2]
            patch.alpha_composite(Image.fromarray(new), (x-650, y-250))
        layers.append(patch.resize((150, 165), Image.Resampling.LANCZOS))
    for key, (start, size, _, w, h) in list(pack.images.items()):
        if (w, h) != (543, 724) or key.startswith("right") or key == "original":
            continue
        base = image(pack.data[start:start+size]).crop(box)
        patches = []
        for layer in layers:
            patch = Image.composite(layer, base, layer.getchannel("A"))
            patch.putalpha(base.getchannel("A"))
            patches.append(patch)
        pair(key, patches)

    for view in sorted(views):
        left = view == "left"
        route = "in" if view.startswith("in") else "out"
        source = rig["left"]["original"] if left else rig["bank"][route][int(view[len(route):])]
        original = decode(source)
        crop = (230, 115, 405, 295) if left else (290, 125, 490, 320)
        patches = []
        for variant in variants:
            edited = decode(variant["views"][view])
            require(edited.size == original.size and edited.getchannel("A").tobytes() ==
                    original.getchannel("A").tobytes())
            diff = ImageChops.difference(original.convert("RGB"), edited.convert("RGB")).getbbox()
            if left:
                edited = half(edited)
                diff = ImageChops.difference(half(original).convert("RGB"), edited.convert("RGB")).getbbox()
            require(all(a < b < c < d for a, b, c, d in zip(crop[:2], diff[:2], diff[2:], crop[2:])))
            patches.append(edited.crop(crop))
        pair("original" if left else view, patches)


def main(source, root, output, other=None):
    raw = source.read_bytes()
    require(raw[:16] == b"AVATAR-STUDIO/1\n" and sha(raw[81:]).encode() == raw[16:80])
    require(sha(raw) == STAR)
    doc = json.loads(raw[81:])
    pack = Archive()
    pack.meta["source"] = sha(raw)
    charts = json.load(sys.stdin)
    require(charts["digest"] == pack.meta["source"])
    neutral = face(pack, root, doc["rig"], charts["lips"])
    body(pack, doc, charts, neutral)
    books(pack, root)
    accessories(pack, doc, other)
    pack.write(output)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
