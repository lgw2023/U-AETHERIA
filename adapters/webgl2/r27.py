# Public history archive. Ellipses replace local character registration data.
"""Opt-in E02 brow planes and local mouth ink, on the R26 front lease."""

from io import BytesIO
from pathlib import Path
import os

import numpy as np
from PIL import Image

from adapters.loco.r26_motion import checked, library
from adapters.loco.r27_context import Context, THINK
from adapters.loco.turn_parts import premultiply
from .r26 import Front as Base, MotionLease, Turn as BaseTurn
from adapters.loco import r27_art

SOURCES = {
    "import/qiguang-face.psd": "bea2f70b1e95d16e07b7505ff874c1abf6f58039d9995c0bea6f524aaa4383ea",
    "references/E01.png": "0642d700cfec4f20051bf3ef2044a9b25014dca7fa069e947c8e8ac8fc628e3a",
    "references/E02.png": "e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63",
    "references/E07.png": "a95f205ef8415ee9625cd0896d4b0f0d0a3af654ab6e479ff502b7c1eacc2c34",
}


def lip_keys(plates, skin):
    # 80x40 native crop. Follow the painted centre of each column, retaining
    # the original vertical ink profile. Grow new corners from E01 at 1:1.
    # Never stretch the closed seam to the width of the smile.
    y, x = np.indices((40, 80))

    def stroke(image):
        darkness = np.maximum(0, 198.0 - image[..., 1])
        count = darkness.sum(0)
        used = count > 0
        line = np.interp(x[0], x[0, used], (darkness * y).sum(0)[used] / count[used])
        return line

    neutral = plates["E02"]
    center = stroke(neutral)
    keys = []
    for i in range(-16, 17):
        amount = abs(i) / 16
        goal = plates["E01" if i > 0 else "E07"]
        target = stroke(goal)
        line = center * (1 - amount) + target * amount

        def pen(image, path):
            row = (y + path - line).clip(0, 38.99)
            lo = row.astype(int)
            blend = (row - lo)[..., None]
            return image[lo, x] * (1 - blend) + image[lo + 1, x] * blend

        a = pen(neutral, center)
        b = pen(goal, target)
        if i > 0:
            edge = np.clip((14 + 15 * amount - np.abs(x - 40)) / 2 + 0.5, 0, 1)[
                ..., None
            ]
            # Transition the centre first. The original E01 stroke is
            # revealed outward with a soft tip on the E02 backing.
            weight = min(1, amount * 2)
            b = skin * (1 - edge) + b * edge
        else:
            weight = amount
        keys.append(np.rint(a * (1 - weight) + b * weight).astype("uint8"))
    return np.vstack(keys)


def atlas(root):
    from psd_tools import PSDImage

    def read(name):
        return BytesIO(checked(root / name, SOURCES[name]))

    doc = PSDImage.open(read("import/qiguang-face.psd"))
    layers = {layer.name: layer for layer in doc.descendants()}
    stage = layers["Stage"].topil()
    out = Image.new("RGBA", ...)
    out.paste(stage.crop((304, 464, 816, 560)))
    for row, group in enumerate(("Brow", "Fringe"), 1):
        for side in "LR":
            layer = layers[group + side]
            out.paste(layer.topil(), (layer.left - 304, layer.top - 464 + row * 96))
    crop = (514, 704, 594, 744)
    refs = {
        k: np.array(
            Image.open(read("references/" + k + ".png")).convert("RGBA").crop(crop)
        )
        for k in ("E01", "E02", "E07")
    }
    out.paste(Image.fromarray(lip_keys(refs, np.array(stage.crop(crop)))), (0, 288))
    return premultiply(np.array(out)).astype("f")


def bind_face(frame, values):
    base = next(layer["base"] for layer in frame["layers"] if layer["id"] == "head")
    base["brows"] = values["face"][:4]
    base["lipUp"] = [values["face"][4], values.get("up", 0)]


class Lease(MotionLease):
    requests = Context.commands
    controller = Context

    def sample(self, msg):
        data = super().sample(msg)
        if "channels" in data:
            bind_face(data["frame"], data["channels"])
            data["cue"] = self.motion.cue
            data["expression"] = self.motion.override
        return data


class Front(Base):
    page = "r27.html"
    face_atlas = staticmethod(atlas)
    lease = Lease

    def __init__(self, *args, front, **kwargs):
        super().__init__(
            *args,
            front=front,
            psd=Path(os.environ["WAVE_PSD"]),
            motions=Path(os.environ["MOTION_ROOT"]),
            **kwargs,
        )
        self.clips.update(library(Path(os.environ["MOTION_ROOT"]), THINK))
        self.spec["art"].update(THINK, face=SOURCES)
        self.spec["face27"] = self.image(
            "C03.Brows.Lip", self.face_atlas(Path(os.environ["FACE"]))
        )


class Turn(BaseTurn):
    page = "r27-turn.html"

    def __init__(self, rig, *args, **kw):
        stats = r27_art.register(rig)
        super().__init__(rig, *args, **kw)
        self.spec.update(turn27=True, registration27=stats, landmarks27=r27_art.PAIRS)
