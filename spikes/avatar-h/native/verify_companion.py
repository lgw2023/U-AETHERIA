"""Exercise an ad-hoc Finder companion with its private sibling assets on macOS."""
import argparse
import asyncio
from contextlib import suppress
from datetime import datetime
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import request
from spikes.avatar.native import release

MIB = 1 << 20


def live(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def capabilities(state):
    try:
        return plistlib.loads((state/"companion.plist").read_bytes())
    except FileNotFoundError:
        return {}


def owns(app, pid):
    if not pid or not live(pid):
        return False
    name = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True)
    return name.stdout.strip() == str(app/"Contents/MacOS/Aetheria")


async def verify(args):
    app, out = args.app.resolve(strict=True), args.output.resolve()
    if out.is_relative_to(ROOT) or out.is_relative_to(app) or app.is_relative_to(ROOT):
        raise ValueError("use a new private evidence folder outside checkout and app")
    os.umask(0o077)
    out.mkdir(parents=True)
    release.run("codesign", "--verify", "--deep", "--strict", app)
    assert release.IDLE in release.audit(app)
    release.run("codesign", "--verify", "--strict", app/release.IDLE)
    contents = app/"Contents"
    res = contents/"Resources"
    manifest = json.loads((res/"build.json").read_bytes())
    assert manifest["commit"] == release.output("git", "rev-parse", "HEAD")
    assert manifest["appearance"] == "qiguang-companion"
    assert all((res/name).is_file() for name in ("Runtime/node", "libpng-LICENSE", "Avatar.p256"))
    info = plistlib.loads((contents/"Info.plist").read_bytes())
    assert info["NSMicrophoneUsageDescription"] and info["NSSpeechRecognitionUsageDescription"]
    release.run("xcrun", "clang", ROOT/"spikes/avatar/native/dock_sample.c", "-o", out/"sample")
    state = out/"core"
    if len(os.fsencode(state)) + 10 > 103:
        raise ValueError("use a shorter evidence path for the Host socket")
    state.mkdir(mode=0o700)
    sock = state/"host.sock"
    crash = state/"native-crash.log"
    before = crash.stat().st_size if crash.exists() else 0
    if sock.exists() or owns(app, capabilities(state).get("pid")):
        raise RuntimeError("companion already running")
    # Only this LaunchServices instance sees the fresh store. No app arguments,
    # global launchctl changes or reads of the user's Companion profile.
    launcher = subprocess.Popen(["/usr/bin/open", "-n", "-W", "--env", f"AETHERIA_STATE={state}",
                                 "--env", f"HOME={out}", "--env", f"CFFIXED_USER_HOME={out}", app],
                                cwd="/", env={"PATH": "/usr/bin:/bin"})
    pid = None
    try:
        async with asyncio.timeout(45):
            while True:
                await asyncio.sleep(.5)
                assert launcher.poll() is None
                cap = capabilities(state)
                if not owns(app, cap.get("pid")):
                    continue
                pid = cap["pid"]
                if cap["C03"] and cap["stage"]["H01"] and cap["stage"]["scene"] and cap["stage"]["H9"] and cap["dock"]:
                    break
        if args.expect_hold:
            assert cap["stage"]["H10"]
            print("PASS H10 loaded in companion", flush=True)
        report = await request(state, "status")
        assert report["adapter"] == "live" and not report["perception_helper_pids"]
        assert not report["idle_metrics"]["samples"]
        pids = [pid, report["host_pid"], report["core_pid"]]
        (out/"pids.json").write_text(json.dumps(pids))
        print("PASS LaunchServices, C03, H01, SceneSlot, H9, nine slots", flush=True)
        if not args.smoke:
            await asyncio.sleep(22)
        start = time.monotonic()
        samples = []
        for offset in ([0, 5] if args.smoke else range(0, args.seconds+1, 5)):
            await asyncio.sleep(max(0, start + offset - time.monotonic()))
            usage = [list(map(int, line.split())) for line in subprocess.check_output(
                [out/"sample", *map(str, pids)], text=True).splitlines()]
            now = time.monotonic()
            report = await request(state, "status")
            assert not report["perception_helper_pids"] and not report["idle_metrics"]["samples"]
            desktop = report["desktop"]
            cap = capabilities(state)
            assert pids == [desktop["pid"], report["host_pid"], report["core_pid"]]
            assert desktop["visible"] and desktop["transparent"] and cap["dock"] and cap["stage"]["H9"]
            assert 19.5*MIB <= desktop["pool_peak"] <= 24*MIB and 0 < cap["stage"]["peak"] <= 19.5*MIB
            samples.append(dict(at=datetime.now().astimezone().isoformat(), seconds=now-start, usage=usage,
                                frames=desktop["frames"], pool=desktop["pool_peak"], scene=cap["stage"]["peak"]))
            pending = out/"samples.tmp"
            pending.write_text(json.dumps(samples, indent=2))
            pending.replace(out/"samples.json")
        assert samples[-1]["frames"] > samples[0]["frames"]
        elapsed = samples[-1]["seconds"] - samples[0]["seconds"]
        cpu = sum(b[1]-a[1] for a, b in zip(samples[0]["usage"], samples[-1]["usage"])) / 1e7 / elapsed
        peaks = [r[2]/MIB for r in samples[-1]["usage"]]
        print("Desktop/Host/Core peak MiB", peaks, "CPU %", cpu, flush=True)
        steady = max(row["usage"][0][0] for row in samples)/MIB
        print("Desktop max sampled MiB", steady, flush=True)
        await request(state, "stop")
        assert await asyncio.to_thread(launcher.wait, 20) == 0
        assert not any(map(live, pids)) and not sock.exists() and crash.stat().st_size == before
        temp = Path(subprocess.check_output(["getconf", "DARWIN_USER_TEMP_DIR"], text=True).strip())
        assert not any(temp.glob(f"ua-work-{pid}-*")), "retained H9 snapshot directory"
        print("PASS clean exit")
        assert max(peaks) <= 500
        if not args.smoke:
            assert steady <= 300 and cpu < 1.2
    finally:
        if owns(app, pid) and sock.exists():
            with suppress(Exception):
                await request(state, "stop")
                await asyncio.to_thread(launcher.wait, 15)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true", help="startup and shutdown only, skip the CPU gate")
    parser.add_argument("--expect-hold", action="store_true", help="require a verified seated hold")
    parser.add_argument("--seconds", type=int, default=180)
    args = parser.parse_args()
    if args.seconds < 180 or args.seconds % 5:
        parser.error("--seconds must be a multiple of 5 and at least 180")
    if not __debug__:
        parser.error("verification requires assertions")
    asyncio.run(verify(args))
