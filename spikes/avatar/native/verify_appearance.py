"""Exercise a PET_INSTRUMENTATION Desktop with a C03 stage and synthetic idle input."""
import argparse
import asyncio
from contextlib import suppress
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time

from verify_dock import ROOT, request, seed


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


async def exercise(args):
    out = args.output.resolve()
    if not __debug__ or out.is_relative_to(ROOT) or len(os.fsencode(out)) > 85:
        raise ValueError("use assertions and a short new directory outside the checkout")
    out.mkdir(mode=0o700)
    state = out/"core"
    state.mkdir(mode=0o700)
    target, _ = seed(state)
    (state/"core.sqlite").chmod(0o600)
    prefs = state/"Desktop/appearance.plist"
    prefs.write_bytes(plistlib.dumps(dict(opacityPercent=40)))
    helper = out/"IdleState"
    subprocess.run(["xcrun", "clang", "-O2", "-fobjc-arc", "-DAETHERIA_IDLE_ONLY", "-DAETHERIA_IDLE_FIXTURE",
                    "-framework", "AppKit", "-framework", "ApplicationServices", "-framework", "Security",
                    ROOT/"spikes/perception/Provider.m", "-o", helper], check=True)
    env = dict(HOME=str(out), CFFIXED_USER_HOME=str(out), PATH="/usr/bin:/bin", AETHERIA_STATE=str(state),
               AETHERIA_PYTHON=sys.executable, AETHERIA_NODE="/usr/bin/false", AETHERIA_DSH="/dev/null",
               AETHERIA_PACKAGE=str(args.stage.resolve()), NATIVE_EXERCISE="appearance",
               AETHERIA_IDLE_HELPER=str(helper), AETHERIA_OFFLINE="1")
    for restart in (False, True):
        log = out/("restore.log" if restart else "appearance.log")
        with log.open("w") as stream:
            app = subprocess.Popen([args.binary.resolve()], cwd=ROOT, env=env, stdout=stream, stderr=stream)

        async def until(predicate):
            async with asyncio.timeout(20):
                while not predicate():
                    assert app.poll() is None, log
                    await asyncio.sleep(.1)

        try:
            await until(lambda: ("PASS cold restore" if restart else "PASS opacity") in log.read_text())
            report = await request(state, "status")
            assert not report["perception_helper_pids"] and not report["idle_metrics"]["cached"]
            if restart:
                assert plistlib.loads(prefs.read_bytes()) == dict(zoomStep=1, opacityPercent=100, positionLocked=False,
                    hasSavedPlacement=False, displayID=0, anchorX=0, anchorY=0)
                print("PASS restart, placement, escape, defaults")
            else:
                scope = dict(**target, owner_id=(await request(state, "owner"))["owner_id"])
                cfg = await request(state, "proactive_status", **scope)
                assert cfg["context"]["supported"] and not cfg["context"]["enabled"]
                await request(state, "proactive_configure", **scope, request_key="enable",
                              expected_version=cfg["settings"]["version"],
                              change=dict(stamp=cfg["stamp"], enabled=True, frequency="hourly",
                                          quiet_start=None, quiet_end=None))
                print("PASS locked click/drag, unlocked placement, context supported, default no helper", flush=True)
                for i, (hours, stopped) in enumerate(((8, "paused"), (4, "capture_changed"), (1, "off"))):
                    (state/f"lease-{i}").touch()
                    async with asyncio.timeout(20):
                        while True:
                            assert app.poll() is None, log
                            ctx = (await request(state, "proactive_status", **scope))["context"]
                            status = await request(state, "status")
                            if ctx["state"] == "idle" and status["idle_metrics"]["cached"]:
                                break
                            await asyncio.sleep(.1)
                    # Start with the longest grant. A shorter existing grant would cap a new lease.
                    assert 0 <= hours*3600000 - (ctx["expires_at"] - time.time()*1000) < 20000
                    pids = status["perception_helper_pids"]
                    assert set(pids) == {"idle_state"} and not gone(pids["idle_state"])
                    (state/f"sample-{i}").touch()
                    await until(lambda: f"idle controls complete {i}" in log.read_text())
                    assert (await request(state, "proactive_status", **scope))["context"]["state"] == stopped
                    status = await request(state, "status")
                    assert not status["perception_helper_pids"] and gone(pids["idle_state"])
                    assert not status["idle_metrics"]["cached"] and not status["idle_metrics"]["markers"]
                    print(f"PASS {hours}h → idle → {stopped}, PID reaped and cache empty", flush=True)
            await request(state, "stop")
            assert await asyncio.to_thread(app.wait, 15) == 0 and not (state/"host.sock").exists()
            assert gone(report["host_pid"]) and gone(report["core_pid"])
        finally:
            if app.poll() is None:
                with suppress(Exception):
                    await request(state, "stop")
                    await asyncio.to_thread(app.wait, 10)
                if app.poll() is None:
                    app.terminate()
                    await asyncio.to_thread(app.wait, 10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "stage", "output"):
        parser.add_argument(arg, type=Path)
    asyncio.run(exercise(parser.parse_args()))
