"""Offline timing analysis. All durations in ms unless noted."""

import json
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np


def rows(path):
    with path.open() as f:
        for line in f:
            yield json.loads(line)


def stats(seq):
    values = [x for x in seq if x is not None]
    if not values:
        return None
    return dict(
        n=len(values),
        **dict(
            zip(
                ("p50", "p95", "p99", "max"),
                np.percentile(values, [50, 95, 99, 100]).round(5).tolist(),
            )
        ),
    )


def load(path):
    return json.loads(path.read_text())


def os_report(out, start, end):
    groups = defaultdict(list)
    aggregate = []
    pre = {}
    for data in rows(out / "os.jsonl"):
        t = data["mono"] - start
        if t > end:
            break
        total = dict(rss=0, cpuPct=0, fd=0, t=t)
        for p in data["procs"]:
            pid = p["pid"]
            kind = p.get("kind", p["name"])
            last = pre.get(pid)
            cpu = 100 * (p["cpu"] - last[1]) / (t - last[0]) if last else None
            pre[pid] = (t, p["cpu"])
            if t < 0:
                continue
            r = dict(t=t, pid=pid, rss=p["rss"], cpuPct=cpu, fd=p.get("fd"))
            groups[kind + ":" + str(pid)].append(r)
            for k in ("cpuPct", "rss", "fd"):
                total[k] += r[k] or 0
        if t >= 0:
            total.update(
                available=data["vm"]["available"],
                swap=data["swap"]["used"],
                wired=data["vm"]["wired"],
                thermal=data.get("thermal"),
            )
            aggregate.append(total)

    def summary(a):
        if not a:
            return {}
        return dict(
            count=len(a),
            first=a[0],
            last=a[-1],
            **{
                k: stats(v.get(k) for v in a)
                for k in ("rss", "cpuPct", "fd", "available", "swap", "wired")
                if k in a[0]
            },
        )

    def periods(a):
        return dict(
            all=summary(a),
            warm=summary([v for v in a if v["t"] < 60]),
            steady=summary([v for v in a if v["t"] >= 60]),
        )

    return dict(
        tree=periods(aggregate),
        members={k: periods(v) for k, v in groups.items()},
        thermal=Counter(v["thermal"] for v in aggregate),
        series=aggregate,
        membersSeries=groups,
    )


def state(row):
    if row.get("paused"):
        return "Paused"
    return row.get("mode") or "Hidden"


def activity(samples, start, duration):
    # Integrate drawn interval until the next accepted request boundary.
    # Also report submitted-frame spacing, so stalls remain visible.
    counts = Counter()
    commands = Counter()
    transitions = Counter()
    durations = Counter()
    gaps = []
    prior = None
    lastMode = None
    for i, r in enumerate(samples):
        mode = state(r)
        if mode != lastMode:
            transitions[mode] += 1
            lastMode = mode
        counts[mode] += 1
        commands.update(c if isinstance(c, str) else "scrub" for c in r["commands"])
        t = r["t"]
        nxt = samples[i + 1]["t"] if i + 1 < len(samples) else start + duration
        durations[mode] += max(0, nxt - t)
        if mode != "Hidden":
            if prior:
                gaps.append(
                    dict(
                        t=t - start,
                        request=t - prior["t"],
                        draw=r["end"] - prior["end"],
                        mode=mode,
                        hold=state(prior) == "Paused"
                        or state(samples[i - 1]) == "Hidden",
                        sequence=r["sequence"],
                        generation=r["generation"],
                        response=r["response"],
                    )
                )
            prior = r
    metrics = {}
    for k in ("request", "draw"):
        metrics[k] = dict(
            all=stats(p[k] for p in gaps),
            excludingHolds=stats(p[k] for p in gaps if not p["hold"]),
            over50=sum(p[k] > 50 and not p["hold"] for p in gaps),
            over100=sum(p[k] > 100 and not p["hold"] for p in gaps),
            worst=sorted((p for p in gaps if not p["hold"]), key=lambda p: -p[k])[:8],
        )
    return dict(
        occupiedMs=durations,
        activeMs=sum(durations[k] for k in ("Turn", "Starting", "Walking", "Braking")),
        commands=commands,
        counts=counts,
        transitions=transitions,
        intervals=metrics,
        events=Counter(e["status"] for r in samples for e in r.get("events", []) or []),
        stats={
            k: stats(r.get(k) for r in samples)
            for k in ("pose", "cpu", "response", "submit", "mask", "depth", "gpu")
        },
        worstRequests=sorted(
            (
                dict(
                    t=r["t"] - start,
                    ms=r["response"],
                    mode=state(r),
                    sequence=r.get("sequence"),
                    yaw=r.get("yaw"),
                )
                for r in samples
            ),
            key=lambda v: -v["ms"],
        )[:8],
    )


