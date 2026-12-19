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
    elif result["parkedTicks"] < 4 or result["frames"] > 920:
        raise RuntimeError("idle scheduler failed")
    del result["cpuSamples"]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for key in ("binary", "avatar", "public-key", "output"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=1800)
    parser.add_argument("--mode", choices=["demo", "idle"], default="demo")
    options = parser.parse_args()
    if not 18 <= options.seconds <= 86400:
        parser.error("expected 18...86400 seconds")
    run(options)
