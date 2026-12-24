"""Exercise an instrumented dock binary against a private synthetic Host/Core."""

import argparse
import asyncio
from contextlib import closing, suppress
from datetime import datetime
import json
import os
from pathlib import Path
import runpy
import sqlite3
import subprocess
import sys
import time
import zlib
import struct

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import request  # noqa: E402

seed = runpy.run_path(str(ROOT / "spikes/avatar-h/native/verify.py"))["seed"]


def fixtures(folder):
    folder.mkdir()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    for i, name in enumerate(
        (
            "perch",
            "rest",
            "perch-happy",
            "perch-blink",
            "perch-curious",
            "rest-happy",
            "rest-blink",
            "rest-listening",
            "rest-thinking",
        )
    ):
        pixel = bytes((70 + i * 11, 150, 190, 255))
        row = pixel * 1984 + bytes(64 * 4)
        grip = bytes(800 * 4) + pixel * 320 + bytes(928 * 4)
        raw = (b"\0" + row) * 800 + (b"\0" + pixel * 2048) * 320 + (b"\0" + row) * 864 + (b"\0" + grip) * 64
        header = struct.pack(">IIBBBBB", 2048, 2048, 8, 6, 0, 0, 0)
        (folder / f"{name}.png").write_bytes(
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw, 2))
            + chunk(b"IEND", b"")
        )


async def run(args):
    out = args.output.resolve()
    if out == ROOT or ROOT in out.parents:
        raise ValueError("use a new private directory outside the checkout")
    out.mkdir(mode=0o700)
    state = out / "core"
    state.mkdir(mode=0o700)
    target, _ = seed(state)
    slots = out / "slots"
    fixtures(slots)
    subprocess.run(
        ["xcrun", "clang", "-o", out / "sample", Path(__file__).with_name("dock_sample.c")], check=True
    )
    env = dict(
        HOME=str(out),
        PATH="/usr/bin:/bin",
        AETHERIA_STATE=str(state),
        AETHERIA_PYTHON=sys.executable,
        AETHERIA_NODE="/usr/bin/false",
        AETHERIA_DSH="/dev/null",
        NATIVE_EXERCISE="dock",
        AETHERIA_ENABLE_SIDE_DOCK="1",
        AETHERIA_ENABLE_H_STAGE="1",
        AETHERIA_OFFLINE="1",
        AETHERIA_H_AVATAR=str(args.avatar.resolve()),
    )
    if args.scene:
        env["AETHERIA_H_SCENE_ROOT"] = str(args.scene.resolve())
    log = out / "native.log"
    with log.open("w") as f:
        app = subprocess.Popen(
            [
                args.binary.resolve(),
                "-avatarImage",
                slots / "perch.png",
                "-expandedAvatarImage",
                slots / "rest.png",
                "-expressionDir",
                slots,
            ],
            cwd=ROOT,
            env=env,
            stdout=f,
            stderr=f,
        )

    async def configure(enable):
        scope = dict(**target, owner_id=(await request(state, "owner"))["owner_id"])
        cfg = await request(state, "proactive_status", **scope)
        await request(
            state,
            "proactive_configure",
            **scope,
            request_key="enable" if enable else "disable",
            expected_version=cfg["settings"]["version"],
            change=dict(
                stamp=cfg["stamp"], enabled=enable, frequency="hourly", quiet_start=None, quiet_end=None
            ),
        )

    try:
        async with asyncio.timeout(38):
            while "memory passed slots=7 dual=1" not in log.read_text():
                assert app.poll() is None
                await asyncio.sleep(0.3)
        assert "PASS dock local read once, mock voice and shortcut interruption" in log.read_text()
        reply = await request(state, "status")
        pids = [app.pid, reply["host_pid"], reply["core_pid"]]
        await configure(True)
        async with asyncio.timeout(45):
            while True:
                assert app.poll() is None
                with closing(sqlite3.connect(f"file:{state}/core.sqlite?mode=ro", uri=True)) as db:
                    events = db.execute(
                        "SELECT displayed_at,status FROM proactive_events ORDER BY created_at"
                    ).fetchall()
                if any(t and s == "closed" for t, s in events):
                    break
                await asyncio.sleep(0.4)
        assert "dock invitation displayed and closed" in log.read_text()
        print(
            "PASS stream, cancel, create, rebind, drafts, final, archive, nine slots and displayed → closed",
            flush=True,
        )
        await configure(False)
        await asyncio.sleep(22)
        samples = []
        start = time.monotonic()
        seconds = 180
        for i in range(0, seconds + 1, 5):
            await asyncio.sleep(max(0, start + i - time.monotonic()))
            data = [
                list(map(int, line.split()))
                for line in subprocess.check_output(
                    [out / "sample", *map(str, pids)], text=True
                ).splitlines()
            ]
            report = await request(state, "status")
            info = report["desktop"]
            assert pids == [info["pid"], report["host_pid"], report["core_pid"]]
            assert info["pool_peak"] <= 24 * 1024**2 and info["visible"] and info["transparent"]
            assert not args.scene or info["pool_peak"] >= 19.5 * 1024**2
            samples.append(
                [
                    datetime.now().astimezone().isoformat(),
                    time.monotonic() - start,
                    data,
                    info["pool_peak"],
                    info["frames"],
                ]
            )
            (out / "samples.json").write_text(json.dumps(samples))
        assert samples[-1][4] > samples[0][4]
        elapsed = samples[-1][1] - samples[0][1]
        combined_cpu = 0.0
        for j, k in enumerate(["Desktop", "Host", "Core"]):
            cpu = (samples[-1][2][j][1] - samples[0][2][j][1]) / 1e7 / elapsed
            combined_cpu += cpu
            high = max(s[2][j][0] for s in samples) / 2**20
            peak = samples[-1][2][j][2] / 2**20
            print(k, "max footprint MiB, lifetime peak MiB, single-core CPU %", high, peak, cpu)
            assert max(high, peak) <= 500
        assert max(s[2][0][0] for s in samples) <= 300 * 2**20
        assert combined_cpu < 1.2
        await request(state, "stop")
        assert await asyncio.to_thread(app.wait, 15) == 0 and not (state / "host.sock").exists()
        for pid in pids:
            with suppress(ProcessLookupError):
                os.kill(pid, 0)
                raise RuntimeError("residual process")
        print("PASS clean exit")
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
    for arg in ("binary", "avatar", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--scene", type=Path)
    asyncio.run(run(parser.parse_args()))
