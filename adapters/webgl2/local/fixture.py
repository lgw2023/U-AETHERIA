"""Analytic, translucent elliptical aperture with no registered character inputs."""
import json
import sys
from pathlib import Path

import numpy as np

from .probe import run, read_frame


def shrink(q, num, den):
    # Independent integer microgrid integration. No overlap kernel shared with GPU.
    h, w = q.shape[:2]
    z = q.astype(float)
    z[:, :, :3] *= z[:, :, 3:]
    big = z.repeat(num, 0).repeat(num, 1)
    sums = big.reshape(h*num//den, den, w*num//den, den, 4).sum((1, 3))
    sums[:, :, :3] /= np.maximum(1, sums[:, :, 3:])
    sums[:, :, 3] /= den**2
    v = np.rint(sums).astype('u1')
    v[v[:, :, 3] == 0] = 0
    return v


def case(num, den, out):
    h, w = 36, 60
    y, x = np.indices((h, w))
    p = np.zeros((10, h, w, 4), 'u1')
    base, skin, _, mask, disc, clean, white, fixed, marks, _ = p
    base[:] = np.dstack((x*3, 211-y*3, x+y, (x*17+y*7) % 256))
    o = ((x-28)/20)**2+((y-17)/11)**2 < 1
    iris = (x-27)**2+(y-15)**2 < 9**2
    pupil = (x-27)**2+(y-15)**2 < 4**2
    glint = (x-22)**2+(y-11)**2 <= 2**2
    mask[o, :2] = 255
    skin[o] = [197, 49, 134, 255]
    disc[iris] = [26, 165, 87, 255]
    disc[pupil] = [9, 33, 55, 255]
    disc[glint] = [255, 255, 245, 255]
    marks[pupil, 0] = marks[glint, 1] = 255
    white[o] = [234, 228, 202, 255]
    clean[:] = disc
    fixed[:] = white
    base[o, :3] = np.where(iris[:, :, None], disc, white)[o, :3]
    top = o.argmax(0)
    bot = h-1-o[::-1].argmax(0)
    center = (top+bot)/2
    travel = center-top+2
    columns = np.column_stack([top, bot, center, travel])
    tile = dict(w=w, h=h, x=4, y=3, dx=5, dy=4, num=num, den=den, planes=p,
                trace=np.zeros_like(x), columns=columns)
    sl = np.s_[3:3+h*num//den, 4:4+w*num//den]
    work = np.full((h*num//den+8, w*num//den+8, 4), [36, 88, 124, 87], 'u1')
    work[sl] = shrink(base, num, den)
    poses = [[[t, dx, dy]] for t in (0, .25, .5, .75, 1)
             for dx, dy in [(0, 0), (-4.5, 2.75), (5, -4), (.125, -.375)]]
    poses.append(poses[0])
    run(out, work, [tile], poses)
    scores = []
    for i, ((t, dx, dy),) in enumerate(poses):
        canvas, ((native, diag),) = read_frame(out, i, work, [tile])
        # Evaluate the closed-form shape at each translated texel, then interpolate.
        moving = np.zeros_like(base, float)
        for a in (0, 1):
            for b in (0, 1):
                xx, yy = int(np.floor(dx))+a, int(np.floor(dy))+b
                weight = (1-abs(dx-xx))*(1-abs(dy-yy))
                moving += np.roll(disc, (yy, xx), (0, 1))*weight
        globe = moving[:, :, :3] + white[:, :, :3]*(1-moving[:, :, 3:]/255)
        gap = np.clip(y-top-travel*t+1, 0, 1)*np.clip(bot+1+(center-bot)*t-y, 0, 1)*o
        if t == 1:
            gap[:] = 0
        expected = base.copy()
        expected[o, :3] = np.rint((skin[:, :, :3]+(globe-skin[:, :, :3])*gap[:, :, None])[o])
        target = work.copy()
        target[sl] = shrink(expected, num, den)
        assert np.array_equal(native, expected) and np.array_equal(canvas, target)
        assert np.array_equal(diag[:, :, 0], gap) and not diag[:, :, 1].any()
        assert not t == 1 or not diag.any()
        for bg in (24, 244):
            def matte(q):
                return np.rint(bg+(q[:, :, :3].astype(float)-bg)*q[:, :, 3:]/255)
            assert np.array_equal(matte(canvas), matte(target))
        scores.append(dict(i=i, peak=int(np.abs(canvas.astype(int)-target).max()),
                           partial=int(((canvas[:, :, 3]>0) & (canvas[:, :, 3]<255)).sum())))
    (out/'scores.json').write_text(json.dumps(scores, indent=2))
    print(num, den, len(scores), 'PASS')


if __name__ == '__main__':
    for a, b in ((1, 2), (2, 3), (3, 4)):
        case(a, b, Path(sys.argv[1])/f'{a}-{b}')
