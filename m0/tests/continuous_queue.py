"""Bounded discovery and cursor history on real completed turns via the private Host."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from aetheria_m0.__main__ import request
from aetheria_m0.identity import new_id
from m0.tests.identity_integration import create, send, state
from m0.tests.integration import eventually, ready
from m0.tests.live_integration import configure, host
from m0.tests.provider import provider


async def offline(root):
    with subprocess.Popen([sys.executable,"-Bm","aetheria_m0","--state",str(root),"start","--adapter","mock"]) as process:
        try:
            await eventually(lambda:request(root,"status"),lambda r:r["runtime"]=="ready","local Host startup")
            _, scope = await create(root,"离线发现")
            owner = (await request(root,"owner"))["owner_id"]
            async def status():
                return await request(root,"cognition_status",owner_id=owner,**scope)
            for enabled in (False,True):
                view = await status()
                if enabled:
                    await request(root,"cognition_mode",owner_id=owner,**scope,mode="local",revision=view["revision"])
                op = new_id()
                await send(root,scope,op,"我喜欢喝红茶。")
                await state(root,scope,op,"completed")
                view = await status()
                assert len(view["items"]) == int(enabled) and view["used"] == view["sent"] == 0
            return dict(adapter="mock",completed_turns=2,local_opportunities=1,admissions=0,model_http=0)
        finally:
            process.terminate()
            process.wait(timeout=10)


async def run(root, dsh, endpoint):
    cfg = configure(root, endpoint, calls=64)
    env = {**os.environ, cfg["credential_ref"]: endpoint.key}
    endpoint.responder = lambda *_: "合成回复"
    text = "我喜欢喝绿茶。"
    with host(root, dsh, env):
        await ready(root)
        _, scope = await create(root, "队列专项")
        owner = (await request(root, "owner"))["owner_id"]
        async def cmd(method, **params):
            return await request(root, "cognition_" + method, owner_id=owner, **scope, **params)
        async def turn(message):
            op = new_id()
            await send(root, scope, op, message)
            return await state(root, scope, op, "completed")
        initial = await cmd("status")
        await turn(text)
        assert not (await cmd("status"))["items"]
        await cmd("mode", mode="local", revision=initial["revision"])
        excluded = ("我今天路过河边。", "我希望你先概括重点。", "我喜欢喝绿茶，我的病历在桌上。",
                    "如果我喜欢喝绿茶。", "我猜用户喜欢茶。", "我说“我喜欢喝绿茶”。")
        for msg in excluded:
            await turn(msg)
        assert not (await cmd("status"))["items"]
        for _ in range(34):
            await turn(text)
        page = await cmd("status")
        assert len(page["items"]) == 32 and page["next_cursor"]
        more = await cmd("history", before=page["next_cursor"])
        assert not more["next_cursor"] and len(more["items"]) == 2
        rows = page["items"] + more["items"]
        assert len({row["source_event_id"] for row in rows}) == 34
        assert sum(row["status"] == "pending" for row in rows) == 16
        assert sum(row["status"] == "queue_full" for row in rows) == 18
        review = await cmd("review", maximum=1, days=7)
        await cmd("authorize", maximum=1, days=7, review=review["review"])
        async def pulse():
            await request(root,"proactive_presence",**scope,surface_id="queue-native",available=True)
        for _ in range(4):
            await pulse()
            await asyncio.sleep(2)
        before = await cmd("status")
        assert before["used"] == before["sent"] == 0
        retired = await cmd("mode", mode="closed", revision=before["revision"])
        assert all(row["status"] != "pending" and row["text"] is None for row in retired["items"])
        reopened = await cmd("mode", mode="local", revision=retired["revision"])
        assert reopened["maximum"] == reopened["used"] == reopened["sent"] == 0
        assert len(endpoint.requests) == len(excluded) + 35 and not endpoint.discovery_requests
    return dict(ordinary_http=len(endpoint.requests), excluded=len(excluded), eligible=34, queued=16,
                queue_full=18, pages=[32,2], auto_admissions=0, auto_http=0, reopened_grant=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir="/tmp") as folder, provider() as endpoint:
        result=asyncio.run(run(Path(folder),args.dsh,endpoint))
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        result["offline"]=asyncio.run(offline(Path(folder)))
    args.output.write_text(json.dumps(result,indent=2))
