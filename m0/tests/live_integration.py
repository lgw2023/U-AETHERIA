"""Exercise recipient-bound finite DSH trials with a private, controllable IPv4 receiver."""
import argparse
import asyncio
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import uuid

from aetheria_m0.__main__ import request
from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.live import CATEGORIES, MEMORY_CATEGORIES, read_route, route_persona_enabled
from m0.tests.cognitive_integration import discarded
from m0.tests.identity_integration import create, expect_rejected, history, send, seeing_delta, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory, review_fault_environment


def configure(root, endpoint, *, calls=16, categories=CATEGORIES, model="a7-text-fixture", tokens=128):
    data = dict(version=1, service="A7 fixture", endpoint=f"http://127.0.0.1:{endpoint.server_port}",
                model=model, provider="deepseek-official", credential_ref="AETHERIA_TRIAL_KEY",
                data_categories=categories, max_calls=calls, max_output_tokens=tokens, enabled=False, approved_scope="")
    path = root / "live-route.json"
    path.write_text(json.dumps(data))
    data.update(enabled=True, approved_scope=read_route(root).grant)
    path.write_text(json.dumps(data))
    return data


@contextmanager
def host(root, dsh, env):
    with subprocess.Popen([sys.executable, "-Bm", "aetheria_m0", "--state", str(root), "start", "--adapter", "live",
                           "--dsh", str(dsh), "--node", shutil.which("node")], env=env) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            proc.wait(timeout=15)