def baseline(out):
    segs = []
    lastWalk = 0
    batches = list(rows(out / "rows.jsonl"))
    for i in range(4):
        meta = load(out / f"{i}.json")
        group = [b for b in batches if b["start"] == meta["start"]]
        samples = [r for batch in group for r in batch["rows"]]
        walk = meta["walk"]
        complete = len(walk["walkTimes"])
        drawn = sum(bool(r.get("walk")) for r in samples)
        frames = sum(state(r) != "Hidden" for r in samples)
        assert frames == meta["count"]
        segs.append(
            dict(
                width=meta["width"],
                duration=meta["elapsed"],
                wallMs=meta["wall"],
                start=meta["start"],
                init=meta["init"],
                walkInit=meta["walkInit"],
                resize=meta["resize"],
                draws=frames,
                fps=1000 * frames / meta["elapsed"],
                turnDraws=frames - drawn,
                walkDraws=drawn,
                turnGPU=stats(meta["gpu"]),
                walkGPU=stats(walk["walkTimes"][lastWalk:complete]),
                completed=len(meta["gpu"]) + complete - lastWalk,
                turnQueue=meta["maxQueue"],
                walkQueueCumulative=walk["maxQueue"],
                errors=[
                    meta["error"],
                    meta["invalid"],
                    meta["pending"],
                    walk["error"],
                    walk["invalid"],
                    walk["pending"],
                ],
                drain=meta["drain"],
                heap=stats(b.get("heap") for b in group),
                **activity(samples, meta["start"], meta["elapsed"]),
            )
        )
        lastWalk = complete
    start = load(out / "start.json")
    return dict(
        segments=segs,
        release=load(out / "release.json"),
        start=start,
        end=load(out / "exit.json"),
        survivors=load(out / "survivors.json"),
        os=os_report(out, start["mono"], segs[0]["duration"] / 1000),
    )


