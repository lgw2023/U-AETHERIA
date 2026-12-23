"""AVA-A10. Drive the AppKit editor with an isolated Host and loopback receiver."""
import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import sqlite3
import tempfile
import threading
import time
from unittest.mock import patch
from uuid import uuid4

from evidence import FULL_RESIDENCY_SECONDS
from context_preview_acceptance import save
from context_preview_residency import audit, visible
from memory_acceptance import review
from quick_chat_acceptance import control, inspect, ipc, open_chat, send_from_field
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import Recording
from aetheria_m0.__main__ import request
from aetheria_m0.host import SOCKET
from aetheria_m0.live import CATEGORIES, MEMORY_CATEGORIES
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from quick_chat import QuickChat


INITIAL = dict(display_name="同行", description="合成伙伴", language="zh")
UPDATED = dict(display_name="同行新版", description="第一行\n第二行", language="en")


def profile(pet, action="inspect", **fields):
    return control(pet, "profile", profile=action, **fields)["profile"]


def settled(pet):
    for _ in range(20):
        row = profile(pet)
        if not row["busy"]:
            return row
    raise AssertionError(row)


def selected(pet, char):
    return inspect(pet, lambda r: not r["busy"] and r["character_id"] == char)


def all_cards(core):
    return ipc(core, "character_list")["items"]


def save_fields(pet, fields):
    profile(pet, "fill", fields=fields)
    profile(pet, "double")
    return settled(pet)


def archive(endpoint, index):
    block = endpoint.requests[index]["messages"][0]["content"][0]["text"]
    return json.loads(block.split("AETHERIA_HISTORY_V1 ", 1)[1])


def bound_contexts(core, scope):
    with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
        rows = db.execute("""
            SELECT b.metadata FROM conversation_turns t JOIN context_builds b ON b.session=t.context_session
            WHERE t.character_id=? AND t.conversation_id=? ORDER BY t.rowid
        """, (scope["character_id"], scope["conversation_id"]))
        return [json.loads(row[0]) for row in rows]


def chat_turn(pet, endpoint, scope, text, out=None):
    count = len(endpoint.requests)
    before = pet.window() if out else None
    gate = endpoint.hold(text)
    try:
        send_from_field(pet, text)
        row = inspect(pet, lambda r: r["cancel_enabled"] and "回复　" in r["history"])
        if out:
            v, ack = visual(pet, row["operation"], "speaking")
            window = pet.window()
            assert visible(window) and window["image_digest"] == v["digest"] != before["image_digest"]
            assert ack["conversation_id"] == scope["conversation_id"] and ack["command_id"] == v["command_id"]
            save(out / "preflight.json", dict(before=before, window=window, visual=v, ack=ack, poll=pet.trace()["poll"]))
    finally:
        gate.set()
    inspect(pet, lambda r: not r["operation"] and text in r["history"] and r["status"] == "已连接")
    assert len(endpoint.requests) == count + 1
    return archive(endpoint, count)


