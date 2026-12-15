"""Re-evaluate native samples on the R28 CPU and ANGLE float witness."""

import json
import os
from pathlib import Path
from .pairs import Recorded, arguments, builder, s, verify


def select(path):
    frames = []
    for line in path.open():
        e = json.loads(line)
        if e["native"] == "web" and e["data"]["kind"] == "frame":
            frames.append(e["data"]["data"])
    chosen = {}
    for i, d in enumerate(frames):
        a = d["audit"]
        previous = frames[i - 1] if i else {}
        why = None
        if not i or d["sequence"] != previous["sequence"] + 1:
            why = "visible-after-gap"
        if a.get("decision") == "wait":
            why = "think"
        if a.get("product", {}).get("state") == "cancelled":
            why = "cancel"
        if a.get("audio") == "stale":
            why = "old-ended"
        if d.get("input") == "stop":
            why = "stop"
        if i and d["sequence"] != previous["sequence"] + 1:
            chosen[i - 1] = "before-fallback"
        if why:
            for j in (i - 1, i, i + 2):
                if 0 <= j < len(frames):
                    chosen[j] = why
    for j, why in sorted(chosen.items()):
        d = frames[j]
        if d.get("channels"):
            yield why, d


def main(select=select, canvas=(564, 728)):
    def build(*args, **kw):
        r, c, _, __, reg = builder(*args, **kw)
        return [Recorded(r, c, reg, front=args[0])]

    model, args = arguments(build)
    cases, mapping = [], []
    for run, path in json.loads(os.environ["R31_EVENTS"]).items():
        for reason, d in select(Path(path)):
            fields = dict(
                phase=d["motion"], values=d["channels"], sequence=d["sequence"]
            )
            cases.append(("focus", d["motion"], 0, s.ORIGIN, fields, 0))
            mapping.append(dict(run=run, reason=reason, sequence=d["sequence"]))
    assert cases
    verify(model, args, cases, canvas=canvas)
    for i, case in enumerate(mapping):
        d = json.loads((args.out / f"{i}.json").read_bytes())
        assert d["sequence"] == case["sequence"]
        for row in [d["final"], *d["layers"].values()]:
            assert row["peak"] <= 1 and row["a128"] == row["gt1"] == 0
    (args.out / "mapping.json").write_text(json.dumps(mapping))


if __name__ == "__main__":
    main()
