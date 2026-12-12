# Public history archive. Ellipses replace local character registration data.
"""R21 private GPU binding. The pose service never samples the source images."""

import hashlib
import numpy as np

from . import r20


def rgba8(data):
    """Only accept data reconstructed exactly by the native byte product LUT."""
    a = data[..., 3:]
    c = np.rint(data[..., :3] * 255 / np.maximum(a, 1))
    if not (
        np.array_equal(a, a.round())
        and (c >= 0).all()
        and (c <= 255).all()
        and (a >= 0).all()
        and (a <= 255).all()
        and np.array_equal(
            (c.astype(float) * (a.astype(float) / 255)).astype("f"), data[..., :3]
        )
    ):
        raise ValueError("Not losslessly encodable")
    return np.concatenate([c, a], axis=2).astype("uint8")


class Model(r20.Model):
    revision = "r21"

    @staticmethod
    def lattice(dst, a, b, depth=(0, 0)):
        return np.vstack(
            [np.dstack([dst, np.broadcast_to(depth, dst.shape)]), np.dstack([a, b])]
        )

    def __init__(self, *args):
        super().__init__(*args)
        self.spec["binding"] = dict(
            version="studio.projection/21.1",
            stage=self.spec["stage"],
            origin=r20.s.ORIGIN,
            references=[
                "views",
                "seams",
                "order",
                "curves",
                "surfaces",
                "tracks",
                "patch",
            ],
            depth=dict(locks=[-3, -2], lining=-3, tie=1e-6),
            transition=[0.51, 0.57, 0.64],
            collarRange=[45, 27, 218, 85],
            collar=...,
            profile=dict(
                slot=self.spec["seams"]["curves"]["slot"],
                window=[335, 270, 395, 321],
                root=272,
                tip=319,
                axis=9,
            ),
        )
        self.patch["forelock"]["wide"] = True
        self.spec["table"] = self.image(
            "byte-products",
            (np.arange(256)[:, None] / 255 * np.arange(256)).astype("f"),
        )

    def image(self, name, data):
        if data is None or data.ndim < 3 or data.shape[2] != 4:
            return super().image(name, data)
        h, w, _ = data.shape
        box = [0, 0, w, h]
        if name == "lining.L":
            # Surface.inverse interpolates between the registered knots and
            # clamps outside them. Include neighbours for both filter axes.
            src = r20.strip(np.array(r20.s.SLEEVE_UV)) * 4
            box = [
                *np.floor(src.min((0, 1)) - 2).astype(int),
                *np.ceil(src.max((0, 1)) + 3).astype(int),
            ]
        elif name == "head.1" and h == 2336:
            # G03 Y = (v - 42) / .196. Source rows 148..448,
            # residual <= 7, profile jaw lift <= 25. Keep extra support
            # for filtering, underlay, fan and fractional stage offsets.
            box = [0, 400, w, 2250]
        x, y, r, b = box
        assert 0 <= x < r <= w and 0 <= y < b <= h
        pixels = rgba8(data[y:b, x:r])
        raw = pixels.tobytes()
        key = hashlib.sha256(raw).hexdigest()
        rec = self.spec["textures"].setdefault(
            key,
            dict(
                shape=pixels.shape,
                sha256=key,
                uses=[],
                source=data.shape,
                box=box,
                encoding="straight-rgba8",
            ),
        )
        assert rec["shape"] == pixels.shape and rec["box"] == box
        rec["uses"].append(name)
        self.blobs.setdefault(key, raw)
        return key

    def pose(self, *args, **kw):
        frame = super().pose(*args, **kw)
        for layer in frame["layers"]:
            for p in layer["passes"]:
                if p["op"] == "profile":
                    # Native-x comparisons must survive the limit as the
                    # seam approaches an integer from either direction.
                    rule = self.spec["binding"]["profile"]
                    y = np.arange(rule["window"][1], rule["window"][3])
                    keys = self.h.keys
                    start = r20.s.resolved(keys[1], keys[2], p["u"])[:, rule["axis"], 0]
                    delta = np.interp(
                        y, keys[2][:, 0, 1], start - keys[2][:, rule["axis"], 0]
                    )
                    slot = np.interp(y, *np.array(rule["slot"]).T).astype("f")
                    p["cut"] = np.floor(slot + delta) + 1
        return frame