def measure(opts, out, pet, core, calls):
    window = pet.window("restore", "restored")
    editor = settled(pet)
    assert visible(window) and editor["visible"] and editor["version"] > 0
    baseline = calls.copy()
    rows = []
    with (out / "resources.jsonl").open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = time.monotonic()
        rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"],
                editor_window=editor["window"])
        while True:
            rec.sample(pet, core)
            w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
            assert visible(w) and w["window_number"] == window["window_number"]
            current = profile(pet)
            assert current == editor and calls == baseline
            assert control(pet, "inspect")["timer"]
            rows.append(dict(window_seq=w["seq"], editor_window=current["window"], renderer_pid=pet.process.pid,
                             profile_requests=dict(calls)))
            remaining = rec.started + FULL_RESIDENCY_SECONDS - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(30, remaining))
        rec.log("measurement_end", elapsed_s=time.monotonic()-rec.started, profile_request_delta=0)
    save(out / "editor-samples.json", rows)


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial", mode=opts.mode)
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a10-", dir="/tmp") as tmp, ExitStack() as stack:
        root = Path(tmp)
        core = root / "core"
        core.mkdir(mode=0o700)
        endpoint = stack.enter_context(provider())
        endpoint.key = uuid4().hex
        categories = CATEGORIES if opts.mode == "a7" else MEMORY_CATEGORIES
        cfg = configure(core, endpoint, calls=10, categories=categories)
        args = parser().parse_args(["--state", tmp, "--start-host", "live", "--core-state", str(core)])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width":186, "x":.04, "y":.02}}))
        synthetic_art(stack)
        binary = build(args, out / "build")
        catalog = Catalog(root / "assets")
        calls = Counter()
        dropped = set()
        hold, release = threading.Event(), threading.Event()
        async def counted_request(state, method, **fields):
            if method in {"character_get", "character_create_receipted", "character_edit_active_receipted", "character_list"}:
                calls[method] += 1
            return await request(state, method, **fields)
        stack.enter_context(patch("quick_chat.request", counted_request))
        original = QuickChat.handle

        async def bridge(chat, key, item):
            result = await original(chat, key, item)
            if key.startswith("profile_"):
                calls[key] += 1
                if key in dropped and "receipt" in result:
                    dropped.remove(key)
                    return {"error": "unavailable"}
                if hold.is_set() and key == "profile_edit" and "receipt" in result:
                    assert release.wait(12)
            return result

        stack.enter_context(patch.object(QuickChat, "handle", bridge))
        with ExitStack() as host:
            with patch.dict(os.environ, {cfg["credential_ref"]:endpoint.key}):
                host.enter_context(owned_host(args))
            status = asyncio.run(ready(core))
            assert not all_cards(core)
            with session(args, binary, catalog, out / "first.jsonl") as pet:
                assert not open_chat(pet)["scope"]
                opened = profile(pet, "new")
                assert opened["visible"] and profile(pet, "new")["window"] == opened["window"]
                assert profile(pet, "compose")["fields"]["description"] == "你\n"
                assert not all_cards(core)
                for invalid in ({**INITIAL, "display_name":" "}, {**INITIAL, "display_name":"界"*14}):
                    row = save_fields(pet, invalid)
                    assert "JSON" in row["notice"] and row["fields"] == invalid and not row["pending"]
                dropped.add("profile_create")
                row = save_fields(pet, INITIAL)
                assert row["pending"] and row["visible"] and not row["busy"]
                card, = all_cards(core)
                char = card["character_id"]
                assert not endpoint.requests
                pet.quit()
            retired = status
            os.kill(retired["core_pid"], signal.SIGKILL)
            status = asyncio.run(ready(core, lambda r: r["core_pid"] != retired["core_pid"]))
            for key in ("core_pid", "dsh_pid"):
                asyncio.run(gone(retired[key]))
            with session(args, binary, catalog, out / "native.jsonl") as pet:
                open_chat(pet)
                profile(pet, "new")
                assert not settled(pet)["visible"]
                selected(pet, char)
                assert all_cards(core) == [card] and not endpoint.requests
                profile(pet, "edit")
                assert settled(pet)["version"] == 1 and not control(pet, "inspect")["scope"]
                profile(pet, "close")
                control(pet, "create")
                scope = inspect(pet, lambda r: r["send_enabled"])["scope"]
                assert scope["character_id"] == char
                before = pet.window("restore", "restored")
                assert visible(before)
                first = chat_turn(pet, endpoint, scope, "我的工作日是周一", out)
                assert first["identity"] == INITIAL
                old_context, = bound_contexts(core, scope)
                assert old_context["scope"]["profile_version"] == 1
                if opts.mode != "a7":
                    source = next(r["source_event_id"] for r in ipc(core, "conversation_history", **scope)["items"]
                                  if r["kind"] == "user")
                    cid = ipc(core, "memory_extract", character_id=char, source_event_id=source, allow=True)["candidate_id"]
                    review(core, char, cid, "accept")
                profile(pet, "edit")
                assert settled(pet)["version"] == 1
                dropped.add("profile_edit")
                assert save_fields(pet, UPDATED)["pending"]
                assert ipc(core, "character_get", character_id=char)["version"] == 2
                profile(pet, "save")
                assert not settled(pet)["visible"]
                binding = inspect(pet, lambda r: r["heading"].startswith(UPDATED["display_name"]) and not r["busy"])
                assert binding["scope"] == scope and len(endpoint.requests) == 1
                second = chat_turn(pet, endpoint, scope, "我的工作日是哪天？")
                old, latest = bound_contexts(core, scope)
                assert old == old_context and latest["scope"]["profile_version"] == 2
                assert second["identity"] == UPDATED and archive(endpoint, 0) == first
                if opts.mode != "a7":
                    assert any("周一" in item["content"] for item in second["memory"])
                assert ipc(core, "character_get", character_id=char)["version"] == 2
                save(out / "received.json", [first, second])
                if opts.mode == "resident":
                    profile(pet, "edit")
                    measure(opts, out, pet, core, calls)
                else:
                    isolation(pet, core, char, scope, hold, release)
                assert len(endpoint.requests) == 2
                pet.quit()
            # Keep the private database for per-role inspection after shutdown.
        shutil.copy2(core / "core.sqlite", out / "core.sqlite")
        for key in ("host_pid", "core_pid", "dsh_pid"):
            asyncio.run(gone(status[key]))
    for log in ("first.jsonl", "native.jsonl"):
        records = [json.loads(line) for line in (out / log).read_text().splitlines()]
        assert records[-1]["kind"] == "process_ended" and records[-1]["returncode"] == 0
        shutdown, = [r for r in records if r["kind"] == "workshop_shutdown"]
        assert not shutdown["timer_count"] and not shutdown["snapshot"]["active_timers"]
        pids = {records[-1]["pid"]}
        for r in records:
            if r["kind"] == "webkit_processes":
                pids.update(r["services"].values())
        for pid in pids:
            asyncio.run(gone(pid))
    if opts.mode == "resident":
        meta.update(audit(out))
        samples = [json.loads(l) for l in (out/"resources.jsonl").read_text().splitlines()][1:-1]
        cache = {(r["cached_images"], r["expression_images"]) for r in samples}
        assert len(cache) == 1
        meta.update(cache=cache.pop(), profile_request_delta=0)
    meta.update(status="passed", profile_requests=dict(calls), receiver_requests=len(endpoint.requests))
    save(out/"summary.json", meta)


