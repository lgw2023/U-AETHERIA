"""Synthetic loopback requests only. Never accept a credential or profile from the caller."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile
from unittest.mock import patch

from aetheria_m0.identity import new_id
from m0.tests.identity_integration import create, request, send, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.live_integration import configure
from m0.tests.model_gateway_integration import submit, completed
from m0.tests.proactive_generation_races import scenario
from m0.tests.provider import provider
from m0.tests.test_evidence_verifier import example, intent


def wire(obj):
    return json.dumps(obj, ensure_ascii=False)


async def hot(dsh):
    async with scenario(dsh) as s:
        assert s.core.schema
        s.enable()
        calls = []
        results = iter([{}, dict(action="no_reply_this_turn"), None, dict(negated=True), None])

        async def classify(instruction, text):
            assert not s.db.in_transaction and "intent_decision_v1" in instruction
            calls.append(text)
            args = next(results)
            return "{" if args is None else intent(text, **args)

        s.core.config.local_intent = classify
        for text in ("晚些再来", "这回留白"):
            cmd = dict(method="submit", operation=new_id(), text=text, **s.scope._asdict())
            row = await s.core.command(cmd)
            until = s.policy.settings(s.scope)["paused_until"]
            assert until and row["turn_state"] == "completed"
            assert (await s.core.command(cmd)) == row and s.policy.settings(s.scope)["paused_until"] == until
        assert len(calls) == 2 and not s.endpoint.requests and not row["response"]
        good = wire(example())
        replies = iter([good, wire(example("草稿", "fact", "other", "假的")), good])
        s.endpoint.responder = lambda *_: next(replies)
        text = "搬完家只剩下风铃了"
        hold = s.endpoint.hold(text)
        op = await submit(s, text)
        try:
            await s.wait(lambda: s.endpoint.requested[text] or s.core.runtime.done(), renew=False)
            if s.core.runtime.done():
                s.core.runtime.result()
            row = s.core.store.get(op)
            prefix = await s.core.command(dict(method="stream_prefix", operation=op, turn_id=row["turn_id"],
                                               **s.scope._asdict()))
            assert prefix["prefix"] is None and s.core.review_operation == op
        finally:
            hold.set()
        await completed(s, op)
        assert s.core.store.get(op)["response"] == example()["reply"]
        op = await submit(s, "不必暂停。")
        await s.wait(lambda: s.core.store.get(op)["turn_state"] == "failed", renew=False)
        row = await s.core.command(dict(method="get", operation=op, **s.scope._asdict()))
        assert row["failure"] == "grounded_reply_rejected" and row["retryable"] and not row["response"]
        op = await submit(s, "想再听听吗")
        await completed(s, op)
        archive = s.endpoint.archives[calls[-1]]
        assert "草稿" not in wire(archive) and "claims" not in wire(archive)
        assert len(s.endpoint.requests) == 3 and len(calls) == 5
        assert all("grounded_reply_v1" in r["system"] for r in s.endpoint.requests)
        return dict(hot="completed", posts=3, silent=1, pause=1, rejected=1, replay_posts=0)


@asynccontextmanager
async def boot(root, key, mode, dsh):
    env = dict(PATH="/usr/bin:/bin", HOME=str(root), AETHERIA_TRIAL_KEY=key, AETHERIA_UNIFIED_GATEWAY="1",
               AETHERIA_SCHEMA_PIPELINE=str(mode), TMPDIR=tempfile.gettempdir())
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-Bm", "aetheria_m0", "--state", root, "start", "--adapter", "live",
        "--node", shutil.which("node"), "--dsh", dsh, env=env, stdout=asyncio.subprocess.DEVNULL)
    try:
        await ready(root)
        yield proc
    finally:
        if proc.returncode is None:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 15)


async def cold(dsh, mode, expected):
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        root = Path(tmp).resolve()
        route = configure(root, endpoint, calls=4)
        witness = root / "live-runtime" / route["approved_scope"] / "witness"
        if mode:
            endpoint.responder = lambda *_: "invalid" if expected == "failed" else wire(example())
        async with boot(root, endpoint.key, mode, dsh) as proc:
            _, scope = await create(root, "fixture-role")
            hold = endpoint.hold("cold", before_text=True)
            await send(root, scope, "cold", "cold")
            row = await eventually(lambda: request(root, "get", operation="cold", **scope),
                                   lambda r: endpoint.requested["cold"] and r["turn_state"] == "running", "send")
            status = await request(root, "status")
            core = status["core_pid"]
            proof = witness / ("proof-" + row["session"] + ".json")

            async def published():
                return proof.exists()

            os.kill(core, signal.SIGSTOP)
            try:
                hold.set()
                await eventually(published, bool, "missing witness", 15)
                proc.kill()
                await proc.wait()
                os.killpg(core, signal.SIGKILL)
                await gone(core)
                await gone(status["dsh_pid"])
            finally:
                if proc.returncode is None:
                    os.kill(core, signal.SIGCONT)
        for part, desc in json.loads(proof.read_text())["files"].items():
            body = (witness / (row["session"] + "." + part)).read_bytes()
            assert desc == dict(bytes=len(body), sha256=hashlib.sha256(body).hexdigest())
        if expected == "unknown":
            data = witness / (row["session"] + ".sse")
            data.write_bytes(data.read_bytes()[:-1])
        for _ in range(2):
            async with boot(root, endpoint.key, 1-mode, dsh):
                current = await state(root, scope, "cold", expected)
                reply = example()["reply"] if mode else "synthetic reply"
                assert current["response"] == (reply if expected == "completed" else None)
                if expected == "failed":
                    assert current["failure"] == "grounded_reply_rejected" and current["retryable"]
                assert len(endpoint.requests) == 1 and not endpoint.discovery_requests
        return dict(schema=mode, reboot=1-mode, cold=expected, posts=1, recovery_posts=0)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True)
    with patch.dict(os.environ, AETHERIA_SCHEMA_PIPELINE="1", AETHERIA_UNIFIED_GATEWAY="1"), (
            args.output / "results.jsonl").open("x") as out:
        print(wire(await hot(args.dsh)), file=out, flush=True)
        for mode, expected in [(1, "completed"), (1, "failed"), (1, "unknown"), (0, "completed")]:
            print(wire(await cold(args.dsh, mode, expected)), file=out, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
