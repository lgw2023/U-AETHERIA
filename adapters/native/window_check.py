"""Audit only the candidate's SCWindow. No display captures or desktop crops."""

from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

from .analysis import rows


def premul(path):
    with Image.open(path) as im:
        rgba = np.asarray(im.convert("RGBA")).astype("int32")
    rgba[..., :3] = (rgba[..., :3] * rgba[..., 3:] + 127) // 255
    return rgba


def sha(bgra):
    return hashlib.sha256(bgra.astype("uint8").tobytes()).hexdigest()


def dynamic(out):
    hashes = defaultdict(list)
    commits = {}
    matched = []
    modes = {}
    for row in rows(out / "events.jsonl"):
        data = row["data"]
        if row["native"] == "bgra":
            hashes[data["sha"]].append(data["seq"])
        if row["native"] == "commit":
            commits[data["seq"]] = row["time"]
        if row["native"] == "web" and data["kind"] == "frame":
            modes[data["data"]["sequence"]] = data["data"]["mode"]
        if row["native"] != "capture":
            continue
        assert data["ok"]
        img = premul(out / (data["label"] + "-window.png"))
        h = sha(img[..., [2, 1, 0, 3]])
        candidates = [
            n
            for n in hashes[h]
            if n in commits and 0 <= row["time"] - commits[n] < 0.25
        ]
        assert candidates, (data["label"], h)
        matched.append(
            dict(
                label=data["label"],
                host=row["time"],
                sha=h,
                possibleSequences=candidates,
            )
        )
    for r in matched:
        r["modes"] = [modes.get(n) for n in r["possibleSequences"]]
    assert len(matched) == 36 and len({r["sha"] for r in matched}) > 20
    return matched


def controls(out):
    shots = {}
    panel = defaultdict(list)
    events = {}
    for event in rows(out / "events.jsonl"):
        kind, r = event["native"], event["data"]
        if kind == "web":
            events[r["kind"]] = r["data"]
            if r["kind"] == "disposed":
                assert not any(r["data"].values())
        if "frame" in r:
            panel[kind].append(r)
        if kind != "capture":
            continue
        assert r["ok"]
        name = r["label"]
        expected = premul(out / (name + "-canvas.png"))
        actual = premul(out / (name + "-window.png"))
        shot = dict(
            shape=actual.shape,
            canvas=expected.shape,
            digest=sha(actual),
            transparent=int((actual[..., 3] == 0).sum()),
            partial=int(((actual[..., 3] > 0) & (actual[..., 3] < 255)).sum()),
        )
        if name == "twoX":
            assert (
                expected.shape == (496, 372, 4)
                and actual[..., 3].any()
                and shot["transparent"]
            )
        else:
            if name.startswith(("light", "dark")):
                if name.startswith("light"):
                    expected[..., :3] += 255 - expected[..., 3:]
                expected[..., 3] = 255
            else:
                assert shot["partial"] and shot["transparent"]
            error = np.abs(actual - expected)
            shot.update(peak=int(error.max()), overOne=int((error > 1).any(2).sum()))
            assert shot["overOne"] == 0, shot
        shots[name] = shot
    assert {
        f"{k}{w}" for k in ("light", "dark", "clear") for w in (186, 372, 564)
    } <= shots.keys()
    assert (
        len({shots[k]["digest"] for k in ("turnA", "turnB", "turnC", "walkA", "walkB")})
        == 5
    )
    assert any(v["mini"] for v in panel["mini"])
    assert any(not v["unoccluded"] for v in panel["cover"])
    assert any(v["appHidden"] for v in panel["appHide"])
    assert any(not v["visible"] for v in panel["hide"])
    assert len(panel["moved"]) == 3 and len(panel["restored"]) == 4
    for v in panel["moved"] + panel["placed"]:
        x, y, w, h = v["frame"]
        u, z, a, b = v["work"]
        assert u <= x <= u + a - w and z <= y <= z + b - h
    assert events["held"]["staleRejected"] and events["held"]["blank"]
    assert events["late"]["rejected"] and events["stop"]["mode"] == "Idle"
    assert events["release"]["receipt"]["retired"]
    return dict(
        shots=shots,
        panel=panel,
        controls={k: events[k] for k in ("held", "stop", "late", "release")},
    )


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1])
    report = dynamic(out) if (out / "moving00-window.png").exists() else controls(out)
    (out / "window.json").write_text(json.dumps(report, indent=2))
