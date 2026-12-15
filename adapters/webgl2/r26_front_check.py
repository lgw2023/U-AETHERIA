"""Offline paired witness. Reconstruct front triangles and eye composites in NumPy."""

from functools import lru_cache
import os
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import zstandard
from adapters.loco.r26_motion import Motion
from adapters.loco.r25_idle import apply
from adapters.loco.turn_parts import premultiply, bilinear
from adapters.loco.registration_flow import sample_raster
from .r20_check import arguments, builder, encode, hardware, pair, s
from .r26 import Front, r26_arm


def expression(original, uv, eyes, values, up=0):
    blink, gaze = values
    mask = ((uv > 1) & (uv < [510, 174])).all(axis=1)
    p = uv[mask]
    if not len(p):
        return
    centre = np.where(p[:, 0] < 250, 90, 88)
    lid = p.copy()
    lid[:, 1] = centre + (p[:, 1] - centre - 2 * blink) / (1 - 0.94 * blink)

    def part(row, pts=p):
        c = bilinear(eyes, pts + [0, 176 * row])
        c[(pts[:, 1] < 1) | (pts[:, 1] > 174)] = 0
        return c

    white = part(1, lid)
    iris = part(2, p - [2.5 * gaze, -up]) * white[:, 3:] / 255
    s.over(white, iris)
    s.over(white, part(3, lid))
    face = part(0)
    s.over(face, white * (1 - blink**4))
    s.over(face, part(4) * blink**2)
    old = original[mask].copy()
    s.over(old, face)
    s.over(old, part(5))
    original[mask] = s.resolved(original[mask], old, min(1, 5 * blink + 4 * abs(gaze)))


class Raster:
    @lru_cache(None)
    def texture(self, key):
        shape = self.spec["textures"][key]["shape"]
        return premultiply(
            np.frombuffer(self.blobs[key], np.uint8).reshape(shape)
        ).astype("f")

    def paint(self, base, target, *args):
        part = self.patch[base["key"]]
        triangles = np.reshape(self.spec["indices"][part["indices"]], (-1, 3))
        points = base["xy"]
        height, width = target.shape[:2]
        if (width, height) != (564, 728):
            points = (points + .5) * [width / 564, height / 728] - .5
        # R21 front-only packet. No second view except the palm blend.
        assert base["i"] == 0 and not base["back"]
        uv = part["pairs"][0]["uv"][:, :4]
        taken = np.zeros(target.shape[:2], bool)
        coords = np.zeros((*taken.shape, 4))
        for tri in triangles:
            dst = points[tri]
            left, top = np.floor(dst.min(0)).astype(int)
            right, bottom = np.ceil(dst.max(0)).astype(int) + 1
            yy, xx = np.mgrid[top:bottom, left:right]
            v = (np.stack([xx, yy], -1) - dst[0]) @ np.linalg.inv(dst[1:] - dst[0])
            keep = (v.min(-1) >= -1e-8) & (v.sum(-1) <= 1 + 1e-8) & ~taken[yy, xx]
            i, j = yy[keep], xx[keep]
            coords[i, j] = uv[tri[0]] + v[keep] @ (uv[tri[1:]] - uv[tri[0]])
            taken[i, j] = True
        registered = coords[taken].astype("f")
        xy = registered[:, :2]

        def image(i):
            xy = registered[:, 2 * i : 2 * i + 2]
            tex = self.texture(part["views"][i][0])
            # OpenCV selects its 1/32 phase path for five channels.
            pixels = np.dstack((tex, tex[..., 3]))
            if base["key"].startswith("WaveL."):
                # patch UV has a two-texel gutter outside the PSD crop.
                # GL fetch0 returns clear outside it, not edge replication.
                return sample_raster(np.pad(pixels, ((4, 4), (4, 4), (0, 0))), xy + 4)[
                    :, :4
                ]
            return sample_raster(pixels, xy)[:, :4]

        c = image(0)
        if base["u"]:
            from adapters.loco.multiview import sort_out_alpha

            v = s.smooth(base["u"])
            other = image(1)
            if v == 1:
                c = other
            else:

                def field(i):
                    tex = self.texture(part["views"][i][0])
                    uv = registered[:, 2 * i : 2 * i + 2]
                    return sample_raster(
                        np.dstack((tex, sort_out_alpha(tex[..., 3]))), uv
                    )[:, 4:5]

                a, b = field(0), field(1)
                d = a * (1 - v) + b * v
                left = (1 - v) / (1 + ((a - d) / 3) ** 2)
                right = v / (1 + ((b - d) / 3) ** 2)
                c = (c * left + other * right) / np.maximum(left + right, 1e-7)
                w = min(1, 10 * min(v, 1 - v))
                alpha = c[:, 3:]
                contour = (1 - w) * alpha + w * 255 * np.clip(d + 0.5, 0, 1)
                c *= np.divide(
                    contour, alpha, where=alpha > 1e-6, out=np.zeros_like(alpha)
                )
        self.features(c, xy + part["origins"][0], base)
        target[taken] = c

    def features(self, c, native, base):
        if any(base.get("expression", ())):
            expression(
                c,
                native - [304, 536],
                self.texture(self.spec["eyes25"]),
                base["expression"],
                base.get("lipUp", [0, 0])[1],
            )


