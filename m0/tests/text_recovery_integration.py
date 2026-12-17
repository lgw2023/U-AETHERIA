"""Run the v25 mixed-format rollback control and the v26 upgrade on independent profiles."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import signal
import sqlite3
import sys

from aetheria_m0.__main__ import request
from m0.tests.identity_integration import create, send, seeing_delta, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider


async def start(tree, profile, node, dsh, credential):
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-Bm", "aetheria_m0", "--state", profile, "start",
        "--adapter", "live", "--node", node, "--dsh", dsh, cwd=tree,
        env={"PATH": "/usr/bin:/bin", "HOME": str(profile.parent),
             "AETHERIA_TRIAL_KEY": credential, "PYTHONDONTWRITEBYTECODE": "1"},
        stdout=asyncio.subprocess.DEVNULL)
    return process, await ready(profile)


@asynccontextmanager
async def running(tree, profile, node, dsh, credential):
    proc, status = await start(tree, profile, node, dsh, credential)
    try:
        yield proc, status
    finally:
        if proc.returncode is None:
            await request(profile, "stop")
        await asyncio.wait_for(proc.wait(), 12)


async def crash_at_marker(proc, profile, scope, op, endpoint, proof, published):
    hold = endpoint.hold(op)
    await send(profile, scope, op, op)
    await seeing_delta(profile, scope, op)
    row = await request(profile, "get", operation=op, **scope)
    status = await request(profile, "status")
    core, worker = status["core_pid"], status["dsh_pid"]
    os.kill(core, signal.SIGSTOP)
    try:
        hold.set()
        result = await eventually(lambda: published(row, proof), bool, "missing durable terminal", 15)
        proc.kill()
        await proc.wait()
        os.killpg(core, signal.SIGKILL)
        await gone(core)
        await gone(worker)
        return row, result
    finally:
        hold.set()
        if proc.returncode is None:
            os.kill(core, signal.SIGCONT)


async def exercise(args, candidate, output, schema):
    root = output / "db"
    root.mkdir(mode=0o700, parents=True)
    with provider() as endpoint:
        route = configure(root, endpoint, calls=16)
        grant = root / "live-runtime" / route["approved_scope"]
        reader = candidate / "aetheria_m0/text_dsh_read.mjs"

        async def legacy_published(row, proof):
            target = dict(messageId=row["message"], turn=row["turn"], attemptId=row["attempt"], terminal=True)
            proc = await asyncio.create_subprocess_exec(args.node, reader, args.dsh, stdin=asyncio.subprocess.PIPE,
                                                        stdout=asyncio.subprocess.PIPE)
            output, _ = await proc.communicate(json.dumps(dict(root=str(proof), session=row["session"],
                                                               targets=[target])).encode())
            if proc.returncode == 0:
                records = json.loads(output)
                if records and records[0].get("kind") == "completed":
                    return records[0]

        async def text_published(row, proof):
            marker = proof / f'proof-{row["session"]}.json'
            return marker if marker.exists() else None

        async with running(args.baseline, root, args.node, args.dsh, endpoint.key) as (proc, _):
            _, scope = await create(root, "A41 兼容性")
            await send(root, scope, "a40-settled", "a40-settled")
            await state(root, scope, "a40-settled", "completed")
            sessions = grant / "dsh/sessions"
            old, _ = await crash_at_marker(proc, root, scope, "a40-cold", endpoint, sessions, legacy_published)

        async def recover(binary, expected):
            tool = await asyncio.create_subprocess_exec(binary, "--state", root, stdout=asyncio.subprocess.PIPE,
                                                        env={"PATH": "/usr/bin:/bin"})
            data, _ = await tool.communicate()
            if tool.returncode:
                raise RuntimeError(f"recovery exit {tool.returncode}")
            result = json.loads(data)
            assert result["schema"] == expected
            return result

        # Finish outstanding SDK evidence with its own reader before upgrading.
        legacy = None
        if schema == 26:
            legacy = await recover(args.v25_recovery, 25)
            assert legacy["operations"] == [["a40-cold", "DSH", "completed"]]
        parked = grant / "dsh/sessions-parked"
        sessions.rename(parked)
        witness = grant / "witness"
        async with running(candidate, root, args.node, args.dsh, endpoint.key) as (proc, status):
            assert status["route_ready"] and not status["text_worker_ready"]
            await send(root, scope, "a41-settled", "a41-settled")
            await state(root, scope, "a41-settled", "completed")
            fresh, marker = await crash_at_marker(proc, root, scope, "a41-cold", endpoint, witness, text_published)
        saved = marker.with_suffix(".parked")
        marker.rename(saved)
        async with running(candidate, root, args.node, args.dsh, endpoint.key) as (proc, _):
            corrupt, corrupt_marker = await crash_at_marker(proc, root, scope, "a41-corrupt", endpoint, witness, text_published)
        saved.rename(marker)
        parked.rename(sessions)
        raw = witness / (corrupt["session"] + ".sse")
        raw.write_bytes(raw.read_bytes()[:-1])
        database = root / "core.sqlite"
        identity = database.stat().st_ino

        binary = args.recovery if schema == 26 else args.v25_recovery
        settled = await recover(binary, schema)
        if schema == 25:
            assert ["a40-cold", "DSH", "completed"] in settled["operations"]
        else:
            assert len(settled["operations"]) == 2 and legacy["owner_id"] == settled["owner_id"]
            assert all(op[0] != "a40-cold" for op in settled["operations"])
            old_reader = await asyncio.create_subprocess_exec(
                args.v25_recovery, "--state", root, stderr=asyncio.subprocess.PIPE, env={"PATH": "/usr/bin:/bin"})
            _, err = await old_reader.communicate()
            assert old_reader.returncode == 1 and b"unsupported_version" in err
        assert ["a41-cold", "B", "completed"] in settled["operations"]
        assert ["a41-corrupt", "B", "unknown"] in settled["operations"]
        repeat = await recover(binary, schema)
        assert repeat["operations"] == [["a41-corrupt", "B", "unknown"]]
        reopen = args.baseline if schema == 25 else candidate
        async with running(reopen, root, args.node, args.dsh, endpoint.key):
            for op in ("a40-settled", "a41-settled", "a40-cold", "a41-cold"):
                assert (await state(root, scope, op, "completed"))["response"] == "synthetic reply"
            await state(root, scope, "a41-corrupt", "unknown")
        assert database.stat().st_ino == identity
        with sqlite3.connect(database) as db:
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert db.execute("PRAGMA user_version").fetchone() == (schema,)
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            assert db.execute("SELECT count(*) FROM live_admissions").fetchone() == (5,)
        assert len(endpoint.requests) == 5 and endpoint.discovery_requests == 0
        (output / "summary.json").write_text(json.dumps(
            dict(schema=schema, legacy=legacy, settled=settled, retry=repeat, same_database=True, posts=5, cold_posts=0,
                 provider_requests=0, a40_session=old["session"], a41_session=fresh["session"]), indent=2))


async def test(args):
    await exercise(args, args.v25_tree, args.output / "v25", 25)
    await exercise(args, Path(__file__).resolve().parents[2], args.output / "v26", 26)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "output", "node", "dsh", "recovery", "v25-tree", "v25-recovery"):
        parser.add_argument("--" + name, type=Path, required=True)
    asyncio.run(test(parser.parse_args()))