async def run(root, dsh, endpoint, categories=CATEGORIES):
    cfg = configure(root, endpoint, categories=categories)
    endpoint.key = uuid.uuid4().hex
    env = {**os.environ, cfg["credential_ref"]: endpoint.key}
    stored = root / "live-runtime" / cfg["approved_scope"] / "dsh" / ".credentials.yaml"
    stored.parent.mkdir(mode=0o700, parents=True)
    stored.write_text("version: 1\nrefs:\n  AETHERIA_TRIAL_KEY: shadow-fixture\n")
    stored.chmod(0o600)
    with host(root, dsh, env):
        await eventually(lambda: request(root, "status"), lambda r: r["runtime"] == "credential_source_mismatch",
                         "managed store shadow was not refused")
        assert not endpoint.requests
    stored.unlink()
    with host(root, dsh, env):
        await ready(root)
        _, scope = await create(root, "A7 synthetic identity")
        persona = {"field": "habit", "value": "写日期", "scene": "写记录时"}
        if route_persona_enabled(cfg):
            await request(root, "persona_control", character_id=scope["character_id"], request_key="route-recovery",
                          change=dict(action="edit", field_id="habit", expected_persona_version=1,
                                      value={"value": persona["value"], "scene": persona["scene"]}))
        await send(root, scope, "first", "remember:violet")
        one = await state(root, scope, "first", "completed")
        assert one["route"]["model"] == cfg["model"]
        await send(root, scope, "first", "remember:violet")
        await send(root, scope, "second", "recall:color")
        two = await state(root, scope, "second", "completed")
        assert two["response"] == "recall: violet"
        assert len(endpoint.requests) == 2
        payload = endpoint.requests[-1]
        assert payload["max_tokens"] == cfg["max_output_tokens"] and payload["model"] == cfg["model"]
        assert not payload.get("tools") and not endpoint.rosters["recall:color"]
        archive = endpoint.archives["recall:color"]
        keys = {"version", "identity", "turns"}
        if route_persona_enabled(cfg):
            keys.add("persona")
            assert archive["persona"] == [persona]
        assert set(archive) == keys
        assert set(archive["identity"]) == {"display_name", "description", "language"}
        assert set(archive["turns"][0]) == {"entries"}
        witness = root / "live-runtime" / cfg["approved_scope"] / "witness" / two["session"]
        assert json.loads(witness.with_suffix(".request.json").read_text()) == payload
        assert json.loads(witness.with_suffix(".response.json").read_text())["request_id"]
        assert endpoint.key not in str(await request(root, "status"))
        gate = endpoint.hold("cancel-me")
        await send(root, scope, "cancel", "cancel-me")
        await seeing_delta(root, scope, "cancel")
        assert (await request(root, "cancel", operation="cancel", **scope))["accepted"]
        gate.set()
        await state(root, scope, "cancel", "cancelled")

        await ready(root)
        await cold_recovery(root, scope, endpoint, dsh, cfg, env)
        await send(root, scope, "lost", "a7-fixture-disconnect")
        await failure(root, scope, "lost", "disconnected")
        endpoint.failures.update(limited=(429, "rate_limit_error"), unknown=(418, "unmapped"),
                                 missing=(404, "model_not_found"), auth=(401, "authentication_error"))
        for op, reason in (("limited", "rate_limit"), ("unknown", "unknown_service_error"),
                           ("missing", "model_unavailable")):
            await send(root, scope, op, op)
            await failure(root, scope, op, reason)
        await expect_rejected(root, "live_unavailable", "submit", **scope, operation="blocked", text="no")
    with host(root, dsh, env):
        await ready(root)
        await send(root, scope, "auth", "auth")
        await failure(root, scope, "auth", "authentication")
    with host(root, dsh, env):
        await ready(root)
        gate = endpoint.hold("deadline")
        try:
            await send(root, scope, "deadline", "deadline")
            await failure(root, scope, "deadline", "timeout", timeout=40)
        finally:
            gate.set()
        gate = endpoint.hold("cut-dsh")
        await send(root, scope, "cut", "cut-dsh")
        await seeing_delta(root, scope, "cut")
        pid = (await request(root, "status"))["dsh_pid"]
        os.kill(pid, signal.SIGKILL)
        cut = await state(root, scope, "cut", "unknown")
        assert (await request(root, "stream_prefix", **scope, operation="cut", turn_id=cut["turn_id"]))["prefix"] is None
        await gone(pid)
        gate.set()
    with host(root, dsh, env):
        await ready(root)
        assert (await send(root, scope, "cut", "cut-dsh"))["turn_state"] == "unknown"
        gate = endpoint.hold("route-change")
        await send(root, scope, "inflight", "route-change")
        await seeing_delta(root, scope, "inflight")
        await send(root, scope, "queued", "must-never-arrive")
        pid = (await request(root, "status"))["dsh_pid"]
        row = await request(root, "get", operation="inflight", **scope)
        target = dict(operation="inflight", turn_id=row["turn_id"], **scope)
        assert (await request(root, "stream_prefix", **target))["prefix"]["text"] == "synthetic"
        (root / "live-route.json").write_text(json.dumps({**cfg, "enabled": False}))
        assert (await request(root, "stream_prefix", **target))["prefix"] is None
        await gone(pid)
        gate.set()
        await state(root, scope, "inflight", "cancelled")
        await state(root, scope, "queued", "cancelled")
    with provider() as replacement:
        new = configure(root, replacement, calls=1, categories=categories)
        replacement.key = endpoint.key
        with host(root, dsh, env):
            await ready(root)
            assert not replacement.requests
            old = await send(root, scope, "queued", "must-never-arrive")
            assert old["turn_state"] == "cancelled" and old["route"]["grant"] == cfg["approved_scope"]
            await send(root, scope, "new", "recall:new")
            assert (await state(root, scope, "new", "completed"))["route"]["grant"] == new["approved_scope"]
            assert replacement.archives["recall:new"]["turns"] == []
            await expect_rejected(root, "live_budget_exhausted", "submit", operation="overflow", text="no", **scope)
        with host(root, dsh, env):
            await ready(root)
            await expect_rejected(root, "live_budget_exhausted", "submit", operation="again", text="no", **scope)
        assert len(replacement.requests) == 1
    assert endpoint.requested["cut-dsh"] == 1 and not endpoint.requested["must-never-arrive"]


