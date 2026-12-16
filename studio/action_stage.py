"""Bind a checked local edit to registered textures without altering pose data."""
from base64 import b64decode, b64encode
from io import BytesIO
import re

import numpy as np
from PIL import Image

from . import model_edit
from .io import digest, read_json

PREFIX = "data:image/png;base64,"


def pixels(uri):
    if not uri.startswith(PREFIX):
        raise ValueError("动作素材需要内嵌 PNG")
    with Image.open(BytesIO(b64decode(uri[len(PREFIX):], validate=True)), formats=["PNG"]) as image:
        return np.array(image.convert("RGBA"))


def encode(rgba):
    stream = BytesIO()
    Image.fromarray(rgba).save(stream, "PNG", compress_level=1)
    return PREFIX + b64encode(stream.getvalue()).decode()


def transfer(image, mappings, deltas):
    """Sparse destination → source pixel correspondence. Preserve target coverage."""
    flat = image.reshape(-1, 4)
    for key in mappings.keys() & deltas.keys():
        rows = np.frombuffer(b64decode(mappings[key], validate=True), dtype="<u4").reshape(-1, 2)
        dest, source = rows.T
        change = deltas[key]
        if np.any(dest >= len(flat)) or np.any(source >= len(change)):
            raise ValueError("跨视角配准坐标越界")
        flat[dest, :3] = np.clip(flat[dest, :3] + change[source], 0, 255)
    return image


class ActionStage:
    def __init__(self, path, catalog):
        package = read_json(path.read_bytes())
        self.base = package["base"]
        entry = catalog.get(self.base[:24])
        if package["format"] != 1 or not entry or digest(entry["files"]["manifest.json"]) != self.base:
            raise ValueError("动作包与工坊模型不匹配")
        self.files = entry["files"]
        self.rig = package["rig"]
        self.slots = package["slots"]
        self.maps = package["maps"]
        self.parts = {p["id"]: p for p in read_json(self.files["geometry.json"])["parts"]}
        for key in self.slots:
            self.layer(key)

    def layer(self, key):
        """Match the actual registered source, including semi-transparent edges."""
        source = self.parts[key]
        x, y = self.slots[key]
        padded = pixels(self.rig["model"]["textures"][key])
        with Image.open(BytesIO(self.files[source["texture"]])) as image:
            original = np.asarray(image.convert("RGBA"))
        h, w = original.shape[:2]
        crop = padded[y:y+h, x:x+w]
        if min(x, y) < 0 or not np.array_equal(original, crop):
            raise ValueError("动作原始裁片不匹配 " + key)
        return padded, crop

    def variant(self, folder, revision):
        record = model_edit.load(folder / self.base, revision)
        data = model_edit.resolve(self.files, record)
        if not data["patches"]:
            raise ValueError("没有已保存的替换部件")
        missing = data["patches"].keys() - self.slots.keys()
        if missing:
            raise ValueError("动作包未绑定部件 " + ", ".join(sorted(missing)))
        textures, deltas, views = {}, {}, {}
        for key, value in data["patches"].items():
            padded, crop = self.layer(key)
            patch = pixels(PREFIX + value)
            deltas[key] = (patch.astype(np.int16) - crop).reshape(-1, 4)[:, :3]
            crop[:] = patch
            textures[key] = encode(padded)
        for name, rules in self.maps.items():
            if not rules.keys() & deltas.keys():
                continue
            if name == "left":
                uri = self.rig["left"]["original"]
            else:
                match = re.fullmatch(r"(in|out)([0-9]+)", name)
                if not match:
                    raise ValueError("未知动作视图")
                uri = self.rig["bank"][match[1]][int(match[2])]
            views[name] = encode(transfer(pixels(uri), rules, deltas))
        return dict(base=self.base, revision=revision, name=data["name"], selected=data["selected"],
                    textures=textures, views=views)
