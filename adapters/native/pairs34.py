"""Replay native dialogue poses at their actual output size, using the R28 witness."""

import json
import os
from . import pairs31


def select(path):
    width = int(os.environ["WIDTH"])
    rows = [
        x["data"]["data"]
        for x in map(json.loads, path.open())
        if x["native"] == "web"
        and x["data"]["kind"] == "frame"
        and x["data"]["data"].get("channels")
    ]
    motions = {}
    for i, r in enumerate(rows):
        assert r["width"] == width
        a = r["audit"]
        keys = [r["motion"]]
        if a.get("intent"):
            plan = a["intent"]
            keys.append(plan["kind"] + "-" + plan["stage"])
            if plan["pause"] > .13:
                keys.append("pause")
            if abs(r["channels"].get("nod", 0)) > .34:
                keys.append("pitch")
        if r["channels"].get("arm"):
            keys.append("offer")
        if a.get("blendFrom"):
            keys.append("blend")
        if a.get("generating"):
            keys.append("prepare")
        if r.get("input") == "stop":
            keys.append("stop")
        if r["channels"].get("mouth", [0])[0] > 0.3:
            keys.append("smiling" if r["channels"]["face"][4] > 0.5 else "talk")
        for key in keys:
            motions.setdefault(key, []).append(i)
    chosen = {}
    for k, group in motions.items():
        for i in (group[0], group[len(group) // 2], group[-1]):
            chosen[i] = k
        if k in ("talk", "smiling"):
            chosen[max(group, key=lambda j: rows[j]["channels"]["mouth"][0])] = (
                k + "-peak"
            )
        if k == "stop":
            for stop in group:
                for j in range(max(0, stop - 1), min(len(rows), stop + 6)):
                    chosen[j] = k
    for i, why in sorted(chosen.items()):
        yield why, rows[i]


if __name__ == "__main__":
    width = int(os.environ["WIDTH"])
    pairs31.main(select, (width, {186: 248, 372: 496, 564: 728}[width]))
