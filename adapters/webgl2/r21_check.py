"""Full normal framebuffer witness. MRT is only used for a separate focus run."""

import subprocess
import sys
import numpy as np
from pathlib import Path
from time import sleep

from .r20_check import FOCUS, arguments, builder, hardware, inputs, pair, encode
from .r21 import Model


def run():
    mode, root = sys.argv[-2:]
    del sys.argv[-2:]
    root = Path(root)
    cases = list(inputs(root))
    assert len(cases) == 1619 + len(FOCUS) and sum(c[-1] for c in cases) == 1715

    def build(*a, **kw):
        r, ch, _, __, reg = builder(*a, **kw)
        return [Model(r, ch, reg) if mode in ("gpu", "fields", "sweep") else r]

    model, args = arguments(build)
    out = args.out
    (out / "commit.txt").write_bytes(
        subprocess.check_output(["git", "rev-parse", "HEAD"])
    )
    if mode == "fields":
        return hardware(model, cases[1619:], out, "r21", True)
    if mode == "sweep":
        qs = sorted(
            set(range(45000, 90001, 250))
            | set(range(84000, 86001, 50))
            | {56875, 56900, 56925}
        )
        (out / "order.json").write_bytes(encode(qs))
        return hardware(
            model,
            [("scan", "", q / 1000, cases[-1][3], {}, 0) for q in qs],
            out,
            "r21",
            False,
        )

    # Compress only the private archive. WebGL uses the same programs,
    # attachment count and draw calls as the interactive binding.
    import zstandard as zstd

    if mode == "gpu":

        def consume(i, stem, data, meta):
            stem.with_suffix(".zst").write_bytes(zstd.compress(data, 1))
            pending = stem.with_suffix(".tmp")
            pending.write_bytes(encode(meta))
            pending.rename(stem.with_suffix(".meta"))

        return hardware(model, cases, out, "r21", False, consume)
    shard, total = map(int, mode.split("/"))
    for i in range(shard, len(cases), total):
        stem = out.parent / "gpu" / str(i)
        for _ in range(2400):
            if stem.with_suffix(".meta").exists():
                break
            if (out.parent / "gpu.exit").exists():
                raise RuntimeError("Missing normal draw")
            sleep(0.25)
        raw = zstd.decompress(stem.with_suffix(".zst").read_bytes())

        def witness(cpu, gpu, original, actual):
            # Dense signed RGBA deltas preserve every pixel coordinate.
            # Byte witnesses also keep the two quantized values.
            stem.with_suffix(".delta.zst").write_bytes(
                zstd.compress((gpu - cpu).astype("<f4").tobytes(), 1)
            )
            y, x = np.nonzero(np.any(original != actual, axis=2))
            np.savez_compressed(
                stem.with_suffix(".bytes.npz"),
                x=x,
                y=y,
                original=original[y, x],
                actual=actual[y, x],
                oracle=cpu[y, x],
                result=gpu[y, x],
            )

        result = pair(model, cases[i], stem, root, raw, witness)
        (out / f"{i}.json").write_bytes(encode(result))
        if (i - shard) % (50 * total) == 0:
            print(i, result["final"]["peak"], flush=True)


if __name__ == "__main__":
    run()
