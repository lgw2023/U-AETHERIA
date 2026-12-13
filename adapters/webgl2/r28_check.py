"""R28 readback against the independent front triangle raster and R27 packets."""

from pathlib import Path
import os, json
import numpy as np
from adapters.loco.r28_speech import Speech
from adapters.loco.r25_idle import apply
from .r26_front_check import Raster, verify, arguments, builder, s, r26_arm
from .r27_front_check import local, bilinear
from .r27 import bind_face
from .r28 import Front, bind


class Probe(Raster, Front):
    def features(self, c, native, base):
        if "brows" in base:
            tex = self.texture(self.spec["face27"])
            local(c, native, base, tex)
            a, f = base["mouth28"]
            if a:
                x, y = native.T
                region = (x > 515) & (x < 592) & (y > 705) & (y < 742)
                points = native[region]
                x, y = points.T
                mask = np.ones_like(x)
                for d in (x - 520, 588 - x, y - 710, 738 - y):
                    mask *= s.smooth(np.clip(1 + d / 3, 0, 1))
                ink = 0
                for i in range(1, 17):
                    for j in range(17):
                        w = max(0, 1 - abs(i - max(1, a * 16))) * max(
                            0, 1 - abs(j - (f + 1) * 8)
                        )
                        if w:
                            p = (
                                points
                                - [514, 704]
                                + [80 * (j % 6), 1608 + 40 * (17 * (j // 6) + i)]
                            )
                            ink = ink + w * bilinear(tex, p)
                c[region] = s.resolved(c[region], ink, mask[:, None] * min(1, 16 * a))
        super().features(c, native, base)

    def pose(
        self, q, origin, *, clip, t, face=None, exit_at=None, axes=None, cut=False
    ):
        frame = super().pose(q, origin)
        m = Speech(self.clips)
        if clip != "Idle":
            assert m.request_clip(clip, 1, 1, 1, True) == "accepted"
        if face:
            assert m.request_clip(face, 1, 2, 1, True) == "accepted"
        if exit_at:
            m.advance(exit_at)
            assert m.request_clip(clip[:-5] + "Exit", 1, 3, 1, True) == "exiting"
        if axes:
            assert (
                m.receive(
                    dict(
                        serial=m.serial,
                        generation=1,
                        time=t,
                        open=axes[0],
                        form=axes[1],
                    ),
                    1,
                )
                == "sampled"
            )
        m.advance(t - (exit_at or 0))
        if cut:
            assert m.request_clip("EndSpeech", 1, 3, 1, True) == "interrupted"
        frame["motion"] = m.label()
        frame["channels"] = v = m.pose()
        apply(frame, v)
        r26_arm.apply(self, frame, v)
        bind_face(frame, v)
        bind(frame, v)
        return frame


def run():
    def build(*args, **kw):
        r, c, _, __, reg = builder(*args, **kw)
        return [Probe(r, c, reg, front=args[0])]

    model, args = arguments(build)
    cases = []
    prior = Path(os.environ["R27"]) / "accepted/front"
    for i in range(72):
        d = json.loads((prior / f"{i}.json").read_bytes())
        cases.append({k: d[k] for k in ("clip", "t", "face", "exit_at")})
    for face in (None, "Smile"):
        for a, f in [
            (0, 0),
            (0.025, 0),
            (0.066, 0.07),
            (0.165, -0.12),
            (0.34, 0.23),
            (0.55, 0),
            (0.77, 0.3),
            (1, 1),
            (0.47, -1),
            (1, -1),
            (0.88, -0.64),
        ]:
            cases.append(dict(clip="Speech", face=face, axes=[a, f], t=2.24))
        cases.append(dict(clip="Speech", face=face, axes=[0.8, 0], t=2.24, cut=True))
    for t in (0.58, 1.12, 1.72, 2.24, 2.45, 2.98, 3.53, 4.65):
        cases.append(dict(clip="Timeline", t=t))
    verify(model, args, [("focus", c["clip"], 0, s.ORIGIN, c, 0) for c in cases])


if __name__ == "__main__":
    run()
