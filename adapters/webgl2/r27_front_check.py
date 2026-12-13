"""Read back actual layers and check an independent NumPy face composite."""

import numpy as np
from adapters.loco.r25_idle import apply
from adapters.loco.r27_context import Context
from adapters.loco.turn_parts import bilinear
from .r26_front_check import Raster, verify, arguments, builder, s, r26_arm
from .r27 import Front, bind_face


def local(c, native, base, tex):
    def mask(x, y, left, r, t, b):
        def ramp(d):
            return s.smooth(np.clip(1 + d / 3, 0, 1))

        return ramp(x - left) * ramp(r - x) * ramp(y - t) * ramp(b - y)

    x, y = native.T
    region = (x > 332) & (x < 778) & (y > 477) & (y < 554)
    pts = native[region]
    x, y = pts.T
    left = x > 550
    h, k, f, g = base["brows"]
    form = np.where(left, f, g)
    t = np.clip(np.where(left, (x - 610) / 152, (x - 341) / 147), 0, 1)
    height = np.where(left, h, k)
    dy = 6 * height + form * (
        4.6 * np.sin(np.pi * t) + 4 * (np.where(left, 1 - t, t) - 0.5)
    )
    p = pts - [304, 464]
    paint = bilinear(tex, p)
    s.over(paint, bilinear(tex, p + np.column_stack((np.zeros(len(x)), 96 + dy))))
    s.over(paint, bilinear(tex, p + [0, 192]))
    strength = mask(
        x, y, np.where(left, 604, 337), np.where(left, 767, 490), 483, 547
    ) * np.minimum(1, 6 * (abs(height) + abs(form)))
    c[region] = s.resolved(c[region], paint, strength[:, None])
    lip = base["lipUp"][0]
    if lip:
        x, y = native.T
        region = (x > 515) & (x < 592) & (y > 705) & (y < 742)
        pts = native[region]
        key = 16 * (lip + 1)
        p = pts - [514, 704] + [0, 288 + 40 * int(key)]
        ink = bilinear(tex, p)
        if key != int(key):
            ink = s.resolved(ink, bilinear(tex, p + [0, 40]), key - int(key))
        strength = mask(*pts.T, 520, 588, 710, 735) * min(1, 16 * abs(lip))
        c[region] = s.resolved(c[region], ink, strength[:, None])


class Probe(Raster, Front):
    def features(self, c, native, base):
        if "brows" in base:
            local(c, native, base, self.texture(self.spec["face27"]))
        super().features(c, native, base)

    def pose(self, q, origin, *, clip, t, face=None, exit_at=None):
        frame = super().pose(q, origin)
        m = Context(self.clips)
        if clip != "Idle":
            assert m.request_clip(clip, 1, 1, 1, True) == "accepted"
        if face:
            assert m.request_clip(face, 1, 2, 1, True) == "accepted"
        if exit_at:
            m.advance(exit_at)
            assert m.request_clip(clip[:-5] + "Exit", 1, 3, 1, True) == "exiting"
        m.advance(t - (exit_at or 0))
        frame["motion"] = m.label()
        frame["channels"] = v = m.pose()
        apply(frame, v)
        r26_arm.apply(self, frame, v)
        bind_face(frame, v)
        return frame


def run():
    def build(*args, **kw):
        r, c, _, __, reg = builder(*args, **kw)
        return [Probe(r, c, reg, front=args[0])]

    model, args = arguments(build)
    cases = []
    for clip, face, exit_at, times in [
        ("Idle", None, None, [0, 0.9, 2.24]),
        (
            "Idle",
            "Smile",
            None,
            [0.03, 0.09, 0.16, 0.23, 0.31, 0.35, 0.92, 2.19, 2.24, 2.33],
        ),
        ("Idle", "Focused", None, [0.12, 0.26, 0.35, 0.76, 2.24]),
        (
            "WaveL",
            "Smile",
            None,
            [0, 0.14, 0.28, 0.61, 0.74, 1.11, 1.61, 2.24, 2.63, 2.82, 2.99, 3.06],
        ),
        (
            "ListenEnter",
            None,
            None,
            [0, 0.21, 0.47, 0.86, 1.42, 2.24, 3.18, 3.82, 4.21, 4.61, 4.92],
        ),
        (
            "ThinkEnter",
            None,
            None,
            [
                0,
                0.09,
                0.24,
                0.42,
                0.73,
                1.12,
                1.4,
                1.58,
                1.93,
                2.19,
                2.24,
                2.33,
                2.7,
                3.59,
                4.37,
                4.38,
                4.56,
                4.94,
                5.27,
                5.48,
                5.58,
            ],
        ),
        ("ThinkEnter", None, 1.85, [1.85, 2.2, 2.58, 2.97, 3.05]),
        ("ListenEnter", None, 1.75, [2.16, 2.85]),
        ("acknowledge", None, None, [0.28, 0.43, 1.04]),
    ]:
        for t in times:
            cases.append(
                (
                    "focus",
                    clip,
                    0,
                    s.ORIGIN,
                    dict(clip=clip, t=t, face=face, exit_at=exit_at),
                    0,
                )
            )
    verify(model, args, cases)


if __name__ == "__main__":
    run()
