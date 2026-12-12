"""Compare native readbacks with the ordinary CPU implementation and frozen R21."""

import argparse
import json
import hashlib
from pathlib import Path

import numpy as np
import zstandard
from PIL import Image

from adapters.webgl2.r20_check import inputs, pair, encode
from .service import FOCUS, load


def compare(model, root, out, frozen):
    cases = list(inputs(root))
    result = []
    for i in FOCUS:
        stem = out / str(i)
        raw = stem.with_suffix(".bin").read_bytes()
        archive = frozen / "verified" / "gpu" / str(i)
        prior = zstandard.decompress(archive.with_suffix(".zst").read_bytes())
        assert (
            json.loads(stem.with_suffix(".meta").read_bytes())["layers"]
            == json.loads(archive.with_suffix(".meta").read_bytes())["layers"]
        )
        row = pair(model.rig, cases[i], stem, root, raw)
        row.update(
            id=i,
            sha256=hashlib.sha256(raw).hexdigest(),
            frozen=hashlib.sha256(prior).hexdigest(),
            vsChromeMax=float(
                np.max(np.abs(np.frombuffer(raw, "<f4") - np.frombuffer(prior, "<f4")))
            ),
        )
        if row["group"] == "neutral":
            q = row["yaw"]
            actual = np.asarray(Image.open(stem.with_suffix(".gpu.png")))
            original = np.asarray(Image.open(root / "neutral" / row["file"]))
            region = np.s_[52:154, 190:350] if q == 67.5 else np.s_[:, :]
            row["key"] = dict(
                diff=int(np.any(actual[region] != original[region], axis=2).sum()),
                scope="G02" if q == 67.5 else "full",
                sha=hashlib.sha256(actual[region].tobytes()).hexdigest(),
            )
            if q == 67.5:
                row["key"]["blue"] = int(actual[131, 298, 2])
                for label, region in [
                    ("iris", np.s_[312:355, 263:321]),
                    ("face", np.s_[260:409, 210:409]),
                ]:
                    row["key"][label] = int(
                        np.any(actual[region] != original[region], axis=2).sum()
                    )
            if q == 83.5:
                meta = json.loads(stem.with_suffix(".meta").read_bytes())
                offset = 0
                for k, (x, y, w, h) in meta["layers"].items():
                    if k == "rear-hem":
                        rgba = np.frombuffer(
                            raw, dtype="<f4", offset=offset, count=w * h * 4
                        ).reshape(h, w, 4)[::-1]
                        row["hemSamples"] = int(
                            (rgba[503 - (728 - y - h), 213 - x : 254 - x, 3] > 0).sum()
                        )
                    offset += 16 * w * h
        result.append(row)
    (out / "comparison.json").write_bytes(encode(result))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs=9)
    parser.add_argument("reference", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("frozen", type=Path)
    args = parser.parse_args()
    model, _, _ = load(args.inputs)
    result = compare(model, args.reference, args.out, args.frozen)
    for r in result:
        print(
            r["id"],
            r["yaw"],
            r["vsChromeMax"],
            r["final"]["peak"],
            r["final"]["a128"],
            r.get("hemSamples"),
            r.get("key"),
        )
