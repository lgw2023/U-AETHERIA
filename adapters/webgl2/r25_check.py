"""R25 historical witnesses. Run GPU first or concurrently with CPU shards."""

import json
from pathlib import Path
import sys
from time import sleep
import numpy as np
import zstandard as zstd

from adapters.loco import r25_art
from .r20_check import FOCUS, arguments, builder, encode, hardware, inputs, pair, s
from .r25_live import LiveModel


def run(*, turn=None, bind=None):
    root, garment, mode = sys.argv[-3:]
    del sys.argv[-3:]
    root = Path(root)
    art = Path(garment) if garment != "-" else None
    cases = list(inputs(root))
    assert len(cases) == 1619 + len(FOCUS) and sum(c[-1] for c in cases) == 1715
    for q in sorted(
        set(range(45000, 90001, 250))
        | set(range(84000, 86001, 50))
        | {56875, 56900, 56925}
    ):
        cases.append(("focus", str(q), q / 1000, s.ORIGIN, {}, 0))

    if turn:
        if not art:
            raise ValueError("R26 requires the registered G01 cloth")
        for tick in range(60, 141):
            cases.append(("focus", str(tick), tick / 4, s.ORIGIN, {}, 0))

    def build(*args, **kw):
        rig, chart, _, __, reg = builder(*args, **kw)
        if turn:
            if mode == "gpu":
                return [turn(rig, chart, reg, front=args[0], art=art)]
            return [bind(rig, art)]
        if mode == "gpu":
            return [LiveModel(rig, chart, reg, front=args[0], study=bool(art), art=art)]
        r25_art.bind(rig, bool(art))
        if art:
            r25_art.separate(rig.renderer.tracks["torso"], art)
        return [rig]

    model, args = arguments(build)
    if mode == "gpu":

        def save(i, stem, data, meta):
            stem.with_suffix(".zst").write_bytes(zstd.compress(data, 1))
            pending = stem.with_suffix(".tmp")
            pending.write_bytes(encode(meta))
            pending.rename(stem.with_suffix(".meta"))

        return hardware(model, cases, args.out, "r21", False, save)

    shard, total = map(int, mode.split("/"))
    if not 0 <= shard < total:
        raise ValueError("Invalid shard")
    for i in range(shard, len(cases), total):
        stem = args.out.parent / "gpu" / str(i)
        for _ in range(2400):
            if stem.with_suffix(".meta").exists():
                break
            if (args.out.parent / "gpu.exit").exists():
                raise ValueError("GPU output incomplete")
            sleep(0.25)
        raw = zstd.decompress(stem.with_suffix(".zst").read_bytes())

        def retain(cpu, gpu, original, actual):
            stem.with_suffix(".delta.zst").write_bytes(
                zstd.compress((gpu - cpu).astype("<f4").tobytes(), 1)
            )
            x, y = np.nonzero((original != actual).any(axis=2))
            np.savez_compressed(
                stem.with_suffix(".bytes.npz"),
                row=x,
                col=y,
                original=original[x, y],
                actual=actual[x, y],
            )

        # The approved art changes are intentional. Store the historical
        # byte comparison separately from CPU-GPU parity.
        case = cases[i]
        result = pair(model, ("focus", *case[1:]), stem, root, raw, retain)
        if i < 1619:
            from PIL import Image

            prior = root / case[0] / ("rgba" if "step" in case[0] else "") / case[1]
            a = np.asarray(Image.open(prior))
            b = np.asarray(Image.open(stem.with_suffix(".gpu.png")))
            result["gpuPrior"] = [
                int((a != b).any(axis=2).sum()),
                int(((a[..., 3] >= 128) != (b[..., 3] >= 128)).sum()),
            ]
            stem.with_suffix(".cpu.npy").unlink()
        result.update(group=case[0], file=case[1])
        (args.out / f"{i}.json").write_text(json.dumps(result))
        if (i - shard) % (25 * total) == 0:
            print(i, result["final"]["peak"], flush=True)


if __name__ == "__main__":
    run()