class Probe(Raster, Front):
    def pose(self, q, origin, *, clip, t):
        frame = super().pose(q, origin)
        m = Motion(self.clips)
        if clip != "Idle":
            m.request_clip(clip, 1, 1, 1, True)
        m.advance(t)
        frame["motion"] = m.label()
        frame["channels"] = v = m.pose()
        apply(frame, v)
        r26_arm.apply(self, frame, v)
        return frame


def run():
    def build(*args, **kw):
        r, c, _, __, reg = builder(*args, **kw)
        return [
            Probe(
                r,
                c,
                reg,
                front=args[0],
                psd=Path(os.environ["WAVE_PSD"]),
                motions=Path(os.environ["MOTION_ROOT"]),
            )
        ]

    model, args = arguments(build)
    cases = []
    for clip, times in [
        ("Idle", [0, 0.9, 2.24]),
        ("acknowledge", [0.23, 0.44, 1.04]),
        (
            "WaveL",
            [
                0,
                0.07,
                0.18,
                0.38,
                0.56,
                0.62,
                0.64,
                0.65,
                0.66,
                0.68,
                0.7,
                0.72,
                0.74,
                0.78,
                0.81,
                0.88,
                1.11,
                1.36,
                1.61,
                1.87,
                2.1,
                2.35,
                2.5,
                2.56,
                2.58,
                2.6,
                2.63,
                2.65,
                2.67,
                2.69,
                2.71,
                2.74,
                2.85,
                3,
                3.06,
            ],
        ),
        (
            "ListenEnter",
            [
                0,
                0.04,
                0.31,
                0.62,
                0.64,
                0.65,
                0.66,
                0.68,
                0.93,
                1.22,
                1.42,
                2,
                2.8,
                3.55,
                3.82,
                4.06,
                4.28,
                4.58,
                4.92,
            ],
        ),
    ]:
        for t in times:
            cases.append(("focus", clip, 0, s.ORIGIN, dict(clip=clip, t=t), 0))

    verify(model, args, cases)


def verify(model, args, cases, canvas=(564, 728)):
    def save(i, stem, data, meta):
        stem.with_suffix(".zst").write_bytes(zstandard.compress(data, 1))
        stem.with_suffix(".meta").write_bytes(encode(meta))
        case = cases[i]
        frame = model.pose(0, s.ORIGIN, **case[4])
        draws = []
        for layer in frame["layers"]:
            assert not layer["passes"]
            draws.append((layer["id"], 0, layer["base"]["xy"], 0))
        from functools import partial

        tracks = {
            item["id"]: SimpleNamespace(sample_into=partial(model.paint, item["base"]))
            for item in frame["layers"]
        }
        ref = SimpleNamespace(
            renderer=SimpleNamespace(tracks=tracks),
            pose_parts=lambda *a, **kw: (draws, None),
        )
        result = pair(ref, case, stem, None, data, canvas=canvas)
        result.update(case[4], phase=frame["motion"], channels=frame["channels"])
        stem.with_suffix(".json").write_bytes(encode(result))
        print(
            i,
            case[4],
            result["final"]["peak"],
            result["final"]["a128"],
            result["components"],
            flush=True,
        )

    hardware(model, cases, args.out, "r21", False, save, canvas=canvas)
    import json

    for i in range(len(cases)):
        row = json.loads((args.out / f"{i}.json").read_text())
        for d in [row["final"], *row["layers"].values()]:
            assert not d["gt1"] and not d["a128"], (i, d)
        assert not any(row["components"]), i


if __name__ == "__main__":
    run()