async def exercise_live_memory(root, dsh):
    root.mkdir(mode=0o700)
    with provider() as endpoint:
        endpoint.key = uuid.uuid4().hex
        base_cfg = configure(root, endpoint, calls=8, categories=CATEGORIES)
        env = {**os.environ, base_cfg["credential_ref"]: endpoint.key}
        with host(root, dsh, env):
            await ready(root)
            card, first = await create(root, "A9 记忆角色")
            mem = await approved_memory(root, first, "seed-workday", "我的工作日是周一")
            second = {"character_id": card["character_id"],
                      "conversation_id": (await request(root, "conversation_create", character_id=card["character_id"]))["conversation_id"]}
            # Original A7 v1 config must not send approved memory even when one exists in SQLite.
            await send(root, second, "a7-only", "cognitive:a7-only 我的工作日是哪天？")
            res = await state(root, second, "a7-only", "completed")
            assert res["response"] == "preview none"
            assert "memory" not in endpoint.archives["cognitive:a7-only 我的工作日是哪天？"]
            basis_a7 = await request(root, "turn_memory_context", **second, operation="a7-only", turn_id=res["turn_id"])
            assert basis_a7["memory_enabled"] is False and basis_a7["items"] == []

        # Adding approved_character_memory without updating approved_scope blocks spawn.
        unapproved = {**base_cfg, "data_categories": MEMORY_CATEGORIES}
        (root / "live-route.json").write_text(json.dumps(unapproved))
        with host(root, dsh, env):
            await eventually(lambda: request(root, "status"), lambda r: r["runtime"] == "approval_required",
                             "memory category expansion did not require approval")

        mem_cfg = configure(root, endpoint, calls=12, categories=MEMORY_CATEGORIES, model="a9-memory-fixture")
        fault_env = {**env, **review_fault_environment(root / "a9-fault", "memory_review", "cold-forget-live")}
        with host(root, dsh, fault_env):
            await ready(root)
            # Old A7 turn preserves its non-memory historical fact even after Memory route is enabled.
            old_basis = await request(root, "turn_memory_context", **second, operation="a7-only", turn_id=res["turn_id"])
            assert old_basis["memory_enabled"] is False and old_basis["route"]["grant"] == base_cfg["approved_scope"]

            # Round 1: adopts v1 with minimal outbound memory structure.
            q1 = "cognitive:a9-v1 我的工作日是哪天？"
            await send(root, second, "a9-v1", q1)
            one = await state(root, second, "a9-v1", "completed")
            assert one["response"] == "preview 工作日：周一"
            arch1 = endpoint.archives[q1]
            assert set(arch1) == {"version", "identity", "memory", "turns"}
            assert arch1["memory"] == [{"type": "fact", "content": "工作日：周一"}]
            assert arch1["turns"] == []
            b1 = await request(root, "turn_memory_context", **second, operation="a9-v1", turn_id=one["turn_id"])
            assert b1["turn_mode"] == "live_memory" and b1["memory_enabled"] is True
            assert b1["items"][0]["status"] == "current" and b1["items"][0]["version"] == 1

            # In-flight correction withdraws stream_prefix and settles failed without storing stale reply.
            q_hold = "cognitive:a9-inflight 我的工作日是哪天？"
            gate = endpoint.hold(q_hold)
            try:
                await send(root, second, "a9-inflight", q_hold)
                await seeing_delta(root, second, "a9-inflight")
                running = await request(root, "get", **second, operation="a9-inflight")
                pref = await request(root, "stream_prefix", **second, operation="a9-inflight", turn_id=running["turn_id"])
                assert pref["prefix"]["text"] == "preview"
                await request(root, "memory_review", character_id=card["character_id"], target_id=mem,
                              request_key="correct-v2", change={"action": "correct", "expected_version": 1, "content": "工作日：周二"})
            finally:
                gate.set()
            await discarded(root, second, "a9-inflight", "memory_corrected")
            await ready(root)
            assert (await request(root, "turn_memory_context", **second, operation="a9-v1", turn_id=one["turn_id"]))["items"][0]["status"] == "updated"

            # Next turn in SAME conversation adopts v2 and strips v1's invalidated assistant reply from turns.
            q2 = "cognitive:a9-v2 现在我的工作日是哪天？"
            await send(root, second, "a9-v2", q2)
            two = await state(root, second, "a9-v2", "completed")
            assert two["response"] == "preview 工作日：周二"
            arch2 = endpoint.archives[q2]
            assert arch2["memory"] == [{"type": "fact", "content": "工作日：周二"}]
            assert "周一" not in json.dumps(arch2, ensure_ascii=False)

            # Cold reconciliation after Core stop + forget + SIGKILL: re-checks bound Manifest without re-sending prompt!
            q_cold = "cognitive:a9-cold 我的工作日是哪天？"
            cold_gate = endpoint.hold(q_cold)
            await send(root, second, "a9-cold", q_cold)
            await seeing_delta(root, second, "a9-cold")
            old_turn = await request(root, "get", **second, operation="a9-cold")
            core_pid = (await request(root, "status"))["core_pid"]
            forget_task = asyncio.create_task(request(
                root, "memory_review", character_id=card["character_id"], target_id=mem,
                request_key="cold-forget-live", change={"action": "forget", "expected_version": 2},
            ))
            killed = False
            try:
                async def core_stopped():
                    return subprocess.check_output(["/bin/ps", "-o", "state=", "-p", str(core_pid)]).strip()

                await eventually(core_stopped, lambda s: s.startswith(b"T"), "Core did not pause after forget")
                cold_gate.set()
                with patch.dict(os.environ, {mem_cfg["credential_ref"]: endpoint.key}):
                    runtime = SimpleNamespace(live=read_route(root), state=root, dsh=dsh, node=shutil.which("node"),
                                              provider_port=None, fixture_faults=False)
                    target = [{"messageId": old_turn["message"], "turn": old_turn["turn"], "terminal": True}]
                    async with DSHAdapter.open(runtime, "m0-" + uuid.uuid4().hex) as witness:
                        async def persisted():
                            rows = [r async for r in witness.reconcile_session(old_turn["session"], target)]
                            return rows[0] if rows else {}

                        saved = await eventually(persisted, lambda r: r.get("state") == "known",
                                                 "DSH did not persist stale live terminal")
                assert saved["kind"] == "completed" and [m["text"] for m in saved["messages"]] == ["preview 工作日：周二"]
                os.kill(core_pid, signal.SIGKILL)
                killed = True
                await ready(root, lambda r: r["core_pid"] != core_pid)
                terminals = await discarded(root, second, "a9-cold", "memory_forgotten")
                assert terminals == ["unknown", "failed"] and endpoint.requested[q_cold] == 1
            finally:
                cold_gate.set()
                if not killed:
                    with suppress(ProcessLookupError):
                        os.kill(core_pid, signal.SIGCONT)
                with suppress(Exception):
                    await forget_task

            # Post-forget & post-recovery turn excludes forgotten memory; original source message remains queryable.
            q3 = "cognitive:a9-after 我的工作日是哪天？"
            await send(root, second, "a9-after", q3)
            three = await state(root, second, "a9-after", "completed")
            assert three["response"] == "preview none" and "memory" not in endpoint.archives[q3]
            assert any(r["content"] == "我的工作日是周一" for r in await history(root, first))


