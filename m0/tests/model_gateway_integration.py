"""Opt-in loopback acceptance, using the installed SDK only for foreground chat."""
import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import patch

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.identity import new_id, Rejected, valid_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.proactive_generation import INSTRUCTION as GREETING
from m0.tests import proactive_generation_races as races
from m0.tests.live_integration import configure
from m0.tests.integration import gone
from m0.tests.test_memory import source


def cognition(s, method, **fields):
    return s.core.continuous.command(s.scope, "cognition_"+method, dict(s.scope._asdict(), **fields), valid_id)


async def submit(s, text):
    op = new_id()
    result = await s.core.command(dict(method="submit", operation=op, text=text, **s.scope._asdict()))
    assert result["turn_state"] == "queued"
    return op


async def completed(s, op):
    def done():
        row = s.core.store.get(op)
        return row["turn_state"] not in ("queued", "running", "dispatching")
    await s.wait(done, 45, renew=False)
    row = s.core.store.get(op)
    assert row["turn_state"] == "completed" and row["response"], (op, row["turn_state"])


async def mixed(dsh, seconds, emit):
    opens, original = [], DSHAdapter.open

    @asynccontextmanager
    async def counted(*args, **kwargs):
        opens.append("chat" if kwargs.get("text_epoch") else "background")
        async with original(*args, **kwargs) as adapter:
            yield adapter

    def route(root, endpoint, **kwargs):
        return configure(root, endpoint, calls=50, categories=MEMORY_CATEGORIES)

    with patch.object(races, "configure", route), patch.object(DSHAdapter, "open", counted):
        async with races.scenario(dsh, MEMORY_CATEGORIES) as s:
            root = s.core.config.state
            gateway = s.core.gateway
            assert gateway
            s.enable()
            cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
            review = cognition(s, "review", maximum=3, days=1)
            cognition(s, "authorize", maximum=3, days=1, review=review["review"])
            s.endpoint.responder = lambda text, archive: (
                "ordinary reply" if archive is not None else
                races.SPEAK if s.endpoint.requests[-1]["system"] == GREETING else '{"kind":"no_candidate"}')
            start = time.monotonic()
            emit(dict(start=time.time(), core_pid=os.getpid(), seconds=seconds))
            pids = set()
            async def idle_until(target):
                while (remaining := target - time.monotonic()) > 0:
                    s.pulse()
                    s.policy.tick()
                    assert s.core.runtime_state == "ready"
                    await asyncio.sleep(min(2, remaining))

            # Only the optional long run spans three 10-minute admission windows.
            expected_continuous = 3 if seconds == 1800 else 1
            for i in range(50):
                await idle_until(start + seconds*i/50)
                text = "我喜欢喝热咖啡。" if i in (0, 18, 36) else f"sample-{i}"
                op = await submit(s, text)
                await completed(s, op)
                pid = s.core.text_worker.pid
                assert pid and s.core.gateway is gateway
                pids.add(pid)
                if i in (0, 18, 36):
                    s.pulse()
                    s.core.continuous.tick()
                    if i == 0 or expected_continuous > 1:
                        assert s.core.continuous.active
                        await s.wait(s.core.continuous.task.done)
                        await s.core.continuous.task
                        assert s.db.execute("SELECT status FROM continuous_attempts ORDER BY rowid DESC LIMIT 1").fetchone()[0] == "no_candidate"
                if i in (4, 16, 28, 40, 49):
                    event = s.due()
                    s.driver.launch()
                    await s.join()
                    assert s.event(event)["message"] == "你好呀。", s.event(event)
                    with s.db:
                        s.policy.end(s.event(event), s.policy.clock(), "closed", "user")
                assert not gateway.pending and not gateway.cancellations
                stats = subprocess.check_output(["ps", "-p", f"{os.getpid()},{pid}", "-o", "pid=,rss=,%cpu="], text=True)
                emit(dict(turn=i+1, elapsed=time.monotonic()-start, pid_rss_kib_cpu=stats.splitlines()))
            await idle_until(start + seconds)
            elapsed = time.monotonic()-start
            assert elapsed >= seconds and s.core.text_worker.pid == pid and s.core.runtime_state == "ready"
            assert len(pids) == 1 and opens == ["chat"], opens
            assert not s.endpoint.discovery_requests and not s.core.text_database_drift
            assert s.db.execute("SELECT count(*) FROM live_admissions").fetchone()[0] == 50
            for table, instruction, expected in (("continuous_attempts", INSTRUCTION, expected_continuous),
                                                 ("proactive_attempts", GREETING, 5)):
                counts = s.db.execute(f"SELECT count(*),count(sent_at),count(distinct attempt_id) FROM {table}").fetchone()
                assert tuple(counts) == (expected,)*3
                assert sum(r["system"] == instruction for r in s.endpoint.requests) == expected
            assert len(s.endpoint.requests) == 55 + expected_continuous
            await gateway.close()
            assert not gateway.transport.idle
        await gone(pid)
        assert not root.exists()
        emit(dict(end=time.time(), elapsed=elapsed, chat=50, posts=len(s.endpoint.requests),
                  chat_opens=opens.count("chat"), background_opens=opens.count("background"),
                  worker_gone=True, root_removed=True))


