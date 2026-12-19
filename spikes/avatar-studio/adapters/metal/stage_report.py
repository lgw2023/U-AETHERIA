"""Check an opt-in StageAudit trace against the packaged phase and track tables."""
import hashlib
import itertools
import json
from pathlib import Path
import re
import statistics
import struct
import sys


def manifest(path):
    with path.open("rb") as f:
        magic, count, digest = struct.unpack("<8sQ64s", f.read(80))
        assert magic == b"C03METAL" and 0 < count <= 2 << 20
        raw = f.read(count)
        assert hashlib.sha256(raw).hexdigest().encode() == digest
        data = json.loads(raw)
        for offset, size, sha, _, _ in data["images"].values():
            f.seek(80 + count + offset)
            assert hashlib.sha256(f.read(size)).hexdigest() == sha
        return data


def summarize(trace, package):
    data = manifest(package)
    rows = [json.loads(line) for line in trace.read_text().splitlines()]
    assert all(r["transparent"] and r["inside"] and re.fullmatch("[a-f0-9]{64}", r["sha256"]) for r in rows)
    assert all(a["seq"] < b["seq"] and a["t"] < b["t"] for a, b in zip(rows, rows[1:]))
    assert max(r["peak"] for r in rows) <= 24 << 20
    faces = {r["face"] for r in rows if max(r["page"], r["walk"], r["wave"]) < 0}
    assert len(faces) == 11
    speech = [r for r in rows if r["speaking"]]
    assert any(r["phase"] == "listening" for r in rows)
    assert max(r["open"] for r in speech) > .3 and len({r["sha256"] for r in speech}) > 2
    assert {"press", "touch", "drag", "follow"} <= {r["gesture"] for r in rows}
    assert rows[-1]["misses"] and rows[-1]["hits"] >= 16
    lids = [k for k, _ in itertools.groupby(r["blink"] for r in rows)]
    assert all(0 <= x <= 1 for x in lids)
    assert any(0 < a < b and b > .95 and 0 < c < b for a, b, c in zip(lids, lids[1:], lids[2:]))
    assert min(r["dy"] for r in rows) < 0 < max(r["dy"] for r in rows)
    walk = [r["walk"] for r in rows]
    paused = any(a >= 0 and b < 0 for a, b in zip(walk, walk[1:]) if a < len(data["walk"])-1)
    assert paused and max(r["x"] for r in rows) - min(r["x"] for r in rows) > 30
    counts = {}
    for name, channel in (("walk", "walk"), ("wave", "wave"), ("base", "page"), ("work", "page")):
        values = [r[channel] for r in rows if r[channel] >= 0 and
                  (channel != "page" or r["work"] == (name == "work"))]
        keys = [k for k, _ in itertools.groupby(values)]
        n = len(data[name])
        assert any(keys[i:i+n] == list(range(n)) for i in range(len(keys))), (name, keys)
        counts[name] = n
    for kind, name in ((1, "out"), (2, "in")):
        indices = [s[1] for s in data["walk"] if s[0] == kind]
        assert indices == list(range(43))
        counts[name] = len(indices)
    changes = [b["ms"] for a, b in zip(rows, rows[1:]) if b["decodes"] > a["decodes"]]
    return dict(counts=counts, faces=sorted(faces), speaking_frames=len(speech), sampled=len(rows),
                peak_bytes=max(r["peak"] for r in rows), max_decode_ms=rows[-1]["maxDecodeMS"],
                cold_submit_ms=dict(median=statistics.median(changes), p95=statistics.quantiles(changes, n=100, method="inclusive")[94],
                                    maximum=max(changes)), sha256=hashlib.sha256(trace.read_bytes()).hexdigest())


if __name__ == "__main__":
    print(json.dumps(summarize(*map(Path, sys.argv[1:])), indent=2))