async def failure(root, scope, op, reason, *, timeout=22):
    await eventually(lambda: request(root, "get", **scope, operation=op),
                     lambda row: row["turn_state"] == "failed" and row["response"] is None,
                     f"{op} did not fail", timeout)
    rows = await history(root, scope)
    causes = [r["content"] for r in rows if r["kind"] == "terminal" and r["operation"] == op]
    assert causes == [reason], (op, causes)


async def cold_recovery(root, scope, endpoint, dsh, cfg, env):
    gate = endpoint.hold("cold")
    await send(root, scope, "cold", "cold")
    await seeing_delta(root, scope, "cold")
    initial = await request(root, "status")
    pid = initial["core_pid"]
    old = await request(root, "get", **scope, operation="cold")
    target = [{"messageId": old["message"], "turn": old["turn"], "terminal": True}]
    os.kill(pid, signal.SIGSTOP)
    try:
        gate.set()
        with patch.dict(os.environ, {cfg["credential_ref"]: env[cfg["credential_ref"]]}):
            runtime = SimpleNamespace(live=read_route(root), state=root, dsh=dsh, node=shutil.which("node"),
                                      provider_port=None, fixture_faults=False)
            async with DSHAdapter.open(runtime, "m0-" + uuid.uuid4().hex) as witness:
                async def saved():
                    return [r async for r in witness.reconcile_session(old["session"], target)]
                await eventually(saved, lambda rows: rows and rows[0].get("kind") == "completed", "missing cold proof")
        os.kill(pid, signal.SIGKILL)
        await ready(root, lambda r: r["core_pid"] != pid)
    finally:
        with suppress(ProcessLookupError):
            os.kill(pid, signal.SIGCONT)
    await state(root, scope, "cold", "completed")
    assert endpoint.requested["cold"] == 1
    await gone(initial["dsh_pid"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsh", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="a7-", dir="/tmp") as temp, provider() as endpoint:
        asyncio.run(run(Path(temp), args.dsh.resolve(), endpoint))
        asyncio.run(exercise_live_memory(Path(temp) / "a9-live-memory", args.dsh.resolve()))
    print("PASS: finite local DSH dialogue")