async def cancel_during_chat(dsh, emit):
    # Admission normally preempts background work. Exercise the two sockets
    # independently here without manufacturing a second production permission.
    async with races.scenario(dsh) as s:
        gateway = s.core.gateway
        gate = s.endpoint.hold("held-chat", before_text=True)
        op = await submit(s, "held-chat")
        try:
            await s.wait(lambda: s.endpoint.requested["held-chat"] == 1)
            chat_id = s.core.store.get(op)["attempt"]
            assert chat_id in gateway.cancellations
            for name in ("memory_extract", "proactive"):
                release = s.endpoint.hold(name, before_text=True)
                try:
                    body = json.dumps(dict(model="deepseek-flash", messages=[dict(role="user", content=name)])).encode()
                    task = asyncio.create_task(gateway.run(name, lambda: gateway.transport.post(
                        f"http://127.0.0.1:{s.endpoint.server_port}/v1/messages", name,
                        {"x-api-key":s.endpoint.key}, body, lambda: None, 65536)))
                    await s.wait(lambda: s.endpoint.requested[name] == 1)
                    assert gateway.cancel(name)
                    try:
                        await task
                    except Rejected as exc:
                        assert str(exc) == "cancelled"
                    else:
                        raise AssertionError("missing cancellation")
                    assert not gateway.cancel(name)
                    assert s.core.store.get(op)["turn_state"] == "running"
                finally:
                    release.set()
        finally:
            gate.set()
        await completed(s, op)
        assert not gateway.cancel(chat_id)
        gate = s.endpoint.hold("cancel-chat", before_text=True)
        try:
            op = await submit(s, "cancel-chat")
            await s.wait(lambda: s.endpoint.requested["cancel-chat"] == 1)
            assert not gateway.cancel(chat_id)
            result = await s.core.command(dict(method="cancel", operation=op, **s.scope._asdict()))
            assert result["accepted"] and s.core.store.get(op)["turn_state"] == "cancelled"
        finally:
            gate.set()
        await completed(s, await submit(s, "next-chat"))
        assert not gateway.cancellations
        emit(dict(cancelled_background=2, parallel_chat="completed", cancelled_chat=1, next_chat="completed"))


