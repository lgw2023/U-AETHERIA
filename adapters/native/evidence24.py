"""R24 offline analysis. Only aggregate values and selected exceptions leave the run."""

from collections import Counter, defaultdict
from pathlib import Path
import json
import sys
from .analysis import rows, stats, load


def differences(values):
    return stats(b - a for a, b in zip(values, values[1:]))


def match(commits, samples, factor):
    complete = [x for x in samples if x["status"] == 0]
    matched = [x for x in complete if x["seq"] in commits and x["ticks"] > 0]
    ids = [x["seq"] for x in matched]
    ticks = [x["ticks"] for x in matched]
    return dict(
        status=Counter(x["status"] for x in samples),
        complete=len(complete),
        unmatched=sum(x["seq"] not in commits for x in complete),
        noTimestamp=sum(x["ticks"] <= 0 for x in complete),
        matched=len(ids),
        unique=len(set(ids)),
        repeats=len(ids) - len(set(ids)),
        missing=sorted(commits - set(ids)),
        reversed=sum(a > b for a, b in zip(ids, ids[1:])),
        nonIncreasingTime=sum(a >= b for a, b in zip(ticks, ticks[1:])),
        windowServerMs=stats((b - a) * factor for a, b in zip(ticks, ticks[1:])),
    )


def display(path):
    events = defaultdict(list)
    for e in rows(path):
        if e["native"] in {
            "commit",
            "metal",
            "present",
            "sampleID",
            "streamConfig",
            "streamStart",
            "streamStop",
            "streamError",
            "streamUnavailable",
        }:
            events[e["native"]].append(e["data"])
    (config,) = events["streamConfig"]
    commits = events["commit"]
    ids = {c["seq"] for c in commits}
    assert len(ids) == len(commits) > 0
    assert Counter(c["seq"] for c in events["metal"] if c["ok"]) == Counter(ids)
    result = dict(
        config=config,
        commits=len(ids),
        gpu=len(events["metal"]),
        callbacks=len(events["present"]),
        nonzero=sum(x["presented"] > 0 for x in events["present"]),
        stream={
            k: events[k]
            for k in ("streamStart", "streamStop", "streamError", "streamUnavailable")
        },
        **match(ids, events["sampleID"], config["numer"] / config["denom"] / 1e6),
    )
    if "callback" in commits[0]:
        result["link"] = {
            k: differences([v[k] * 1000 for v in commits])
            for k in (
                "callback",
                "targetTimestamp",
                "targetPresentationTimestamp",
                "committed",
            )
        }
        result["visible"] = sum(v["visible"] for v in commits)
    return result


def spans(f, detail, cal):
    a, b, c, d, _ = f["server"]
    wait, first, enc, head, sent, body, done, evCPU, encCPU, headCPU, bodyCPU, n = (
        detail
    )
    entry, begin, end, answer = f["nativePose"]
    start, wrote, got, read, finish, sendCPU, recvCPU, readCPU, size = f["wire"]
    assert size == n and start <= wrote <= got <= read <= finish
    assert wait <= first <= a <= b <= c <= enc <= d <= head <= sent <= body <= done
    server = (cal["lo"] + cal["hi"]) / 2
    native = cal["native"]
    host = (native["lo"] + native["hi"]) / 2
    return dict(
        pose=f["parsed"] - f["send"],
        wireBytes=n,
        toHostEst=entry - host - f["send"],
        dispatch=begin - entry,
        send=wrote - start,
        sendCPU=sendCPU,
        firstByteEst=first - server - (wrote - host),
        readLine=a - first,
        accept=b - a,
        evaluate=c - b,
        evalCPU=evCPU,
        encode=d - enc,
        encodeAndFrameCPU=encCPU,
        framing=head - d,
        headerSend=sent - head,
        headerDeliveryEst=got - host - (sent - server),
        bodyDeliveryEst=finish - host - (done - server),
        headerCPU=headCPU,
        bodySend=done - body,
        bodyCPU=bodyCPU,
        waitHeader=got - wrote,
        waitHeaderCPU=recvCPU,
        allocate=read - got,
        read=finish - read,
        readAndAllocCPU=readCPU,
        unpack=end - finish,
        exchange=end - begin,
        returnQueue=answer - end,
        resumeEst=f["received"] + host - answer,
        parse=f["parsed"] - f["received"],
        hostError=(native["hi"] - native["lo"]) / 2,
        crossError=(native["hi"] - native["lo"] + cal["hi"] - cal["lo"]) / 2,
    )


def pose(out):
    summary = load(out / "summary.json")
    sync = {x["t0"]: x for x in summary["calibration"]}
    wire = {}
    for batch in rows(out / "transport.jsonl"):
        for session, i, n, a, done, detail in batch:
            if detail:
                assert (session, i) not in wire and done == detail[6]
                wire[session, i] = (a, n, detail)
    by = defaultdict(list)
    commits = {}
    age = defaultdict(list)
    for e in rows(out / "events.jsonl"):
        v = e["data"]
        if e["native"] == "transfer" and v["status"] == "committed":
            commits[v["sequence"]] = v["committed"]
        if e["native"] != "web" or v["kind"] != "frame":
            continue
        f = v["data"]
        cal = sync[f["sync"]]
        a, n, detail = wire.pop((f["session"], f["id"]))
        assert abs(a - f["server"][0]) < 0.001
        point = spans(f, detail, cal)
        point.update(bytes=n)
        by[f["backend"]].append((f["sequence"], point))
        if f["critical"]:
            host = cal["native"]
            for k in ["protected"] + list(f["commands"]):
                age[str(k)].append(
                    (f["sequence"], f["created"] + (host["hi"] + host["lo"]) / 2)
                )
    assert sum(map(len, by.values())) == summary["bridge"]["draws"]
    assert len(age["protected"]) == summary["bridge"]["critical"]
    selected = {
        x[k]["sequence"]
        for x in summary["bridge"]["exceptions"]
        for k in ("current", "prior")
    }
    result = {}
    for name, points in by.items():
        result[name] = dict(
            stats={k: stats(p[k] for i, p in points) for k in points[0][1]},
            slowest={
                k: max(points, key=lambda item: item[1][k])
                for k in ("pose", "evaluate", "bodySend", "read", "resumeEst")
            },
            exceptions={i: p for i, p in points if i in selected},
        )
    return dict(
        buffers=load(out / "buffers.json"),
        backend=result,
        nonDrawRecords=len(wire),
        criticalAgeEst={
            k: stats(commits[i] - t for i, t in items) for k, items in age.items()
        },
    )


if __name__ == "__main__":
    path = Path(sys.argv[1])
    print(json.dumps(pose(path) if path.is_dir() else display(path), indent=2))
