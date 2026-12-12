"""R19-only acceptance. R18 and the frozen views remain independently runnable."""

from . import r16_assets, r17_witness, r18_witness, r19
from .r17_trace import arguments
import numpy as np
from PIL import Image
from .r14_witness import STAGE, save_json
from .r17_trace import metric


def builder(*args, **kwargs):
    result = r16_assets.build(*args, **kwargs)
    r19.bind(result[0], result[2])
    return result


def scan(rig, out):
    rows = []
    prev = {}
    for i in sorted({i for a, b, h in r18_witness.RANGES for i in range(a, b + 1, h)}):
        yaw = i / 1000
        draws, _ = rig.pose_parts(yaw, np.array(STAGE.origin_xy_px), 620)
        layers = r17_witness.layers(rig, draws)
        dst = np.zeros_like(layers["head"])
        for part in layers.values():
            r18_witness.over(dst, part)
        im = r18_witness.unpremultiply(dst)
        proxy = rig.renderer.tracks["head"].proxy
        if i in (45000, 90000):
            proxy.mesh = proxy.keys[0 if i == 45000 else 2]
            proxy.fields = {}
        row = dict(
            yaw=yaw,
            **r18_witness.measure(im, layers["head"], layers["torso"]),
            crown=r17_witness.arc(layers["head"], layers["forelock"], im),
            landmarks=r17_witness.anchors(proxy, layers["forelock"]),
            nose=r18_witness.contours(proxy, im),
            delta={},
        )
        for a, b, h in r18_witness.RANGES:
            if a < i <= b and (i - a) % h == 0:
                row["delta"][str(h)] = {
                    k: metric(prev[i - h][box], im[box])
                    for k, box in [
                        ("face", r18_witness.BOX),
                        ("neck", r18_witness.NECK),
                    ]
                }
        rows.append(row)
        prev[i] = im
        prev = {j: p for j, p in prev.items() if j >= i - 250}
        Image.fromarray(im[:452]).save(out / f"{i}.png")
        if i in r18_witness.KEYS:
            np.savez_compressed(out / f"{i}.npz", **proxy.fields, mesh=proxy.mesh)
        if len(rows) % 20 == 0:
            print(len(rows), flush=True)
    save_json(out / "scan.json", rows)


if __name__ == "__main__":
    rig, args = arguments(builder)
    if args.groups:
        r17_witness.regression(rig, args, bound=True)
    else:
        scan(rig, args.out)