async def memory_boundary(dsh, emit, continuous, action):
    async with races.scenario(dsh, MEMORY_CATEGORIES) as s:
        driver = s.core.continuous if continuous else s.core.assisted
        def assisted(method, **fields):
            return driver.command(s.scope, "assisted_"+method, dict(s.scope._asdict(), **fields), valid_id)
        if continuous:
            cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
            review = cognition(s, "review", maximum=1, days=1)
            cognition(s, "authorize", maximum=1, days=1, review=review["review"])
            s.pulse()
        text = "我喜欢喝热咖啡。" if continuous else "我现在常喝冷萃绿茶。"
        sid = source(s.core.store, s.scope, new_id(), text)
        s.endpoint.responder = lambda *_: '{"kind":"no_candidate"}'
        transport = s.core.gateway.transport
        original = transport.post
        reached = []
        async def intercept(address, tag, headers, body, guard, limit):
            reached.append(True)
            if action == "before":
                if continuous:
                    cognition(s, "ignore", source_event_id=sid)
                else:
                    assisted("disable")
            if action == "expired":
                await asyncio.sleep(2.1)
            if action == "drift":
                import sqlite3
                from contextlib import closing
                with closing(sqlite3.connect(s.core.config.state/"core.sqlite")) as db, db:
                    db.execute("UPDATE characters SET permission_version=permission_version+1")
            raw = await original(address, tag, headers, body, guard, limit)
            if action == "commit":
                with s.db:
                    s.db.execute("UPDATE characters SET permission_version=permission_version+1")
            if action == "duplicate":
                try:
                    guard()
                except Rejected:
                    reached.append(True)
                else:
                    raise AssertionError("reused send permission")
            return raw
        gate = s.endpoint.hold(text, before_text=True) if action == "cancel" else None
        with patch.object(transport, "post", intercept):
            if continuous:
                driver.tick()
            else:
                selection = dict(source_event_id=sid, start=0, end=len(text), renderer_pid=os.getpid(),
                                 request_key=new_id())
                assisted("authorize", review=assisted("preview", **selection)["review"], max_calls=1)
                assisted("confirm", **selection, preview=assisted("preview", **selection)["preview"])
            try:
                if gate:
                    await s.wait(lambda: len(s.endpoint.requests) == 1)
                    if continuous:
                        cognition(s, "ignore", source_event_id=sid)
                    else:
                        assisted("cancel", request_key=selection["request_key"])
                await asyncio.wait_for(driver.task, 5)
            finally:
                if gate:
                    gate.set()
        assert len(reached) == 1 + int(action == "duplicate")
        status, sent = s.db.execute(f"SELECT status, sent_at IS NOT NULL FROM {driver.attempt_table}").fetchone()
        assert sent == len(s.endpoint.requests) == int(action in ("commit","duplicate","cancel")), (action,status)
        assert (status == "no_candidate") == (action == "duplicate") and status not in ("admitted","candidate")
        assert s.core.text_database_drift == (action == "drift")
        assert not s.core.gateway.cancellations and not s.db.in_transaction
        emit(dict(driver=driver.transport, action=action, sent=sent, status=status))


async def interleavings(dsh, emit):
    await cancel_during_chat(dsh, emit)
    for continuous in (False, True):
        for action in ("before", "cancel", "commit", "duplicate", "expired", "drift"):
            await memory_boundary(dsh, emit, continuous, action)
    for action in ("pause", "user", "reset", "credential", "route", "service_disable"):
        async with races.scenario(dsh) as s:
            s.enable()
            eid = s.due()
            transport = s.core.gateway.transport
            original = transport.post
            async def revoke(*args):
                await s.revoke(action)
                return await original(*args)
            with patch.object(transport, "post", revoke):
                s.driver.launch()
                await s.join()
            if action == "user":
                await completed(s, s.user_op)
            assert not s.db.execute("SELECT 1 FROM proactive_attempts WHERE sent_at IS NOT NULL").fetchone()
            assert s.event(eid)["message"] is None and len(s.endpoint.requests) == int(action == "user")
            emit(dict(point="before_fetch", action=action, proactive_http=0))
    for point, actions in (
            ("before_text", ("disable","archive","role_archive","permission","user","lease")),
            ("half_stream", ("interaction","dnd","scope","reset","ttl","user","source_forget","service_disable")),
            ("terminal", ("local",)), ("before_draw", ("pause",)), ("displayed", ("user",))):
        for action in actions:
            emit(await races.race(dsh, point, action))
    for reason in ("service", "authentication", "timeout"):
        emit(await races.failure(dsh, reason))
    for categories in (races.BASE_CATEGORIES, MEMORY_CATEGORIES, races.PERSONA_CATEGORIES, races.COMBINED_CATEGORIES):
        for optional in (False, True):
            emit(await races.persona(dsh, categories, optional,
                                     "forget" if categories == races.PERSONA_CATEGORIES else "correct"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seconds", type=int, choices=(0, 180, 1800), default=0)
    parser.add_argument("--races", action="store_true")
    args = parser.parse_args()
    with args.output.open("x", buffering=1) as output, patch.dict(os.environ, AETHERIA_UNIFIED_GATEWAY="1"):
        def emit(row):
            print(json.dumps(row, ensure_ascii=False), file=output)
        asyncio.run(interleavings(args.dsh, emit) if args.races else mixed(args.dsh, args.seconds, emit))
