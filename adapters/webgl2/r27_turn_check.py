"""R26 exact keys, historical focus poses and a quarter-degree early sweep."""

from pathlib import Path
import sys
import json
import zstandard
from .r20_check import arguments, builder, encode, hardware, inputs, pair, s, FOCUS
from .r27 import Turn, r27_art


def run():
    root, art, baseline = map(Path, sys.argv[-3:])
    del sys.argv[-3:]

    def build(*args, **kw):
        rig, chart, _, __, reg = builder(*args, **kw)
        model = Turn(rig, chart, reg, front=args[0], art=art)
        r27_art.bind(rig, art)
        return [model]

    model, args = arguments(build)
    cases = list(inputs(root))
    assert len(cases) == 1619 + len(FOCUS)
    for tick in sorted(
        set(range(45000, 90001, 250))
        | set(range(84000, 86001, 50))
        | {56875, 56900, 56925}
    ):
        cases.append(("focus", str(tick), tick / 1000, s.ORIGIN, {}, 0))
    for tick in range(60, 141):
        cases.append(("focus", str(tick), tick / 4, s.ORIGIN, {}, 0))
    assert len(cases) == 1939
    indices = [i for i, c in enumerate(cases) if i >= 1619 or c[2] in (0, 45, 90)]
    assert len(indices) == 507 and sum(c[2] in (0, 45, 90) for c in cases) == 192
    if args.groups:
        part, total = map(int, args.groups[0].split("/"))
        assert 0 <= part < total
        indices = indices[part::total]

    def save(j, stem, data, meta):
        i = indices[j]
        group, name, q, origin, kw, count = cases[i]
        prior = json.loads((baseline / str(i % 4) / f"{i}.json").read_bytes())
        assert (prior["group"], prior["file"], prior["yaw"]) == (group, name, q)
        stem.with_suffix(".zst").write_bytes(zstandard.compress(data, 1))
        stem.with_suffix(".meta").write_bytes(encode(meta))
        result = pair(
            model.rig, ("focus", name, q, origin, kw, count), stem, None, data
        )
        # The raw GPU packet contains all layers and the composed canvas.
        # Store CPU floats compressed too.
        cpu = stem.with_suffix(".cpu.npy")
        stem.with_suffix(".cpu.zst").write_bytes(
            zstandard.compress(cpu.read_bytes(), 1)
        )
        cpu.unlink()
        old = zstandard.decompress((baseline / "gpu" / f"{i}.zst").read_bytes())
        result.update(index=i, group=group, identicalPacket=old == data)
        stem.with_suffix(".json").write_bytes(encode(result))
        if i < 1619 or q in (0, 45, 90):
            assert old == data, (i, q)
        for d in [result["final"], *result["layers"].values()]:
            assert not d["gt1"] and not d["a128"], (i, q, d)

    hardware(model, [cases[i] for i in indices], args.out, "r21", False, save)


if __name__ == "__main__":
    run()
