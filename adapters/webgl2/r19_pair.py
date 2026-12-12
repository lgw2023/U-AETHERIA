"""Scale-matched CPU reference for the two-chart local preview, including composition."""

from time import perf_counter
from pathlib import Path
import json, sys
import numpy as np
from .r19_cases import s, cloth, arguments, ramp


def domain(w, h, box):
    a, b, c, d = np.floor(
        np.asarray(box) * [w / 564, h / 728, w / 564, h / 728] + 0.5
    ).astype(int)
    y, x = np.mgrid[b:d, a:c].astype("f")
    return np.s_[b:d, a:c], (x + 0.5) * 564 / w - 0.5, (y + 0.5) * 728 / h - 0.5


def render(track, panels, size, domains, u):
    w, h = size
    canvas = np.zeros((h, w, 4), "f")
    sl, x, y = domains[0]
    rows = cloth.pose_lining(45 + 45 * u)
    sx, sy = track.sheet.inverse(s.Surface(rows), x, y)
    socket = np.interp(u, [0, 0.5, 1], [425, 431, 440])
    dz = (y - socket) * 0.25 + (x - rows[1, 3]) * 0.045
    canvas[sl] = (
        s.sample(track.hidden, 4 * sx, 4 * sy) * np.clip(0.5 + dz, 0, 1)[..., None]
    )
    sl, x, y = domains[1]
    a, b = panels
    chart = s.Surface(s.resolved(a.rows, b.rows, u))
    cols = chart.sections(y[:, 0])
    interior = (
        ramp(x - cols[:, 3:4], 0, 4)
        * (1 - ramp(x - cols[:, 9:10], -4, 0))
        * (1 - ramp(y, 549, 553))
    )
    paint = []
    for i, src in enumerate(panels, 1):
        sx, sy = src.inverse(chart, x, y)
        if i == 1:
            inset = 0.76 * ramp(u, 0.09, 0.46) * (1 - ramp(y, 450, 480))
            sx += np.maximum(0, sx - 304) * inset / (1 - inset)
        else:
            hinge = cols[:, 7:8]
            base = src.sections(sy[:, 0])[:, 7:8]
            sx = np.where(x > hinge, base + (x - hinge), sx)
        paint.append(s.sample(track.cloth[i], *s.uv(track.patches[i], sx, sy)))
    s.over(canvas[sl], cloth.material(*paint, cloth.folded(u, cols, x, y), interior))
    return canvas


if __name__ == "__main__":
    directory = Path(sys.argv.pop())
    rig, args = arguments()
    track = rig.renderer.tracks["torso"].track
    panels = cloth.panels(track, 1)
    result = []
    for w, h in [(186, 248), (372, 496), (564, 728)]:
        domains = [
            domain(w, h, box) for box in [(247, 410, 385, 570), (175, 450, 368, 554)]
        ]
        elapsed = []
        errors = []
        for j in [-2, -1, *range(41)]:
            q = 60 + max(j, 0) / 4
            start = perf_counter()
            u = (rig.view_yaw("torso", q) - 45) / 45
            im = render(track, panels, (w, h), domains, u)
            duration = (perf_counter() - start) * 1000
            if j < 0:
                continue
            elapsed.append(duration)
            path = directory / f"{w}-{j}.rgba"
            if not path.exists():
                continue
            gpu = np.fromfile(path, "uint8").reshape(h, w, 4)[::-1]
            sel = (im[..., 3] > 0) | (gpu[..., 3] > 0)
            diff = np.abs(im - gpu).max(2)[sel]
            errors.append(
                dict(
                    yaw=q,
                    pixels=int(sel.sum()),
                    peak=float(diff.max()),
                    p95=float(np.percentile(diff, 95)),
                    gt4=int((diff > 4).sum()),
                    a128=int(((im[..., 3] >= 127.5) != (gpu[..., 3] >= 128)).sum()),
                )
            )
        assert len(errors) == 41
        result.append(
            dict(
                w=w,
                h=h,
                ms=elapsed,
                p95=float(np.percentile(elapsed, 95)),
                p50=float(np.median(elapsed)),
                frames=errors,
            )
        )
    (args.out / "pair.json").write_text(json.dumps(result, indent=2))
