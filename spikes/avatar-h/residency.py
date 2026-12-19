"""Measure the signed H preview only, without screen or process-list capture."""
from datetime import datetime, timezone
from pathlib import Path
import argparse
import json
import os
import subprocess
import time


def utc():
    return datetime.now(timezone.utc).isoformat()


def run(args):
    if args.output.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        raise ValueError("use a private evidence directory outside the checkout")
    args.output.mkdir(parents=True, exist_ok=False)
    cmd = [args.binary, "--avatar", args.avatar, "--public-key", args.public_key,
           "--seconds", str(args.seconds)]
    if args.mode == "idle":
        cmd.extend(["--state", "idle"])
    if args.mode == "power":
        cmd.append("--power-test")
    started, start = utc(), time.monotonic()
    with (args.output / "preview.log").open("w") as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        try:
            proc.wait(timeout=args.seconds+30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    elapsed = time.monotonic()-start
    text = (args.output / "preview.log").read_text()
    if proc.returncode:
        raise RuntimeError(text)
    try:
        os.kill(proc.pid, 0)
    except ProcessLookupError:
        pass
    else:
        raise RuntimeError("preview still running")
    result = json.loads(text.splitlines()[-1])
    result.update(started=started, ended=utc(), wallSeconds=elapsed, pid=proc.pid,
                  exit=proc.returncode, remaining=[], mode=args.mode)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2)+"\n")
    if not (result["elapsed"] >= args.seconds and result["timerStopped"] and
            result["windowClosed"] and result["transparentFloatingPanel"] and
            result["residentTextures"] <= 24*1024*1024):
        raise RuntimeError("resource or cleanup gate failed")
    if args.mode == "demo":
        if len(result["states"]) != 6 or result["fps"] < 57 or result["reducedFrames"]:
            raise RuntimeError("active six-state demo required")
    else:
        segments = result["segments"]
        if args.mode == "power":
            # WindowServer may acknowledge orderFront/orderOut one runloop later.
            for s in segments:
                if s["mode"] == "hidden" and (s["seconds"] > 0.5 or s["frames"]):
                    raise RuntimeError("unexpected hidden interval")
            segments = [s for s in segments if s["mode"] != "hidden"]
            if [s["mode"] for s in segments] != ["active", "heartbeat", "covered", "active"]:
                raise RuntimeError("expected real occlusion and recovery")
            covered = segments[2]
            if covered["frames"] or covered["seconds"] < args.seconds*0.16:
                raise RuntimeError("covered window did not stop")
            if len(result["states"]) != 6 or any(
                    s["frames"] < 57*s["seconds"] for s in (segments[0], segments[-1])):
                raise RuntimeError("active cadence or recovery failed")
        beats = [s for s in segments if s["mode"] == "heartbeat"]
        if len(beats) != 1 or beats[0]["seconds"] < 8:
            raise RuntimeError("visible idle interval missing")
        beat = beats[0]
        if not (14 <= beat["frames"]/beat["seconds"] < 28 and beat["cpu"] <= 1.5
                and result["breathRange"] > 0.75 and result["fullCloses"] >= 1
                and result["boostFrames"] >= 10):
            raise RuntimeError("heartbeat cadence, CPU, breath or blink failed")
    del result["cpuSamples"]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("binary", "avatar", "public-key", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--mode", choices=["demo", "idle", "power"], default="demo")
    options = parser.parse_args()
    if not 18 <= options.seconds <= 86400:
        parser.error("expected 18...86400 seconds")
    if options.seconds < {"demo": 18, "idle": 25, "power": 60}[options.mode]:
        parser.error("demo needs 18 s, idle 25 s, power 60 s")
    run(options)
