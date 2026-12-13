# Public history archive. Ellipses replace local character registration data.
"""Local registration in the E02 / G01 common chart. Never bind on front."""

from dataclasses import replace
from functools import partial
import numpy as np
from . import r26_art, r25_art, r16_surfaces as s
from .r17_head import ramp

# Paired positions measured on the two individually projected plates at
# half yaw, in residual-map pixels. The tag has no visible G01 counterpart.
PAIRS = ...


def register(rig):
    stats = {}
    for name, pairs in PAIRS.items():
        track = rig.renderer.tracks[name].track
        original = track.residuals[0]
        y, x = np.indices(original.maps[0].shape[:2], dtype="f")
        shift = np.zeros_like(original.flows[0])
        influence = np.zeros_like(x)
        for a, b, c, d, r in pairs.values():
            dist = np.hypot(x - (a + c) * 0.5, y - (b + d) * 0.5)
            w = 1 - ramp(dist, 0, r)
            shift += w[..., None] * np.array([c - a, d - b])
            influence += w
        shift /= np.maximum(1, influence[..., None])
        # Only project into solid material already shared by both sources.
        # Leave the signed edge and all near-eye samples on their old chart.
        import cv2

        distances = [
            cv2.remap(track.samples[i][..., 4], uv, None, cv2.INTER_LINEAR)
            for i, uv in enumerate(original.maps)
        ]
        shift *= ramp(np.minimum(*distances), 8, 55)[..., None]
        flows = []
        gradients = []
        for i, flow in enumerate(original.flows):
            # Bound the Jacobian of both maps, including the old residual.
            for scale in (0.55, 0.40, 0.28, 0.20, 0.14, 0.10, 0.07, 0.05, 0.03):
                new = flow + shift * (scale if i == 0 else -scale)
                g = np.stack(np.gradient(new, axis=(0, 1)), axis=-1)
                bound = float(np.linalg.norm(g, axis=(-1, -2)).max())
                if bound <= 0.65001:
                    break
            else:
                raise ValueError("Unbounded registration " + name)
            flows.append(new)
            gradients.append(bound)
        track.residuals = (
            replace(
                original,
                flows=tuple(flows),
                max_gradient=max(gradients),
                max_shift=max(float(np.linalg.norm(f, axis=2).max()) for f in flows),
            ),
            *track.residuals[1:],
        )
        stats[name] = [
            max(gradients),
            *[
                float(np.linalg.norm(a - b, axis=2).max())
                for a, b in zip(flows, original.flows)
            ],
        ]
    return stats


def lock(track, old, k, u, xy, samples):
    weights = old(k, u, xy, samples)
    if k or not 0.21 < u < 0.81:
        return weights
    x, y = (xy[0] + track.patches[0].crop_origin).T
    # E02 star, connector and tag follow the oblique outside edge of
    # the G01 lock. Resolve the two opaque interiors on either side.
    edge = np.interp(y, [300, 373, 430, 548], [697, 735, 765, 793])
    depth = edge + 510 * (u - 0.405) - x
    band = (
        ramp(y, 274, 303)
        * (1 - ramp(y, 550, 570))
        * ramp(x, 649, 678)
        * (1 - ramp(x, 849, 872))
    )
    both = ramp(np.minimum(*(a[:, 3] for a, d in samples)), 248, 255)
    area = band * both * ramp(u, 0.21, 0.31) * (1 - ramp(u, 0.64, 0.81))
    b = weights[1][:, 0]
    side = (b + area * (ramp(depth, -6, 6) - b)).astype("f")[:, None]
    return 1 - side, side


def fingers(x, y, u):
    a, b = r26_art.wrist(x, y, u)
    # Shorten the distal arc into the R16 sleeve. Keep the wrist and
    # thumb on their old socket until the rear hem actually occludes them.
    fold = ramp(u, 0.64, 0.81) * ramp(y, 376, 408) * ramp(x, 309, 342)
    # Taper before leaving the registered palm. The rest of this donor
    # contains unrelated underpaint below the finger pads.
    fold *= (1 - ramp(y, 409, 426)) * (1 - ramp(x, 365, 388))
    return a + 5 * fold, b + 9 * fold


def side(x, y, u, old, plates):
    active = ramp(u, 0.49, 0.64) * (1 - ramp(u, 0.84, 1))
    if not active:
        return old
    x, y = x - 190, y - 32
    w = (x > 38) & (x < 99) & (y > 36) & (y < 135)
    a, b = x[w, None], y[w, None]
    # Ring (68,95) is stationary. Only the hanging section can swing.
    # The outer rim belongs to the original S05 coverage.
    dx = (
        0.038 * ramp(b, 44, 75) * (a - 65) * (1 - ramp(b, 81, 94))
        - 0.095 * np.maximum(0, b - 99)
    ) * active
    cloth = s.sample(plates[0], a, b)
    s.over(cloth, s.sample(plates[1], a + dx, b))
    rim = ramp(old[w, 3:4], 248, 255)
    old[w] = s.resolved(old[w], cloth[:, 0], active * rim)
    return old


def bind(rig, art):
    r26_art.bind(rig, art)
    tracks = rig.renderer.tracks
    head = tracks["head"].track
    head.material_amounts = partial(lock, head, head.material_amounts)
    tracks["far-lining"].project = partial(r25_art.lining, project_hand=fingers)
    torso = tracks["torso"]
    r25_art.separate(
        torso, art, side_read=partial(side, plates=r26_art.side_plates(torso))
    )
    return rig
