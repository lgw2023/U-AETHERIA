"""Exercise the standalone H0 host and record only this process's metrics."""
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import subprocess
import time


def check(value, message):
    if not value:
        raise RuntimeError(message)


def stamp():
    return datetime.now(timezone.utc).isoformat()


def verify(binary, output, duration, reduced):
    args = [binary, "--seconds", str(duration)]
    if reduced:
        args.append("--reduce-motion")
    label = "reduced" if reduced else "window"
    samples = []
    started, start = stamp(), time.monotonic()
    with (output / f"{label}.log").open("w") as log, (output / f"{label}.jsonl").open("w") as stats:
        proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
        try:
            while proc.poll() is None:
                row = subprocess.run(["ps", "-p", str(proc.pid), "-o", "%cpu=,rss="],
                                     capture_output=True, text=True)
                if row.returncode == 0 and row.stdout.strip():
                    cpu, rss = row.stdout.split()
                    sample = dict(utc=stamp(), cpu=float(cpu), rssKiB=int(rss))
                    samples.append(sample)
                    print(json.dumps(sample), file=stats, flush=True)
                check(time.monotonic()-start < duration+30, "preview timeout")
                try:
                    proc.wait(timeout=min(30, max(1, duration/10)))
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    check(proc.returncode == 0, (output / f"{label}.log").read_text())
    result = json.loads((output / f"{label}.log").read_text().splitlines()[-1])
    try:
        os.kill(proc.pid, 0)
    except ProcessLookupError:
        pass
    else:
        raise RuntimeError("preview survived")
    check(result["transparentFloatingPanel"] and result["timerStopped"] and result["windowClosed"], result)
    check(result["elapsed"] >= duration and result["frames"] > 0, result)
    check(samples and result["maxGap"] < 2, "stalled display loop or missing resource data")
    if reduced:
        check(result["frames"] == result["reducedFrames"] == 1, result)
    else:
        check(set(result["states"]) == STATES, result)
        if result["reducedFrames"] == 0:
            check(result["frames"] >= 20 * duration, "insufficient submissions")
    result.update(started=started, ended=stamp(), exit=proc.returncode, pid=proc.pid, remaining=[],
                  samples=len(samples), peakRSSKiB=max(s["rssKiB"] for s in samples),
                  meanCPU=sum(s["cpu"] for s in samples)/len(samples), peakCPU=max(s["cpu"] for s in samples))
    (output / f"{label}.json").write_text(json.dumps(result, indent=2)+"\n")
    print(label, result, flush=True)


STATES = {"idle", "listening", "thinking", "speaking", "invite", "touch"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=18)
    args = parser.parse_args()
    check(18 <= args.seconds <= 86400, "duration must cover at least one cycle")
    root = Path(__file__).resolve().parent
    output = args.output.resolve()
    check(not output.is_relative_to(root.parents[1]), "choose an evidence directory outside the checkout")
    output.mkdir(parents=True, exist_ok=False)
    binary = output / "HPreview"
    subprocess.run(["bash", root/"build.sh", output], check=True)
    subprocess.run([binary, "--test"], check=True)
    subprocess.run([binary, "--samples", output], check=True)
    check({p.stem for p in output.glob("*.png")} == STATES, "missing pose samples")
    demo = subprocess.check_output([binary, "--simulate"])
    check(demo == subprocess.check_output([binary, "--simulate"]), "non-deterministic replay")
    rows = [json.loads(line) for line in demo.splitlines()]
    check({r["state"] for r in rows} == STATES and len(rows) == 541, "offline cycle")
    (output/"cycle.jsonl").write_bytes(demo)
    check(subprocess.run([binary, "--state", "unknown"], capture_output=True).returncode == 1, "bad intent")
    verify(binary, output, 1, True)
    verify(binary, output, args.seconds, False)


if __name__ == "__main__":
    main()