def isolation(pet, core, char, scope, hold, release):
    profile(pet, "new")
    assert not save_fields(pet, UPDATED)["visible"]
    other, = [c for c in all_cards(core) if c["character_id"] != char]
    other_id = other["character_id"]
    assert selected(pet, other_id)["scope"] == scope
    assert not ipc(core, "memory_search", character_id=other_id)["items"]
    assert not ipc(core, "conversation_list", character_id=other_id)["items"]
    other_conv = ipc(core, "conversation_create", character_id=other_id)
    other_scope = dict(character_id=other_id, conversation_id=other_conv["conversation_id"])
    assert not ipc(core, "conversation_history", **other_scope)["items"]
    assert len([r for r in ipc(core, "conversation_history", **scope)["items"] if r["kind"] == "user"]) == 2
    profile(pet, "edit")
    assert settled(pet)["target"] == other_id
    draft = {**INITIAL, "description":"本地草稿"}
    profile(pet, "fill", fields=draft)
    profile(pet, "close")
    ipc(core, "character_edit", character_id=other_id, expected_version=1, profile={"language":"ja"})
    profile(pet, "edit")
    row = settled(pet)
    assert row["current"]["language"] == "ja" and row["fields"] == draft
    profile(pet, "draft")
    ipc(core, "character_edit", character_id=other_id, expected_version=2, profile={"language":"fr"})
    profile(pet, "save")
    row = settled(pet)
    assert row["current"]["version"] == 3 and row["fields"] == draft
    profile(pet, "current")
    assert profile(pet)["fields"]["language"] == "fr"
    socket = core / SOCKET
    offline = socket.with_suffix(".offline")
    socket.rename(offline)
    try:
        assert save_fields(pet, draft)["pending"]
    finally:
        offline.rename(socket)
    hold.set()
    profile(pet, "save")
    try:
        control(pet, "character", id=char)
        assert not profile(pet)["visible"]
    finally:
        release.set()
    assert selected(pet, char)["scope"] == scope
    profile(pet, "edit")
    assert settled(pet)["fields"] == UPDATED
    # Recover the old operation after another client has already saved v5.
    ipc(core, "character_edit", character_id=other_id, expected_version=4, profile={"language":"de"})
    control(pet, "character", id=other_id)
    selected(pet, other_id)
    profile(pet, "edit")
    assert not settled(pet)["visible"]
    selected(pet, other_id)
    profile(pet, "edit")
    row = settled(pet)
    assert row["fields"]["language"] == "de" and row["version"] == 5


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--mode", choices=("a7", "a9", "resident"), required=True)
    run(cli.parse_args())
