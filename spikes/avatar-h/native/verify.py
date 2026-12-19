"""Opt-in native exercise. Run from the checkout with an instrumented binary only."""
import argparse
import asyncio
from contextlib import closing, suppress
import json
import os
import plistlib
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import request
from aetheria_m0.store import Store
from aetheria_m0.wire import ProtocolError
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


def seed(state):
    with closing(Store(state/"core.sqlite")) as store:
        _, scope = new_conversation(store, "栖光")
        key = scope.character_id
        event = source(store, scope, "origin", "我喜欢咖啡")
        candidate = store.memory.extract(key, event)["candidate_id"]
        memory = store.memory.review(key, candidate, "accept-test",
                                     dict(action="accept", expected_version=1))["memory_id"]
        target = dict(character_id=key, conversation_id=scope.conversation_id)
        ui = state/"Desktop"
        ui.mkdir()
        (ui/"sound.plist").write_bytes(plistlib.dumps(dict(feedback=False, read=False)))
        (ui/"chat-binding.json").write_text(json.dumps(dict(core=str(state), **target)))
        return target, memory


async def check(args, label, base=None, enabled=True):
    root = args.output/label
    root.mkdir(mode=0o700)
    state = root/"core"
    state.mkdir(mode=0o700)
    target, memory = seed(state)
    file = root/"test.avatar"
    sig = root/"test.avatar.sig"
    signed = Path(str(args.avatar)+".sig").read_bytes()
    shutil.copyfile(args.avatar, file)
    sig.write_bytes(signed)
    env = dict(HOME=str(root), PATH="/usr/bin:/bin", AETHERIA_STATE=str(state),
               AETHERIA_NODE="/usr/bin/false", AETHERIA_DSH="/dev/null",
               AETHERIA_PYTHON=sys.executable, NATIVE_EXERCISE="invite",
               AETHERIA_H_AVATAR=str(file), AETHERIA_OFFLINE="1")
    if enabled:
        env["AETHERIA_ENABLE_H_STAGE"] = "1"
    if base:
        env["AETHERIA_PACKAGE"] = str(base)
    record = root/"native.log"
    with record.open("w") as stream:
        app = subprocess.Popen([args.binary], cwd=ROOT, env=env, stdout=stream, stderr=stream)
    identity = None
    samples = []
    active = None

    async def observe(route):
        nonlocal identity
        first = None
        async with asyncio.timeout(24):
            while True:
                assert app.poll() is None, record
                with suppress(OSError, ProtocolError):
                    reply = await request(state, "status")
                    info = reply.get("desktop")
                    if info and reply.get("core_pid"):
                        assert info["pid"] == app.pid
                        current = (reply["host_pid"], reply["core_pid"])
                        if identity is None:
                            identity = current
                        assert identity == current
                        if info["visible"] and info["frames"] and info["transparent"] and info["pool_peak"]:
                            actual = "H" if info["pool_peak"] == args.resident else "C03"
                        else:
                            actual = "chat" if not info["visible"] and not info["pool_peak"] else "opening"
                        if route != actual:
                            first = None
                        elif first is None:
                            first = info["frames"]
                        elif route == "chat" or info["frames"] > first:
                            break
                await asyncio.sleep(.15)
        assert (await request(state, "get", operation="origin", **target))["turn_state"] == "completed"
        with closing(sqlite3.connect(f"file:{state}/core.sqlite?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT * FROM memory_versions WHERE memory_id=?", (memory,)).fetchall()
            assert len(rows) == 1 and "咖啡" in str(rows)
        binding = json.loads((state/"Desktop/chat-binding.json").read_text())
        assert all(binding[k] == v for k, v in target.items())
        if active is not None:
            turn = await request(state, "get", operation="live", **target)
            assert turn["turn_state"] == "running" and (turn["session"], turn["turn_id"]) == active
            prefix = await request(state, "stream_prefix", operation="live", turn_id=active[1], **target)
            assert prefix["prefix"]["text"] == "mock"
        samples.append(dict(route=route, **info))
        print(label, route, info, flush=True)

    fallback = "C03" if base else "chat"
    try:
        if not enabled:
            await asyncio.sleep(3)
            await observe(fallback)
        else:
            await observe("H")
            await request(state, "submit", operation="live", text="hold", **target)
            async with asyncio.timeout(10):
                while not (await request(state, "events", operation="live", after=0, **target))["deltas"]:
                    await asyncio.sleep(.1)
            await request(state, "submit", operation="after", text="你好", **target)
            turn = await request(state, "get", operation="live", **target)
            active = turn["session"], turn["turn_id"]
            sig.write_bytes(bytes(len(signed)))
            await observe(fallback)
            sig.write_bytes(signed)
            await observe("H")
            file.unlink()
            await observe(fallback)
            shutil.copyfile(args.avatar, file)
            await observe("H")
            # The in-flight turn must remain cancellable after all four swaps.
            assert (await request(state, "cancel", operation="live", **target))["accepted"]
            async with asyncio.timeout(10):
                while True:
                    after = await request(state, "get", operation="after", **target)
                    if after["turn_state"] == "completed":
                        break
                    await asyncio.sleep(.2)
            live = await request(state, "get", operation="live", **target)
            assert live["turn_state"] == "cancelled" and (live["session"], live["turn_id"]) == active
            active = None
            if label == "invite":
                scope = dict(**target, owner_id=(await request(state, "owner"))["owner_id"])
                cfg = await request(state, "proactive_status", **scope)
                await request(state, "proactive_configure", **scope, request_key="enable",
                              expected_version=cfg["settings"]["version"],
                              change=dict(stamp=cfg["stamp"], enabled=True, frequency="hourly",
                                          quiet_start=None, quiet_end=None))
                async with asyncio.timeout(65):
                    while True:
                        with closing(sqlite3.connect(f"file:{state}/core.sqlite?mode=ro", uri=True)) as db:
                            events = db.execute("SELECT displayed_at,status FROM proactive_events ORDER BY created_at").fetchall()
                        if len(events) >= 2 and events[0][0] and events[1][0] and events[1][1] == "closed":
                            break
                        await asyncio.sleep(.5)
                await observe("H")
                assert record.read_text().count("bubble draw metal/invite-") >= 2
        await request(state, "stop")
        assert await asyncio.to_thread(app.wait, 15) == 0 and not (state/"host.sock").exists()
        for pid in identity:
            with suppress(ProcessLookupError):
                os.kill(pid, 0)
                raise RuntimeError("child survived")
        (root/"result.json").write_text(json.dumps(dict(host_core=identity, samples=samples,
            memory=True, binding=True, cleanup=True), indent=2))
    finally:
        if app.poll() is None:
            with suppress(Exception):
                await request(state, "stop")
                await asyncio.to_thread(app.wait, 10)
            if app.poll() is None:
                app.terminate()
                app.wait(timeout=10)


async def main():
    parser = argparse.ArgumentParser()
    for name in ("binary", "output", "avatar", "c03"):
        parser.add_argument("--"+name, required=True, type=Path)
    parser.add_argument("--resident", type=int, required=True)
    args = parser.parse_args()
    if not __debug__ or not args.output.is_absolute():
        parser.error("use assertions and an absolute output directory")
    assert not args.output.resolve().is_relative_to(ROOT) and len(os.fsencode(args.output.resolve())) < 75
    args.output.mkdir(mode=0o700)
    await check(args, "off", args.c03, False)
    await check(args, "plain", enabled=False)
    await check(args, "switch", args.c03)
    await check(args, "invite")


if __name__ == "__main__":
    asyncio.run(main())
