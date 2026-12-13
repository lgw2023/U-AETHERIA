"""Independent forward integration oracle and non-character WebGL2 exercise."""
import json
from pathlib import Path
import sys

import numpy as np

from .fixture import shrink
from .probe import read_frame, run


def forward(tile, pose):
    """Project each closed source cell into destination space, split at seam."""
    base, oral, upper, flags, lower, skin = tile['planes'][:6]
    h, w, _ = base.shape
    result = base.astype(float)
    diag = np.zeros((h, w, 8))
    retreat = tile['trace'].astype(float)
    s = pose[2]*retreat
    result += s[:, :, None]*(skin.astype(float)-base)
    diag[:, :, 5] = s
    diag[:, :, 7] = retreat > 0
    band = (flags[:, :, 0] != 0) & (retreat == 0)
    for x in np.flatnonzero(band.any(0)):
        rows = np.flatnonzero(band[:, x])
        mid, up, down, taper = map(float, tile['columns'][x])
        t, b = mid-up*pose[0], mid+down*pose[1]
        edges = np.arange(rows[0], rows[-1]+2)-.5
        def overlap(start, end):
            return np.maximum(0, np.minimum(edges[1:, None], end)
                              - np.maximum(edges[:-1, None], start))
        # Project split source boundaries with endpoint interpolation, without
        # depending on the inverse sampling code or a bounded footprint loop.
        mass = np.zeros((len(rows), len(rows)))
        for j, (pin, edge) in enumerate([(edges[0], t), (edges[-1], b)]):
            projected = np.interp(edges, sorted([pin, mid]), sorted([pin, edge]))
            part = overlap(projected[:-1], projected[1:])
            diag[rows, x, j] = part.sum(1)
            mass += part
        diag[rows, x, 6] = mass @ (flags[rows, x, 3] > 0)
        radius = min(.65, .17*(b-t))
        u, l, dark = (overlap([t, b-radius, t+radius], [t+radius, b, b-radius])).T
        dark = dark+u*(1-taper)
        u = u*taper
        diag[rows, x, 2:5] = np.stack((u, l, dark), axis=1)
        diag[rows, x, 7] = diag[rows, x, :5].sum(1)
        result[rows, x] = (mass @ base[rows, x] + upper[rows, x]*u[:, None]
                           + lower[rows, x]*l[:, None] + oral[rows, x]*dark[:, None])
    return np.rint(result).astype('u1'), diag


def sample(num, den):
    y, x = np.indices((24, 36))
    p = np.zeros((10, 24, 36, 4), 'u1')
    base, oral, upper, flags, lower, skin, fixed = p[:7]
    base[:] = np.dstack((x*6, 220-y*8, y*5+x, 30+(x*13+y*17) % 226))
    seam = 11.25+1.2*np.sin(x/5)
    active = (x > 5) & (x < 30) & (y >= 3) & (y < 21)
    ink = active & (abs(y-seam) < .6)
    base[active, 3] = 255
    base[ink] = [19, 12, 61, 255]
    flags[active, 0] = 255
    flags[active & ~ink & (y < seam), 1] = 255
    flags[active & ~ink & (y >= seam), 2] = 255
    flags[ink, 3] = 255
    fixed[(x == 5) | (x == 30), 0] = 255
    oral[active] = [42, 8, 20, 255]
    upper[active] = [147, 55, 72, 255]
    lower[active] = [201, 78, 72, 255]
    trace = np.zeros_like(y, 'f')
    edge = (y == 2) & (x >= 9) & (x <= 22)
    flags[edge, :2] = 255
    base[edge, 3] = 255
    trace[edge] = .625
    skin[edge] = [250, 164, 91, 255]
    u = np.maximum(0, 1-((x[0]-17.5)/12.5)**2)
    columns = np.column_stack((seam[0], u*2, u**2*3.2, u)).astype('f')
    return dict(w=36, h=24, x=0, y=0, num=num, den=den, dx=0, dy=0,
                columns=columns, planes=p, trace=trace)


def case(out, num, den):
    tile = sample(num, den)
    work = shrink(tile['planes'][0], num, den)
    poses = [[[a, b, s]] for a in (0, .001, .5, 1) for b in (0, .37, 1) for s in (0, 1)]
    poses.append(poses[0])
    run(out, work, [tile], poses, kind='mouth')
    scores = []
    for i, (pose,) in enumerate(poses):
        canvas, ((native, bands, detail),) = read_frame(out, i, work, [tile], kind='mouth')
        expected, diag = forward(tile, pose)
        target = shrink(expected, num, den)
        def peak(a, b):
            return float(np.abs(a.astype(float)-b).max())
        score = [peak(native, expected), peak(canvas, target), peak(np.dstack((bands, detail)), diag)]
        assert max(score[:2]) <= 1 and score[2] < 1e-5, (pose, score)
        assert np.array_equal(canvas[:, :, 3], work[:, :, 3])
        assert any(pose) or not any(score[:2])
        scores.append(score)
    (out/'scores.json').write_text(json.dumps(scores))
    print(num, den, len(scores), np.max(scores, axis=0), 'PASS', flush=True)


if __name__ == '__main__':
    for n, d in [(1, 2), (2, 3), (3, 4), (1, 1)]:
        case(Path(sys.argv[1])/f'{n}-{d}', n, d)
