"""Cold-upgrade a database written by the actual A29 Host, retaining its spent budget."""
import argparse
import asyncio
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from aetheria_m0.__main__ import request
from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.identity import new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from m0.tests.identity_integration import create, expect_rejected, send, state
from m0.tests.integration import eventually, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider


@contextmanager
def previous_host(runtime, root, dsh, env):
    # cwd and PYTHONPATH must both select the old package, including child Core.
    env = {**env, "PYTHONPATH": str(runtime)}
    cmd = [sys.executable, "-Bm", "aetheria_m0", "--state", str(root), "start",
           "--adapter", "live", "--node", shutil.which("node"), "--dsh", str(dsh)]
    with subprocess.Popen(cmd, cwd=runtime, env=env) as proc:
        try:
            yield
        finally:
            proc.terminate()
            proc.wait(timeout=15)


async def exercise(root, runtime, dsh, endpoint):
    route = configure(root, endpoint, categories=MEMORY_CATEGORIES)
    env = {**os.environ, route["credential_ref"]: endpoint.key}
    endpoint.responder = lambda *_: '{"kind":"no_candidate"}'

    async def cmd(method, **fields):
        return await request(root, "cognition_" + method, **binding, **fields)

    async def turn(text):
        operation = new_id()
        await send(root, scope, operation, text)
        await state(root, scope, operation, "completed")

    async def pulse():
        await request(root, "proactive_presence", **scope, surface_id="upgrade-fixture", available=True)
        return await cmd("status")

    async def review():
        return await cmd("review", days=1, maximum=2)

    async def authorize(plan):
        return await cmd("authorize", days=1, maximum=2, review=plan["review"])

    with previous_host(runtime, root, dsh, env):
        await ready(root)
        _, scope = await create(root, "规则升级验收")
        binding = {**scope, "owner_id": (await request(root, "owner"))["owner_id"]}
        await cmd("mode", mode="local", revision=(await cmd("status"))["revision"])
        await authorize(await review())
        await turn("我喜欢喝红茶。")
        await eventually(pulse, lambda s: s["items"][0]["status"] == "no_candidate", "A29 spend")
        await turn("我喜欢喝热咖啡。")
        await turn("下雨的时候我才喝姜茶。")
        previous = await cmd("status")
        stale = await review()
        assert previous["used"] == previous["sent"] == 1 and len(previous["items"]) == 2
        pending = previous["items"][0]
        assert pending["status"] == "pending"
        select = dict(**binding, source_event_id=pending["source_event_id"], start=0,
                      end=len(pending["text"]), renderer_pid=os.getpid(), request_key=new_id())
        manual = await request(root, "assisted_preview", **select)
        await request(root, "assisted_authorize", **binding, review=manual["review"], max_calls=1)
    with closing(sqlite3.connect(root/"core.sqlite")) as db:
        old_grant, = db.execute("SELECT id FROM continuous_grants WHERE enabled").fetchone()
        assert db.execute("SELECT DISTINCT rules,grant_id FROM cognition_opportunities").fetchall() == [
            ("whole-owner-zh-1", old_grant)]
    with host(root, dsh, env):
        await ready(root)
        loaded = await cmd("status")
        assert loaded["maximum"] == 0 and loaded["used"] == loaded["sent"] == 1
        assert loaded["items"][0]["status"] == "revoked"
        assert (await request(root, "assisted_preview", **select))["authorized"]
        await expect_rejected(root, "authorization_changed", "cognition_authorize",
                              **binding, days=1, maximum=2, review=stale["review"])
        await turn("我想读带地图的航海小说。")
        renewed = await authorize(await review())
        assert renewed["used"] == renewed["sent"] == 1 and renewed["maximum"] == 2
        await turn("下雨的时候我才喝姜茶。")
        with closing(sqlite3.connect(root/"core.sqlite")) as db:
            current, = db.execute("SELECT id FROM continuous_grants WHERE enabled").fetchone()
            rows = db.execute("SELECT grant_id,rules FROM cognition_opportunities ORDER BY rowid").fetchall()
            assert current != old_grant and rows == [
                (old_grant, "whole-owner-zh-1"), (old_grant, "whole-owner-zh-1"),
                (None, "whole-owner-zh-2"), (current, "whole-owner-zh-2")]
    assert not endpoint.discovery_requests
    assert len(endpoint.requests) == 6 and sum(r.get("system") == INSTRUCTION for r in endpoint.requests) == 1
    return dict(old_opportunities=2, retained_used=1, retained_sent=1, maximum=2,
                manual_authorized=True, ordinary_http=5, old_auto_http=1, upgraded_auto_http=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--a29-runtime", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, provider() as endpoint:
        report = asyncio.run(exercise(Path(tmp), args.a29_runtime.resolve(), args.dsh.resolve(), endpoint))
    args.output.write_text(json.dumps(report, indent=2))
