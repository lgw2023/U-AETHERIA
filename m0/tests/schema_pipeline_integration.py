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
        replay = await s.core.command(dict(method="submit", operation=op, text="不必暂停。", **s.scope._asdict()))
        assert replay == row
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


async def memory(dsh):
    from aetheria_m0 import memory_api
    from aetheria_m0.identity import valid_id, Rejected
    from aetheria_m0.live import MEMORY_CATEGORIES
    from aetheria_m0.schema_pipeline import MEMORY_INSTRUCTION
    from m0.tests.model_gateway_integration import cognition
    from m0.tests.test_memory import scopes_card
    from m0.tests.test_schema_pipeline import proposal

    entered, release = asyncio.Event(), asyncio.Event()
    sent = []

    async def infer(binding, instruction, text, guard):
        assert instruction == MEMORY_INSTRUCTION and binding["credential_ref"] == "SCHEMA_FIXTURE"
        guard()
        sent.append(text)
        if len(sent) == 2:
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
        return proposal(text)

    binding = dict(purpose="api_full_message", provider="dashscope", model="fixture", max_tokens=512,
                   messages_url="https://fixture.invalid", credential_ref="SCHEMA_FIXTURE")
    with patch.dict(os.environ, SCHEMA_FIXTURE="synthetic-only"), patch.object(memory_api, "binding", return_value=binding), \
            patch.object(memory_api, "infer", side_effect=infer):
        async with scenario(dsh, MEMORY_CATEGORIES) as s:
            s.endpoint.responder = lambda *_: wire(example())
            c = s.core.continuous
            s.enable()

            def pulse():
                s.delivery("presence", available=True, cognition_idle=True)

            pulse()
            cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
            with patch.object(s.core, "schema", False):
                old = cognition(s, "api_review", maximum=3, days=1)
            review = cognition(s, "api_review", maximum=3, days=1)
            assert review["review"] != old["review"] and review["instruction"] == MEMORY_INSTRUCTION
            try:
                cognition(s, "api_authorize", maximum=3, days=1, review=old["review"])
            except Rejected:
                pass
            else:
                raise AssertionError("legacy grant")
            cognition(s, "api_authorize", maximum=3, days=1, review=review["review"])
            text = "做灯座我偏爱没上漆的榉木。"
            op = await submit(s, text)
            await completed(s, op)
            assert not sent
            pulse()
            c.tick()
            assert c.active
            await asyncio.wait_for(c.task, 4)
            item = cognition(s, "status")["items"][0]
            assert item["candidate_id"] and sent == [text], item
            mem = s.core.store.memory
            char = s.scope.character_id
            candidate = mem.inspect(char, item["candidate_id"])
            assert candidate["proposal"]["quote"] == text
            assert not s.db.execute("SELECT 1 FROM memory_versions").fetchone()
            mid = mem.review(char, candidate["id"], new_id(), dict(action="accept", expected_version=1))["memory_id"]
            other = scopes_card(s.core.store, char)

            async def decide(_, question):
                return intent(question, "none", recall=["榉木"])

            s.core.config.local_intent = decide

            def recall(allow):
                service = s.core.assisted
                fields = dict(other._asdict(), memory_id=mid, memory_version=1)
                plan = service.command(other, "assisted_recall_review", fields, valid_id)
                service.command(other, "assisted_recall_set", dict(**fields, allow=allow, review=plan["review"]), valid_id)

            counts = []

            async def ask(i, expected):
                question = f"那块榉木有什么讲究？{i}"
                op = new_id()
                await s.core.command(dict(method="submit", operation=op, text=question, **other._asdict()))
                await completed(s, op)
                archive = s.endpoint.archives[question]
                manifest = s.core.store.context_for_turn(op)[1]["cognitive_manifest"]
                counts.append(manifest["recall_counts"])
                if i == 2:
                    assert archive["grounding"]["delivery"] == "original"
                if i == 3:
                    assert archive["grounding"]["delivery"] is None
                    assert not any("assistant" == e["role"] for e in archive["turns"][-1]["entries"])
                actual = [r["content"] for r in archive.get("memory", [])]
                assert actual == ([text] if expected else []), (actual, counts)
                assert manifest["memory_versions"] == ([dict(memory_id=mid, version=1)] if expected else [])
                assert counts[-1]["admitted"] == len(actual)

            await ask(1, False)
            recall(True)
            await ask(2, True)
            recall(False)
            await ask(3, False)
            recall(True)
            mem.review(char, mid, new_id(), dict(action="forget", expected_version=1))
            await ask(4, False)
            assert mem.topic_suppressed(s.scope[:2], mem.owner_actor(), "preference.other")
            # A distinct pending job, with an uncooperative transport. Do not release
            # the result until the foreground reply has already been delivered.
            s.core.config.local_intent = None
            op = await submit(s, "我通常选纸面粗一点的本子。")
            await completed(s, op)
            from aetheria_m0.continuous_memory import INTERVAL
            now = c.clock() + INTERVAL + 100
            c.clock = lambda: now
            pulse()
            c.tick()
            try:
                await asyncio.wait_for(entered.wait(), 3)
                op = await submit(s, "窗外下起了雪。")
                await completed(s, op)
                assert not release.is_set()
                assert s.db.execute("SELECT status FROM continuous_attempts ORDER BY rowid DESC LIMIT 1").fetchone()[0] == "chat_priority"
            finally:
                release.set()
                await asyncio.gather(c.task, return_exceptions=True)
            assert s.db.execute("SELECT count(*) FROM continuous_results").fetchone()[0] == 1
            return dict(memory="ok", posts=len(s.endpoint.requests), extraction=len(sent), recall=counts,
                        late_writes=0, foreground_before_release=True)


