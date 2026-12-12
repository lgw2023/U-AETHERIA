"""Join pixel, WebKit and Metal receipts offline. No wall-time subtraction."""

from collections import Counter, defaultdict
from .analysis import rows, stats

FIELDS = ("session", "windowId", "epoch", "generation", "sequence")


def identity(r):
    return tuple(r[k] for k in FIELDS)


def reconcile(keys, transfers, responses, retired, invalidations):
    """Reconcile host truth with WebKit, including a reply crossing a command.

    A late callback supplies timing only. It cannot release a motion boundary.
    Host times are in ms. JS cancellation and native invalidation are distinct.
    """
    assert set(keys) == set(transfers)
    assert all(
        k in transfers for k, t in responses.items() if t["status"] == "committed"
    )
    late = []
    for k in keys:
        x, t = transfers[k], responses.get(k)
        assert t and t["attempt"] == x["attempt"]
        if t["status"] == "committed":
            continue
        assert t["status"] == "late" and k in retired and not t["critical"]
        session, window, epoch, gen, seq = k
        barrier = min(
            (
                invalidations[key]
                for key in ((session, epoch + 1), (session, epoch, gen + 1))
                if key in invalidations
            ),
            default=None,
        )
        assert barrier is not None and x["committed"] <= barrier
        late.append(
            dict(
                sequence=seq,
                epoch=epoch,
                generation=gen,
                windowId=window,
                beforeInvalidationMs=barrier - x["committed"],
            )
        )
    return late


def inspect(out, frames, sync, commits, done):
    receipts = {}
    retired = set()
    invalidations = {}
    transfers = {}
    states = Counter()
    queue = []
    layers = []
    release = None
    for event in rows(out / "events.jsonl"):
        kind, r = event["native"], event["data"]
        if kind == "invalidated":
            invalidations[(r["session"], r["epoch"])] = event["time"] * 1000
        if kind == "transfer" and r["status"] == "committed":
            assert identity(r) not in transfers
            transfers[identity(r)] = r
        if kind == "layer":
            layers.append(r)
        if kind != "web":
            continue
        if r["kind"] == "advance":
            data = r["data"]
            invalidations[(data["session"], data["epoch"], data["generation"])] = (
                event["time"] * 1000
            )
        if r["kind"] == "release":
            release = r["data"]
        if r["kind"] != "pixelTrace":
            continue
        t = r["data"]
        states[t["status"]] += 1
        queue.append(t["depth"])
        if t["status"] == "retired":
            retired.add(identity(t))
        if t["status"] in ("committed", "late"):
            assert identity(t) not in receipts
            receipts[identity(t)] = t
    assert release["retired"] and release["receipt"]["retired"]
    assert not any(release["result"].values()) and not any(
        release["ownership"].values()
    )
    assert max(queue) <= 2 and states["queued"] == len(frames)
    by_id = {identity(f): f for f in frames}
    keys = [identity(c["frame"]) for _, c in commits]
    assert len(keys) == len(set(keys)) and keys == sorted(keys, key=lambda k: k[-1])
    late = reconcile(keys, transfers, receipts, retired, invalidations)
    gpu = {identity(c["frame"]): (t, c) for t, c in done}
    assert (
        len(gpu) == len(done)
        and gpu.keys() == transfers.keys()
        and all(c["ok"] for _, c in done)
    )
    protected = [identity(r) for r in frames if r["critical"]]
    assert all(k in gpu for k in protected)
    committed = {
        (a, b, g, s)
        for a, b, e, g, s in keys
        if receipts[(a, b, e, g, s)]["status"] == "committed"
    }
    assert all(
        not r["motionAck"]
        or (r["session"], r["windowId"], *r["motionAck"]) in committed
        for r in frames
    )
    stages = defaultdict(list)
    gaps = []
    holds = []
    prev = None
    for k in keys:
        f, x, t = by_id[k], transfers[k], receipts[k]
        a, b, c, d, e = f["server"]
        cal = sync[f["sync"]]
        native = cal["native"]
        offset = (native["hi"] + native["lo"]) / 2
        server = (cal["lo"] + cal["hi"]) / 2
        gt, g = gpu[k]
        v = dict(
            late=f["time"] - f["due"],
            pose=f["parsed"] - f["send"],
            requestEstimate=a - server - f["send"],
            accept=b - a,
            evaluate=c - b,
            serialize=d - c,
            returnFromHeadersEstimate=f["received"] - e + server,
            webgl=f["flushed"] - f["submitStart"],
            copy=f["copied"] - f["flushed"],
            read=f["readback"] - f["readStart"],
            encode=f["encoded"] - f["encodeStart"],
            waiting=t["sent"] - f["encoded"],
            upload=x["posted"] - t["sent"],
            messageEstimate=x["entry"] - offset - x["posted"],
            admit=x["accepted"] - x["entry"],
            dispatch=x["decode"] - x["accepted"],
            decodeOrPipe=x["decoded"] - x["decode"],
            premultiply=x["converted"] - x["decoded"],
            drawable=x["acquired"] - x["acquire"],
            metalEncode=x["encoded"] - x["acquired"],
            preparedAge=x["encoded"] - offset - f["created"],
            scheduling=x["commitStart"] - x["encoded"],
            commit=x["committed"] - x["commitStart"],
            commitAge=x["committed"] - offset - f["created"],
            complete=gt * 1000 - x["committed"],
            gpu=1000 * (g["gpuEnd"] - g["gpuStart"]),
            reply=x["reply"] - x["committed"],
            resumeEstimate=t["resumed"] + offset - x["reply"],
            roundtrip=t["resumed"] - t["sent"],
            uncertainty=(native["hi"] - native["lo"]) / 2,
        )
        if "nativePose" in f:
            entry, begin, end, answer = f["nativePose"]
            v.update(
                poseToHostEstimate=entry - offset - f["send"],
                poseDispatch=begin - entry,
                poseExchange=end - begin,
                poseReturnQueue=answer - end,
                poseResumeEstimate=f["received"] + offset - answer,
            )
        for name, value in v.items():
            stages[name].append(value)
        point = dict(
            sequence=f["sequence"],
            generation=f["generation"],
            yaw=f["yaw"],
            mode=f["mode"],
            **{name: round(value, 5) for name, value in v.items()},
        )
        if prev:
            before, prior, previous = prev
            gap = x["committed"] - prior["committed"]
            hold = before.get("paused") or "show" in f["commands"]
            item = dict(
                ms=round(gap, 6),
                requests=f["send"] - before["send"],
                prior=previous,
                current=point,
            )
            (holds if hold else gaps).append(item)
        prev = f, x, point
    return dict(
        trace=states,
        lateAfterCommit=late,
        maxDepth=max(queue),
        critical=len(protected),
        layers=layers,
        release=release,
        draws=len(frames),
        commits=len(keys),
        missing=[f["sequence"] for f in frames if identity(f) not in gpu],
        stages={k: stats(v) for k, v in stages.items()},
        planned=holds,
        active=stats(v["ms"] for v in gaps),
        over50=sum(v["ms"] > 50 for v in gaps),
        over100=sum(v["ms"] > 100 for v in gaps),
        exceptions=sorted((v for v in gaps if v["ms"] > 50), key=lambda v: -v["ms"]),
        worst=max(gaps, key=lambda v: v["ms"]),
    )
