"""Register the two painted silhouettes around their palm centres."""
from io import BytesIO
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from adapters.loco.r26_motion import checked
from adapters.loco.multiview import areas, sort_out_alpha

ART = "d37ae066857c7a83f66cc7b629a43edfcc702bb6306239da86679491ead8adec"


def donor(path, shape):
    # Recover coverage from the green plate before resampling the premultiplied ink.
    rgb = np.asarray(Image.open(BytesIO(checked(Path(path), ART))).convert("RGB"), "f")
    r, g, b = rgb.transpose(2, 0, 1)
    spill = np.clip((g - (r+b)*.5) / 255, 0, 1)
    rgb[:, :, 1] -= spill * 255
    alpha = 255*(1-spill)
    pm = np.dstack((np.clip(rgb, 0, alpha[..., None]), alpha))
    scale = .315*480/len(pm)
    tile = np.zeros(shape, "f")
    im = cv2.resize(pm, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    tile[219:219+len(im), 146:146+im.shape[1]] = im
    from adapters.loco.turn_parts import unpremultiply, premultiply
    return premultiply(unpremultiply(tile)).astype("f")


N = 72  # 936 triangles within the unchanged R21 limit


def rings(tex, centre, offset):
    # Register rays in local palm coordinates. Preserve the cuff underlap
    # and align both sides of the ink before interpolating the mesh.
    theta = np.arange(N)*2*np.pi/N + np.deg2rad(offset)
    rays = np.stack((np.cos(theta), np.sin(theta)), axis=1)
    radii = np.arange(.125, 88, .125)
    uv = (centre + rays[:, None] * radii[None, :, None]).astype("f")
    a = cv2.remap(tex[..., 3], uv, None, cv2.INTER_LINEAR)
    edge = np.max((a >= 127.5)*radii, axis=1)
    assert edge.min() > 7
    return np.vstack([centre, *[centre+rays*(edge[:, None]+d)
                               for d in (-6, -3, -1, 0, 1, 3, 9)]])


def register(model, path, rest, origin):
    half = donor(path, rest.shape)
    a = rings(rest, [202, 305], 21)
    b = rings(half, [218, 300], 0)
    tri = []
    for i in range(N):
        j = (i+1) % N
        tri.append((0, 1+i, 1+j))
        for k in range(6):
            u, v = 1+k*N+i, 1+k*N+j
            tri.extend(((u, u+N, v+N), (u, v+N, v)))
    tri = np.array(tri)
    for t in np.linspace(0, 1, 101):
        if areas(a+(b-a)*t, tri).min() <= 0:
            raise ValueError("folded offer")
    name = "WaveL.invite"
    model.spec["art"]["offer"] = ART
    model.spec["indices"][name] = tri.ravel()
    views = [[model.image(name+key, tex),
              model.image(name+key+".field", sort_out_alpha(tex[..., 3])), None]
             for key, tex in ((".closed", rest), (".half", half))]
    model.patch[name] = dict(indices=name, flat=False, origins=[[0, 0]]*2, views=views,
        pairs=[dict(uv=np.hstack((a, b, np.zeros_like(a))), fields=[])])
    model.invite = (a+origin-44, b+origin-44, tri)
