"""Verify two real native traces from the SHARED_INTERACTION_AUDIT target."""
import argparse
import itertools
import json
from pathlib import Path


def require(ok, issue):
    if not ok:
        raise ValueError(issue)


def verify(path, adapter):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    stage = adapter == "c03-stage-v1"
    require(len(rows) > 100 and all(
        r["adapter"] == adapter and r["inside"] and r["transparent"]
        and 0 < r["peak"] <= 24 << 20 for r in rows), "window or pool")
    pairs = list(zip(rows, rows[1:]))
    require(all(a["seq"] < b["seq"] and a["t"] < b["t"] and a["visualTime"] <= b["visualTime"]
                for a, b in pairs), "publication order")
    t0 = rows[0]["t"]
    follow = [r for r in rows if r["t"]-t0 < 3]
    for axis, limit in (("gaze", .45), ("dy", .15)):
        require(min(r[axis] for r in follow) < -limit and
                max(r[axis] for r in follow) > limit, "missing direction " + axis)
    require(any(.1 < r["focus"] < .9 and r["gesture"] == "return" for r in follow)
            and follow[-1]["focus"] == 0, "gaze release")
    require(rows[-1]["misses"] and rows[-1]["hits"] >= 2, "alpha hit or miss")
    groups = [(key, list(g)) for key, g in itertools.groupby(rows, lambda r: r["articulating"])]
    require([key for key, _ in groups] == [False, True, False, True, False], "speech edges")
    spoken = []
    resume = []
    for i in (1, 3):
        before, during, after = (groups[j][1] for j in (i-1, i, i+1))
        require(any(r["open"] > 0 for r in during) and all(
            not r["clip"] and r["page"] < 0 and not r["travel"] for r in during), "speech takeover")
        require(all(not r["open"] and not r["viseme"] and r["lips"][0] == 1 for r in after),
                "stale mouth")
        if stage:
            page = before[-1]["page"]
            require(page >= 0 and after[0]["page"] == page, "page continuity")
            resume.append(page)
        else:
            require(before[-1]["clip"] and not after[0]["clip"], "retired clip")
            require(not any(r["clip"] for r in after if r["t"]-t0 < 9.9 or i == 3),
                    "implicit replay")
        spoken.extend(during)
    require(rows[-1]["t"]-t0 > 15 and len(groups[-1][1]) >= 5, "short recovery")
    lids = {r["blink"] for r in groups[1][1]}
    require(1 in lids and 0 in lids and len(lids) >= 6, "incomplete blink")
    shapes = [sum(r["lips"][i] > .55 for r in spoken) for i in range(7)]
    if not stage:
        require(min(shapes) > 0, "missing viseme")
    # A held page may last longer than the occlusion. Measure the lost
    # visual time across the programmed interval, not the longest page.
    a = next(r for r in reversed(rows) if r["t"]-t0 <= 8.45)
    b = next(r for r in rows if r["t"]-t0 >= 9.9)
    gap = b["t"]-a["t"]
    advance = b["visualTime"]-a["visualTime"]
    require(0 <= advance and .5 < gap-advance < 1.1, "hidden time consumed")
    return dict(adapter=adapter, frames=len(rows), speech=len(spoken), resumedPages=resume,
                silentTail=len(groups[-1][1]), blinkLevels=len(lids), shapes=None if stage else shapes,
                gap=gap, visualAdvance=advance, peak=rows[-1]["peak"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layered", type=Path)
    parser.add_argument("portrait", type=Path)
    args = parser.parse_args()
    print(json.dumps([verify(args.layered, "c03-stage-v1"),
                      verify(args.portrait, "float-v1")], indent=2))
