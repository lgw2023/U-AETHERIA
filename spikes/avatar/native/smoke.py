"""Exercise first-run detection in a relocated candidate with no developer environment."""
import argparse
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from aetheria_m0.__main__ import request
from aetheria_m0.wire import ProtocolError


async def check(app, root, package):
    state = root/"profile"
    state.mkdir(mode=0o700)
    if package:
        for suffix in ("", ".sig"):
            shutil.copyfile(str(package)+suffix, state/("stage.avatar"+suffix))
    env = dict(HOME=str(root), PATH="/usr/bin:/bin", AETHERIA_STATE=str(state), AETHERIA_OFFLINE="1")
    proc = subprocess.Popen([app/"Contents/MacOS/Aetheria"], cwd=root, env=env)
    try:
        async with asyncio.timeout(25):
            while proc.poll() is None:
                with suppress(OSError, ProtocolError):
                    status = await request(state, "status")
                    desktop = status.get("desktop")
                    if desktop and (not package or desktop["frames"] > 5):
                        break
                await asyncio.sleep(.2)
            else:
                raise RuntimeError("premature exit")
        assert desktop["pid"] == proc.pid and desktop["visible"] == bool(package)
        assert not package or desktop["transparent"]
        assert status["runtime"] == "unconfigured"
        created = await request(state, "character_create", profile={"display_name": "栖光"})
        await request(state, "conversation_create", character_id=created["character_id"])
        await request(state, "stop")
        assert await asyncio.to_thread(proc.wait, 15) == 0
        assert not (state/"host.sock").exists()
        for pid in (status["host_pid"], status["core_pid"]):
            with suppress(ProcessLookupError):
                os.kill(pid, 0)
                raise RuntimeError("child survived")
        print(json.dumps(dict(desktop=desktop, runtime=status["runtime"], created=True, remaining=[])))
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/private/tmp") as folder:
        root = Path(folder)
        app = root/"U-AETHERIA.app"
        subprocess.run(["ditto", args.app, app], check=True)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
        asyncio.run(check(app, root, args.package))


if __name__ == "__main__":
    main()
