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
from aetheria_m0.live import CATEGORIES, read_route
from m0.tests.identity_integration import create, expect_rejected, history, send, seeing_delta, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.provider import provider


def configure(root, endpoint, *, calls=16):
    data = dict(version=1, service="A7 fixture", endpoint=f"http://127.0.0.1:{endpoint.server_port}",
                model="a7-text-fixture", provider="deepseek-official", credential_ref="AETHERIA_TRIAL_KEY",
                data_categories=CATEGORIES, max_calls=calls, max_output_tokens=128, enabled=False, approved_scope="")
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


async def run(root, dsh, endpoint):
    cfg = configure(root, endpoint)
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
        assert set(archive) == {"version", "identity", "turns"}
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
        new = configure(root, replacement, calls=1)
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
    print("PASS: finite local DSH dialogue")
