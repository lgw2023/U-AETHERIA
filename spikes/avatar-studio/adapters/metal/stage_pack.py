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
import natural_idle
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


def face(pack, root, rig, lips):
    for outfit in ("base", "work"):
        spec = expressions.ExpressionPackage(SimpleNamespace(root=root), outfit)
        record = plistlib.loads((root / (spec.identity + ".plist")).read_bytes())
        spec.validate_content(record, None)
        for key, data in record["images"].items():
            pack.add(outfit + key, half(image(data)))
            if outfit == "base" and key == "E02":
                neutral = image(data)
    blink = (root / natural_idle.NAME).read_bytes()
    require(sha(blink) == natural_idle.RUNTIME_DIGEST)
    frames = plistlib.loads(blink)["images"]
    profile = rig["profile"]
    require(profile["recipe"] == rig["link"]["base"] and len(profile["eyes"]) == 2)
    # eyelid.mjs neutral opening. Store only the registered edit area. During a
    # blink use R03's original ink within that mask, never a second whole face.
    eyes = Image.new("RGBA", (504, 160 * 11))
    for e in profile["eyes"]:
        x, y, X, Y = e["box"]
        require(300 <= x < X <= 804 and 532 <= y < Y <= 692)
        shape = (Y-y, X-x)
        def plane(key, channels=4):
            raw = base64.b64decode(e[key], validate=True)
            return np.frombuffer(raw, np.uint8).reshape(*shape, channels)
        edit, gate = plane("edit", 1), plane("gate", 1)
        require(np.all((gate == 0) | (edit != 0)))
        iris = plane("iris").astype(float)
        iris[:, :, :3] *= iris[:, :, 3:] / 255
        def globe(p):
            return p[:, :, :3] + (1 - p[:, :, 3:] / 255) * plane("sclera")[:, :, :3]
        weight = (1-plane("upper")[:, :, 3:]/255) * (1-plane("lower")[:, :, 3:]/255)
        for i in range(11):
            if i < 9:
                u = np.clip(np.arange(X-x) - (i-4)*profile["limits"][0]*e["gain"][0]/4, 0, X-x-1)
                lo = u.astype(int)
                delta = (u-lo)[None, :, None]
                moved = iris[:, lo]*(1-delta) + iris[:, np.ceil(u).astype(int)]*delta
                rgb = plane("base")[:, :, :3] + (globe(moved)-globe(iris))*weight
                pixels = np.dstack([np.clip(rgb.round(), 0, 255), (gate != 0)*255]).astype(np.uint8)
            else:
                pixels = np.array(image(frames["B01" if i == 9 else "B02"]).crop(e["box"]))
                pixels[:, :, 3] *= edit[:, :, 0] != 0
            eyes.paste(Image.fromarray(pixels), (x-300, y-532+i*160))
    pack.add("eyes", eyes)
    require(len(lips) == 34)
    mouth = Image.new("RGBA", (17*80, 80))
    for i, data in enumerate(lips):
        mouth.paste(Image.frombytes("RGBA", (80, 40), base64.b64decode(data)), (i%17*80, i//17*40))
    pack.add("mouth", mouth)
    return neutral


def main(source, root, output):
    raw = source.read_bytes()
    require(raw[:16] == b"AVATAR-STUDIO/1\n" and sha(raw[81:]).encode() == raw[16:80])
    doc = json.loads(raw[81:])
    pack = Archive()
    pack.meta["source"] = sha(raw)
    charts = json.load(sys.stdin)
    face(pack, root, doc["rig"], charts["lips"])
    pack.write(output)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
