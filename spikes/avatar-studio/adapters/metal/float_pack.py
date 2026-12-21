"""Build an external float-v1 archive from the registered Q sample. No network."""
import argparse
import hashlib
import io
import json
import struct
from pathlib import Path

from PIL import Image

SAMPLE = "917611becf28d90eac76c6021f8c8c761f78e4d1d3382532bef1a82163f3b1ec"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def build(root, target, portrait=None, eyes=None):
    raw = (root / "sample.json").read_bytes()
    if digest(raw) != SAMPLE:
        raise ValueError("unregistered sample")
    sample = json.loads(raw)
    front, back, right, left, snack, work, _ = sample["clips"]

    def steps(clip, dx=0):
        return [[f["route"], f["duration_ms"], clip["mirror"], dx] for f in clip["frames"]]

    faces = [f"full/E{i:02}" for i in (2, 1, 3, 4, 5, 6, 7, 8)]
    tracks = {
        "primary": steps(snack),
        "secondary": steps(work) + [[work["rest"], 2800, False, 0]],
        "stroll": steps(left, -12) + steps(back) + steps(right, 12) + steps(front),
    }
    # Frame indices, vertical offset in output pixels, roll in degrees, buoyancy.
    states = {
        "idle": [0, 0, 0, 1], "engaged": [1, -6, -1, 1.2],
        "settled": [0, 4, .65, .65], "fading": [7, 7, -1.5, .4],
        "listening": [6, -3, .8, .65], "thinking": [4, -2, 2.6, .7],
        "speaking": [0, -3, -.65, 1.1], "tapHead": [3, -4, 1.8, 1],
        "tapFace": [2, -3, -2, 1], "greet": [5, -3, 1.4, 1],
    }
    # Local replacements are registered only on the neutral front. Rectangles
    # in half-resolution texture coordinates include the feather margins.
    rig = dict(states=states, faces=faces, tracks=tracks, period=4.6,
               lid=5, vowel=2, patches=[[181, 220, 82, 65], [284, 220, 83, 65],
                                       [254, 286, 43, 25]],
               pivot=[389.5, 553], tip=[453, 501.5],
               zones=[[.18, .04, .64, .26], [.27, .30, .46, .17],
                      [.39, .54, .11, .13], [.50, .54, .11, .13]])
    images = {}
    payload = bytearray(b"\0")
    for key in sorted(set(faces) | {row[0] for track in tracks.values() for row in track}):
        item = sample["assets"][key]
        source = (root / item["path"]).read_bytes()
        if digest(source) != item["sha256"]:
            raise ValueError(f"source digest {key}")
        image = Image.open(io.BytesIO(source))
        if image.mode != "RGBA" or image.size != (1086, 1448):
            raise ValueError(f"source format {key}")
        output = io.BytesIO()
        image.resize((543, 724), Image.Resampling.LANCZOS).save(output, "PNG")
        png = output.getvalue()
        images[key] = [len(payload), len(png), digest(png), 543, 724]
        payload.extend(png)
    if eyes and not portrait:
        raise ValueError("eye archive requires portrait layers")
    if portrait is not None:
        from portrait_atlas import build_atlas, expression_atlases

        def append_atlas(key, atlas):
            output = io.BytesIO()
            atlas.save(output, "PNG")
            png = output.getvalue()
            images[key] = [len(payload), len(png), digest(png), *atlas.size]
            payload.extend(png)
            return key

        neutral = build_atlas(portrait)
        rig["portrait"] = append_atlas("portrait/eyes-lips-v1", neutral)
        if eyes:
            rig["eyeAtlases"] = {
                face: append_atlas("portrait/" + face, atlas)
                for face, atlas in expression_atlases(eyes, sample["assets"], faces[1:], neutral)
            }
    index = json.dumps(dict(adapter="float-v1", version=1, rig=rig, images=images),
                       sort_keys=True, separators=(",", ":")).encode()
    with target.open("xb") as out:
        out.write(struct.pack("<8sQ64s", b"FLOATMT1", len(index), digest(index).encode()))
        out.write(index)
        out.write(payload)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sample", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--portrait", type=Path, help="registered E1/E2/M1–4 layer root")
    parser.add_argument("--eyes", type=Path, help="accepted R01 eye ZIP")
    args = parser.parse_args()
    build(args.sample, args.output, args.portrait, args.eyes)