def timing(out):
    sync = {}
    samples = []
    other = []
    spans = defaultdict(list)
    chunks = rows(out / "transport.jsonl")
    transfer = {
        (s, i): (n, a, d)
        for chunk in chunks
        for s, i, n, a, d, *_ in chunk
        if i is not None
    }
    receipts = defaultdict(list)
    for event in rows(out / "events.jsonl"):
        if event["native"] in ("commit", "metal", "present"):
            receipts[event["native"]].append((event["time"], event["data"]))
            continue
        if event["native"] == "transfer":
            continue
        if event["native"] != "web":
            other.append(event)
            continue
        env = event["data"]
        kind, r = env["kind"], env["data"]
        if kind == "pixelTrace":
            continue
        if kind == "sync":
            sync[r["t0"]] = r
        elif kind == "begin":
            begin = r
        elif kind == "end":
            end = r
        elif kind in ("frame", "rejected"):
            if kind == "rejected" and not r.get("hidden"):
                continue
            a, b, c, d, e = r["server"]
            n, received, flushed = transfer[(r["session"], r["id"])]
            assert abs(a - received) < 0.001
            cal = sync[r["sync"]]
            offset = (cal["lo"] + cal["hi"]) / 2
            r.update(
                t=r["time"],
                response=r["parsed"] - r["send"],
                end=r.get("copied", r["parsed"]),
            )
            samples.append(r)
            stage = dict(
                t=r["time"] - begin["start"],
                id=r["id"],
                mode=state(r),
                backend=r["backend"],
                response=r["response"],
                bytes=n,
                enqueue=r["queued"] - r["created"],
                queue=r["send"] - r["queued"],
                outbound=a - offset - r["send"],
                accept=b - a,
                evaluate=c - b,
                encode=d - c,
                flush=flushed - d,
                returnEstimate=r["received"] - flushed + offset,
                wireAndScheduling=r["received"] - r["send"] - (flushed - a),
                body=r["received"] - r["headers"],
                parse=r["parsed"] - r["received"],
                uncertainty=(cal["hi"] - cal["lo"]) / 2,
            )
            if kind == "frame":
                stage.update(
                    renderQueue=r["submitStart"] - r["renderQueued"],
                    submission=r["submitted"] - r["submitStart"],
                    copy=r["copied"] - r["submitted"],
                    observed=r["observed"] - r["submitted"],
                )
            if "nativeAck" in r:
                stage.update(
                    readback=r["readback"] - r["copied"],
                    base64=r["encoded"] - r["readback"],
                    native=r["nativeAck"] - r["encoded"],
                    toAck=r["nativeAck"] - r["created"],
                )
            spans[r["backend"]].append(stage)
        else:
            other.append(event)
    byBackend = {}
    for k, v in spans.items():
        byBackend[k] = dict(
            stats={
                n: stats(s[n] for s in v)
                for n in v[0]
                if n not in ("t", "id", "mode", "backend")
            },
            longest=sorted(v, key=lambda x: -x["response"])[:10],
        )
    samples.sort(key=lambda r: r["id"])
    frames = [s for s in samples if s.get("copied")]
    assert len(frames) == end["draws"]
    assert all(
        b["sequence"] > a["sequence"] and b["generation"] >= a["generation"]
        for a, b in zip(frames, frames[1:])
    )
    result = dict(
        start=load(out / "start.json"),
        exit=load(out / "exit.json"),
        begin=begin,
        end=end,
        timings=byBackend,
        calibration=list(sync.values()),
        eventsLog=other,
        complete=sum("observed" in r for r in frames),
        **activity(samples, begin["start"], end["elapsed"]),
    )
    if (out / "os.jsonl").exists():
        commits = receipts["commit"]
        done = receipts["metal"]
        presentations = receipts["present"]
        if "windowId" in frames[0]:
            from .stages import inspect

            result["bridge"] = inspect(out, frames, sync, commits, done)
            by_seq = {r["sequence"]: r for r in frames}
            frames = [by_seq[v["seq"]] for _, v in commits]
        else:
            assert [v["seq"] for _, v in commits] == [r["sequence"] for r in frames]
        activeGaps = [
            1000 * (b[0] - a[0])
            for a, b, x, y in zip(commits, commits[1:], frames, frames[1:])
            if not x.get("paused") and "show" not in y["commands"]
        ]
        result["metal"] = dict(
            commits=len(commits),
            complete=sum(v["ok"] for _, v in done),
            matching=sorted(v["seq"] for _, v in done)
            == [r["sequence"] for r in frames],
            commitGapAll=stats(
                1000 * (b[0] - a[0]) for a, b in zip(commits, commits[1:])
            ),
            commitGapWithoutHolds=stats(activeGaps),
            queue=stats(v["depth"] for _, v in commits),
            gpu=stats(1000 * (v["gpuEnd"] - v["gpuStart"]) for _, v in done),
            callbacks=len(presentations),
            nonzeroPresented=sum(v["presented"] > 0 for _, v in presentations),
        )
        # Relate clocks through wall time recorded at the same native event.
        first = next(rows(out / "os.jsonl"))
        from datetime import datetime

        zero = (
            first["mono"]
            + begin["wall"] / 1000
            - datetime.fromisoformat(first["wall"]).timestamp()
        )
        result["os"] = os_report(out, zero, end["elapsed"] / 1000)
        result["lifetime"] = list(rows(out / "lifetime.jsonl"))
    return result


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1])
    result = baseline(out) if (out / "rows.jsonl").exists() else timing(out)
    (out / "summary.json").write_text(json.dumps(result, ensure_ascii=False))
