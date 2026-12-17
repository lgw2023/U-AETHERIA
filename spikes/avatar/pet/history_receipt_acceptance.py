"""Drop real submit responses and cold-open persisted drafts after moving the window."""
import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack, closing
from pathlib import Path
import os
import plistlib
import shutil
import time
from threading import Event
from unittest.mock import patch

import quick_chat
from aetheria_m0.store import Store
from history_window_acceptance import cash, nav, save, scope_fields
from history_window_fixture import record
from quick_chat_acceptance import control, inspect, ipc, open_chat
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art
from m0.tests.integration import ready
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation


def receipt_edges(args, binary, catalog, out, core, scope, operation, endpoint):
    fields = scope_fields(scope)
    journal = out / f"draft-{scope.character_id}.{scope.conversation_id}.plist"
    before = cash(core)
    http = len(endpoint.requests)
    args.character, args.conversation = scope.character_id, scope.conversation_id
    args.bundled = False
    with owned_host(args):
        asyncio.run(ready(core))
        args.bundled = True
        for action in ("not_found", "close"):
            # Recreate a private crash journal using the observed operation and
            # its scope. The missing-operation case deliberately has no Core row.
            pending = "missing-a18" if action == "not_found" else operation
            journal.write_bytes(plistlib.dumps(dict(text="原输入", operation=pending, owner=scope.owner_id,
                                                     submitted_text="原输入", edited_since_send=False)))
            original = quick_chat.QuickChat.call
            entered, release = Event(), Event()
            def delay(bridge, method, body):
                result = original(bridge, method, body)
                if (action == "close" and method == "chat_snapshot" and result.get("receipt")
                        and not entered.is_set()):
                    entered.set()
                    assert release.wait(10)
                return result
            with patch.object(quick_chat.QuickChat, "call", delay), session(args, binary, catalog, out/f"edge-{action}.jsonl") as pet:
                open_chat(pet)
                if action == "not_found":
                    row = inspect(pet, lambda r: "未找到原发送记录" in r["notice"])
                    assert row["scope"] == fields and row["draft"] == "原输入" and row["pages"] == 1
                else:
                    try:
                        assert entered.wait(5)
                        control(pet, "input", text="收到前另写的草稿")
                        control(pet, "close")
                        pet.runtime.actions.append({"chat":"open"})
                    finally:
                        release.set()
                    row = inspect(pet, lambda r: r["visible"] and "原发送已结束" in r["notice"])
                    assert row["draft"] == "收到前另写的草稿" and row["scope"] == fields
                pet.quit()
    assert before == cash(core) and http == len(endpoint.requests)
    return dict(not_found_retained=True, retired_cold_reply=True, submissions=0, admissions=0, http=0)


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out / "core"
    core.mkdir()
    with closing(Store(core / "core.sqlite")) as store:
        cases = [new_conversation(store, f"恢复 {i}")[1] for i in range(3)]
    args = parser().parse_args(["--state", str(out), "--start-host", "dsh", "--core-state", str(core)])
    args.probe, args.dsh, args.node = True, opts.dsh, shutil.which("node")
    original = quick_chat.request
    reads, submits = [], []
    faults = {"drop": True}
    counts = Counter()

    async def deliver(path, method, **fields):
        counts[method] += 1
        if method == "conversation_history_window" and faults.pop("read", False):
            raise OSError("fixture disconnected")
        if method == "get" and fields.get("projection") == "send_receipt":
            reads.append(fields.copy())
            if faults["drop"]:
                raise TimeoutError()
        result = await original(path, method, **fields)
        if method == "get" and fields.get("projection") == "send_receipt":
            assert result.keys() == {"turn_state"}
        if method == "conversation_status" and faults.get("old"):
            result.pop("history_window", None)
        if method == "submit" and faults["drop"]:
            submits.append(fields.copy())
            raise EOFError()
        return result

    with ExitStack() as stack:
        endpoint = stack.enter_context(provider())
        args.provider_port = endpoint.server_port
        synthetic_art(stack)
        stack.enter_context(patch.object(quick_chat, "request", deliver))
        binary = build(args, out / "build")
        catalog = Catalog(out / "assets")
        results = []
        for i, scope in enumerate(cases):
            fields = scope_fields(scope)
            args.character, args.conversation = scope.character_id, scope.conversation_id
            faults["drop"] = True
            args.bundled = False
            with owned_host(args):
                asyncio.run(ready(core))
                args.bundled = True  # Renderer uses the normal per-Core draft journal.
                with session(args, binary, catalog, out / f"send-{i}.jsonl") as pet:
                    open_chat(pet)
                    inspect(pet, lambda r: r["send_enabled"] and r["scope"] == fields)
                    control(pet, "input", text="待核对原文")
                    control(pet, "send")
                    inspect(pet, lambda r: "待核对" in r["notice"] and not r["operation"])
                    if i:
                        control(pet, "input", text="后续编辑")
                    if i == 2:
                        control(pet, "input", text="待核对原文")
                    pet.quit()
                op = submits[-1]["operation"]
                assert ipc(core, "get", operation=op, **fields)["turn_state"] == "completed"
            with closing(Store(core / "core.sqlite")) as store, store.db:
                for j in range(90):
                    record(store, scope, 90, j)
                assert op not in {r["operation"] for r in store.conversations.history_window(scope, None)["items"]}
            before = cash(core)
            http = len(endpoint.requests)
            reads.clear()
            counts.clear()
            faults["drop"] = False
            args.bundled = False
            with owned_host(args):
                asyncio.run(ready(core))
                args.bundled = True
                with session(args, binary, catalog, out / f"reopen-{i}.jsonl") as pet:
                    open_chat(pet)
                    row = inspect(pet, lambda r: "原发送已结束" in r["notice"])
                    assert row["draft"] == ("", "后续编辑", "待核对原文")[i]
                    assert reads == [dict(fields, owner_id=scope.owner_id, operation=op, projection="send_receipt")]
                    assert counts["conversation_history_window"] == 1 and counts["submit"] == 0
                    results.append(dict(scope=fields, operation=op, read=reads[0], draft=row["draft"],
                                        submit_delta=0, http_delta=len(endpoint.requests)-http))
                    control(pet, "input", text="保留这份草稿")
                    faults["read"] = True
                    control(pet, "older")
                    error = inspect(pet, lambda r: "重试" in r["page_status"])
                    assert error["history"] == row["history"] and error["draft"] == "保留这份草稿"
                    recovered = nav(pet, "retryPage")
                    assert recovered["focus"][-1] < row["focus"][0]
                    faults["old"] = True
                    # The injected capability change lives only in the relay fixture.
                    # An explicit page read exercises it without waiting for a Core event.
                    control(pet, "latest")
                    legacy = inspect(pet, lambda r: "升级本机 Core" in r["page_status"])
                    assert legacy["scope"] == fields and legacy["draft"] == "保留这份草稿"
                    # A newer Core may rotate lifecycle while this window is waiting.
                    faults["old"] = False
                    ipc(core, "conversation_archive", **fields)
                    ipc(core, "conversation_resume", **fields)
                    restored = inspect(pet, lambda r: r["focus"] == row["focus"] and r["send_enabled"])
                    assert restored["draft"] == "保留这份草稿"
                    pet.quit()
            assert cash(core) == before and len(endpoint.requests) == http
        edges = receipt_edges(args, binary, catalog, out, core, cases[-1], submits[-1]["operation"], endpoint)
        save(out / "summary.json", dict(provenance(), status="passed", cases=results, edges=edges,
             submissions=len(submits), recovery_submissions=0, recovery_http=0, recovery_admissions=0))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--dsh", type=Path, required=True)
    run(cli.parse_args())
