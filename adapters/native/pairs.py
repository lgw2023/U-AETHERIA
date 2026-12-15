"""Replay channels observed on native frames through the R28 float witness."""

import json
import os
from pathlib import Path

from adapters.webgl2.r28_check import (
    Probe,
    Front,
    apply,
    r26_arm,
    bind_face,
    bind,
    builder,
    arguments,
    s,
    verify,
)


class Recorded(Probe):
    def pose(self, q, origin, *, phase, values, sequence):
        frame = Front.pose(self, q, origin)
        frame.update(motion=phase, channels=values)
        apply(frame, values)
        r26_arm.apply(self, frame, values)
        bind_face(frame, values)
        bind(frame, values)
        return frame


def main():
    rows = {}
    with Path(os.environ["R29_EVENTS"]).open() as f:
        for line in f:
            event = json.loads(line)
            if event["native"] != "web" or event["data"]["kind"] != "frame":
                continue
            d = event["data"]["data"]
            if d.get("channels"):
                rows.setdefault(d["motion"], []).append(d)

    def build(*a, **kw):
        r, c, _, __, reg = builder(*a, **kw)
        return [Recorded(r, c, reg, front=a[0])]

    model, args = arguments(build)
    cases = []
    for phase in [
        "Idle",
        "WaveL",
        "ListenEnter",
        "ListenHold",
        "ListenExit",
        "ThinkEnter",
        "ThinkHold",
        "ThinkExit",
        "SpeakingEnter",
        "SpeakingActive",
        "SpeakingExit",
    ]:
        if os.getenv("R30_PAIRS") and (phase=="WaveL" or phase.startswith("Listen")):
            continue
        group = rows[phase]
        indices = {0, len(group) // 2, len(group) - 1}
        if phase == "SpeakingActive":
            indices.update(range(0, len(group), 14))
            indices.add(
                max(range(len(group)), key=lambda i: group[i]["channels"]["mouth"][0])
            )
        for i in sorted(indices):
            d = group[i]
            fields = dict(phase=phase, values=d["channels"], sequence=d["sequence"])
            cases.append(("focus", phase, 0, s.ORIGIN, fields, 0))
    verify(model, args, cases)
    for i in range(len(cases)):
        d = json.loads((args.out / f"{i}.json").read_bytes())
        for row in [d["final"], *d["layers"].values()]:
            assert row["peak"] <= 1 and row["a128"] == 0, (i, row)


if __name__ == "__main__":
    main()