async def selected(dsh):
    from aetheria_m0.identity import valid_id, Rejected
    from aetheria_m0.live import MEMORY_CATEGORIES
    from m0.tests.test_memory import source
    from m0.tests.test_schema_pipeline import proposal

    async with scenario(dsh, MEMORY_CATEGORIES) as s:
        driver = s.core.assisted

        def assisted(method, **fields):
            return driver.command(s.scope, "assisted_" + method, dict(s.scope._asdict(), **fields), valid_id)

        text = "我偏爱边角留着毛边的纸。"
        sid = source(s.core.store, s.scope, new_id(), text)
        assert s.core.store.memory.extract(s.scope.character_id, sid)["candidate_id"] is None
        selection = dict(source_event_id=sid, start=0, end=len(text), renderer_pid=os.getpid(), request_key=new_id())
        try:
            assisted("preview", **{**selection, "start": 1})
        except Rejected as exc:
            assert str(exc) == "invalid_selection"
        else:
            raise AssertionError("cropped source")
        review = assisted("preview", **selection)
        assert "memory_extraction_v1" in review["instruction"]
        assisted("authorize", review=review["review"], max_calls=3)
        s.endpoint.responder = lambda *_: proposal(text)
        assisted("confirm", **selection, preview=assisted("preview", **selection)["preview"])
        await asyncio.wait_for(driver.task, 5)
        receipt = assisted("receipt", request_key=selection["request_key"])
        assert receipt["status"] == "candidate" and receipt["sent_at"] is not None, receipt
        text = "我下周打算学装订。"
        sid = source(s.core.store, s.scope, new_id(), text)
        selection.update(source_event_id=sid, end=len(text), request_key=new_id())
        s.endpoint.responder = lambda *_: proposal(text, phase="planned", topic="interaction.event")
        assisted("confirm", **selection, preview=assisted("preview", **selection)["preview"])
        await asyncio.wait_for(driver.task, 5)
        receipt = assisted("receipt", request_key=selection["request_key"])
        assert receipt["status"] == "unrepresented" and not receipt["candidate_id"]
        text = "我喜欢那种摸起来有细纹的信封。"
        s.endpoint.responder = lambda *_: proposal(text)
        sid = source(s.core.store, s.scope, new_id(), text)
        selection.update(source_event_id=sid, end=len(text), request_key=new_id())
        hold = s.endpoint.hold(text, before_text=True)
        assisted("confirm", **selection, preview=assisted("preview", **selection)["preview"])
        try:
            await s.wait(lambda: s.endpoint.requested[text], renew=False)
            assisted("disable")
        finally:
            hold.set()
        await asyncio.wait_for(driver.task, 5)
        receipt = assisted("receipt", request_key=selection["request_key"])
        assert receipt["sent_at"] is not None and not receipt["candidate_id"]
        assert receipt["status"] == "authorization_changed", receipt
        assert len(s.endpoint.requests) == 3
        return dict(selected="candidate", crop="invalid_selection", plan="unrepresented",
                    revoked=receipt["status"], posts=3)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(mode=0o700, parents=True)
    with patch.dict(os.environ, AETHERIA_SCHEMA_PIPELINE="1", AETHERIA_UNIFIED_GATEWAY="1"), (
            args.output / "results.jsonl").open("x") as out:
        print(wire(await hot(args.dsh)), file=out, flush=True)
        print(wire(await memory(args.dsh)), file=out, flush=True)
        print(wire(await selected(args.dsh)), file=out, flush=True)
        for mode, expected in [(1, "completed"), (1, "failed"), (1, "unknown"), (0, "completed")]:
            print(wire(await cold(args.dsh, mode, expected)), file=out, flush=True)


if __name__ == "__main__":
    asyncio.run(main())
