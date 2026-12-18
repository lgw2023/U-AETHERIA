"""Drive the real memory controls against an isolated Host/Core and loopback DSH."""
import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import tempfile
from threading import Event
import time
from unittest.mock import patch
from uuid import uuid4

from evidence import FULL_RESIDENCY_SECONDS
from quick_chat_acceptance import choose, control, inspect, ipc, open_chat, send_from_field
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art
from workshop_residency import Recording, utc
from aetheria_m0.growth_signals import OBSERVATIONS
from aetheria_m0.host import SOCKET
from m0.tests.identity_integration import expect_rejected, history, state
from m0.tests.integration import gone, ready
from m0.tests.provider import provider
from quick_chat import QuickChat


def memory(pet, action="inspect", **fields):
    return control(pet, "memory", memory=action, **fields)["memory"]


def settled(pet, check=lambda r: True):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        row = memory(pet)
        if row["visible"] and not row["busy"] and check(row):
            return row
    raise AssertionError(row)


def act(pet, action, **fields):
    memory(pet, action, **fields)
    return settled(pet)


def source(pet, text):
    row = settled(pet)
    if not any(t.endswith("　" + text) for t in row["sources"]):
        page = control(pet, "inspect")
        if page["newer"]:
            control(pet, "latest")
            page = inspect(pet, lambda r: r["page_reads"] > page["page_reads"])
        while not any(t.endswith("　" + text) for t in row["sources"]) and page["older"]:
            control(pet, "older")
            page = inspect(pet, lambda r: r["page_reads"] > page["page_reads"])
            row = settled(pet)
    assert any(t.endswith("　" + text) for t in row["sources"]), row
    index, = [i for i, t in enumerate(row["sources"]) if t.endswith("　" + text)]
    memory(pet, "source", index=index)
    return act(pet, "extract")


def seed(core, scope, text):
    op = uuid4().hex
    ipc(core, "submit", **scope, text=text, operation=op)
    asyncio.run(state(core, scope, op, "completed"))
    rows = asyncio.run(history(core, scope))
    src, = [r for r in rows if r["operation"] == op and r["kind"] == "user"]
    return src["source_event_id"]


def review(core, char, target, action, version=1, **values):
    return ipc(core, "memory_review", character_id=char, target_id=target, request_key=uuid4().hex,
               change=dict(action=action, expected_version=version, **values))


class Faults:
    """Change delivery only, after the real bridge returns the Core response."""
    def __init__(self, stack):
        call = QuickChat.memory_call
        self.drop = self.delay = False
        self.entered, self.release = Event(), Event()
        self.reviews = []

        def deliver(bridge, method, item):
            result = call(bridge, method, item)
            if method == "memory_review":
                self.reviews.append((item.copy(), result))
                if self.drop:
                    self.drop = False
                    return {"error": "unavailable"}
            if self.delay and method == "memory_search":
                self.delay = False
                self.entered.set()
                self.release.wait(8)
            return result
        stack.enter_context(patch.object(QuickChat, "memory_call", deliver))


def forgotten(core, scope, source_id):
    char = dict(character_id=scope["character_id"])
    assert not ipc(core, "memory_search", **char, query={"keyword": "喜欢："})["items"]
    owner = ipc(core, "owner")["actor_id"]
    assert not ipc(core, "memory_project", **scope, subject_actor_id=owner,
                   permission_version=1, keyword="喜欢：")["items"]
    asyncio.run(expect_rejected(core, "evidence_unavailable", "memory_extract", **char,
                                allow=True, source_event_id=source_id))
    assert any(r["source_event_id"] == source_id and r["content"] == "我喜欢咖啡"
               for r in asyncio.run(history(core, scope)))


def functional(pet, core, scope, other, faults, endpoint):
    char = scope["character_id"]
    send_from_field(pet, "我喜欢咖啡")
    inspect(pet, lambda r: "我喜欢咖啡" in r["history"] and r["status"] == "已连接")
    source_id, = [r["source_event_id"] for r in asyncio.run(history(core, scope)) if r["kind"] == "user"]
    win = act(pet, "open")
    assert act(pet, "open")["window"] == win["window"] and not win["target"]
    row = source(pet, "我喜欢咖啡")
    candidate = row["target"]
    assert row["version"] == 1 and source_id in row["evidence"] and scope["conversation_id"] in row["evidence"]
    assert source(pet, "我喜欢咖啡")["target"] == candidate
    # Add references through an independent conversation, so both evidence lists paginate.
    duplicate_conversation = ipc(core, "conversation_create", character_id=char)
    duplicate_scope = {k: duplicate_conversation[k] for k in scope}
    for _ in range(5):
        sid = seed(core, duplicate_scope, "我喜欢咖啡")
        assert ipc(core, "memory_extract", character_id=char, allow=True, source_event_id=sid)["candidate_id"] == candidate
    assert source(pet, "我喜欢咖啡")["more"]
    evidence = act(pet, "more")["evidence"]
    assert evidence.count("证据 ") == 6 and duplicate_scope["conversation_id"] in evidence
    faults.drop = True
    row = act(pet, "accept", double=True)
    assert row["retry"] and "未确认" in row["notice"] and len(faults.reviews) == 1
    assert "已接受" in act(pet, "retry")["notice"]
    original, replay = faults.reviews
    assert original == replay and original[1]["status"] == "accepted"
    audit = ipc(core, "memory_audit", character_id=char, target_id=candidate)
    assert [r["action"] for r in audit["items"]] == ["accept"]
    active, = ipc(core, "memory_search", character_id=char)["items"]
    row = act(pet, "active")
    assert row["target"] == active["id"] and row["version"] == active["version"] == 1
    assert source_id in row["evidence"] and row["more"]
    assert act(pet, "more")["evidence"].count("证据 ") == 6
    memory(pet, "draft", text="喜欢：茶")
    row = act(pet, "save", double=True)
    assert row["version"] == 2 and row["draft"] == "喜欢：茶"
    count = len(faults.reviews)
    assert act(pet, "save")["version"] == 2 and len(faults.reviews) == count
    active, = ipc(core, "memory_search", character_id=char)["items"]
    assert (active["content"], active["version"]) == ("喜欢：茶", 2)
    row = act(pet, "forget")
    assert "已在本机停止使用，原始聊天仍保留" in row["notice"] and not any((row["items"], row["evidence"], row["draft"]))
    assert "来源已失效" in source(pet, "我喜欢咖啡")["notice"]
    forgotten(core, scope, source_id)

    for text in ("普通问候", "我的工作日是周五", "我同事喜欢咖啡", "我的密码是测试口令"):
        seed(core, scope, text)
    assert "未产生候选" in source(pet, "普通问候")["notice"]
    item = source(pet, "我的工作日是周五")["target"]
    memory(pet, "draft", text="任意描述")
    row = act(pet, "save")
    assert row["draft"] == "任意描述" and "未保存" in row["notice"] and row["version"] == 1
    review(core, char, item, "edit", content="工作日：周三")
    memory(pet, "draft", text="工作日：周四")
    row = act(pet, "save")
    assert "版本冲突" in row["notice"] and row["draft"] == "工作日：周四" and row["version"] == 2
    assert "工作日：周三" in row["summary"]
    row = act(pet, "save")
    assert "仍待审" in row["notice"] and row["version"] == 3
    writes = [req for req, _ in faults.reviews if req["target_id"] == item]
    assert len({r["request_key"] for r in writes}) == 3
    assert [r["change"]["expected_version"] for r in writes] == [1,1,2]
    row = act(pet, "reject")
    assert not row["items"] and "已拒绝" in row["notice"]
    assert ipc(core, "memory_inspect", character_id=char, candidate_id=item)["status"] == "rejected"
    for text, why in (("我同事喜欢咖啡", "主体尚未确认"), ("我的密码是测试口令", "受限信息")):
        assert why in source(pet, text)["summary"]
        assert why in act(pet, "accept")["notice"]

    # Ensure there are at least six active topics regardless of the ID ordering.
    sid = seed(core, scope, "我们完成了散步")
    shared = ipc(core, "memory_extract", character_id=char, allow=True, source_event_id=sid)["candidate_id"]
    review(core, char, shared, "accept")
    candidates = []
    for text in OBSERVATIONS:
        sid = seed(core, scope, text)
        cid = ipc(core, "memory_extract", character_id=char, allow=True, source_event_id=sid)["candidate_id"]
        candidates.append(cid)
    row = act(pet, "candidates")
    assert row["next"]
    row = act(pet, "next")
    target = row["target"]
    assert target and target not in [original[0]["target_id"], item]
    assert "已拒绝" in act(pet, "reject")["notice"]
    count = len(faults.reviews)
    assert not act(pet, "reject")["target"] and len(faults.reviews) == count
    assert ipc(core, "memory_inspect", character_id=char, candidate_id=target)["status"] == "rejected"
    accepted_observations = []
    for text, cid in zip(OBSERVATIONS, candidates, strict=True):
        if cid != target:
            review(core, char, cid, "accept")
            accepted_observations.append(text)
    first = act(pet, "active")
    assert len(first["items"]) == 5 and first["next"]
    last = act(pet, "next")
    assert 1 <= len(last["items"]) <= 2
    row = act(pet, "item", index=last["items"].index("共同完成：散步"))
    target = row["target"]
    memory(pet, "draft", text="共同完成：拼图")
    review(core, char, first["target"], "correct", content=first["draft"])
    assert act(pet, "save")["notice"] == "纠正已保存"
    assert any(r["id"] == target and r["version"] == 2 for r in ipc(core, "memory_search", character_id=char)["items"])
    assert settled(pet)["target"] == target
    first = act(pet, "refresh")
    review(core, char, first["target"], "correct", first["version"], content=first["draft"])
    assert "第一页" in act(pet, "next")["notice"]
    # The rejected candidate on page two varies with the generated IDs.
    expected = accepted_observations[0]
    memory(pet, "keyword", text=expected.removeprefix("我观察到你"))
    row = act(pet, "search")
    assert row["items"] == [expected] and row["draft"] == expected

    second = choose(pet, "甲鱼")["scope"]
    assert second != scope and second["character_id"] == char
    row = act(pet, "active")
    assert len(row["sources"]) == 1 and len(row["items"]) == 5
    faults.delay = True
    memory(pet, "refresh")
    assert faults.entered.wait(2)
    try:
        b = choose(pet, "乙鱼")["scope"]
        assert b["character_id"] == other
    finally:
        faults.release.set()
    row = act(pet, "active")
    assert not row["items"] and not row["target"] and not row["evidence"] and "乙鱼" in row["title"]
    choose(pet, "甲鱼", "会话 1")
    assert act(pet, "active")["items"]

    socket = core / SOCKET
    offline = socket.with_suffix(".offline")
    socket.rename(offline)
    try:
        settled(pet, lambda r: not r["items"] and not r["evidence"] and "连接" in r["notice"])
    finally:
        offline.rename(socket)
    settled(pet, lambda r: bool(r["items"]))
    gate = endpoint.hold("关记忆窗时继续聊天")
    try:
        send_from_field(pet, "关记忆窗时继续聊天")
        op = inspect(pet, lambda r: r["cancel_enabled"])["operation"]
        assert not memory(pet, "close")["visible"]
        assert ipc(core, "get", **scope, operation=op)["turn_state"] == "running"
        control(pet, "cancel")
        asyncio.run(state(core, scope, op, "cancelled"))
    finally:
        gate.set()
    assert act(pet, "open")["items"]
    old = ipc(core, "status")
    os.kill(old["core_pid"], signal.SIGKILL)
    asyncio.run(ready(core, lambda r: r["core_pid"] != old["core_pid"]))
    forgotten(core, scope, source_id)
    for k in ("core_pid", "dsh_pid"):
        asyncio.run(gone(old[k]))
    return source_id


def residency(pet, core, scope, opts, rec):
    sid = seed(core, scope, "我喜欢咖啡")
    char = scope["character_id"]
    candidate = ipc(core, "memory_extract", character_id=char, allow=True, source_event_id=sid)["candidate_id"]
    review(core, char, candidate, "accept")
    act(pet, "open")
    row = act(pet, "active")
    assert row["evidence"] and row["version"] == 1
    calls, window = row["calls"], row["window"]
    # Start measuring after the visible pet has followed at least one real Core state.
    pet.window("restore", "restored")
    deadline = time.monotonic() + 15
    while not pet.trace()["poll"]["reads"]:
        if time.monotonic() >= deadline:
            raise AssertionError("owned pet window did not begin following")
    rec.started = time.monotonic()
    rec.log("start", renderer_pid=pet.process.pid, seconds=opts.seconds)
    while True:
        rec.sample(pet, core)
        row = settled(pet)
        assert row["window"] == window and row["calls"] == calls
        assert row["in_flight"] == 0 and row["peak"] == 1 and sid in row["evidence"]
        assert control(pet, "inspect")["timer"]
        remaining = rec.started + opts.seconds - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(remaining, 30))
    elapsed = time.monotonic() - rec.started
    rec.log("measurement_end", elapsed_s=elapsed, memory_calls=calls, memory_peak=row["peak"],
            memory_in_flight=row["in_flight"])
    return elapsed


def run(opts):
    os.umask(0o077)
    opts.output.mkdir(mode=0o700)
    report = dict(provenance(), started=utc(), status="partial")
    summary = opts.output / "summary.json"
    summary.write_text(json.dumps(report, indent=2))
    with (tempfile.TemporaryDirectory(prefix="a5-", dir="/tmp") as tmp, ExitStack() as stack,
          (opts.output / "resources.jsonl").open("x") as stream):
        root = Path(tmp)
        placement = {"width": 186, "x": .04 if opts.seconds else .97, "y": .02}
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": placement}))
        args = parser().parse_args(["--state", tmp, "--core-state", str(root/"core"), "--start-host", "dsh"])
        endpoint = stack.enter_context(provider())
        args.probe, args.node, args.dsh, args.provider_port = True, shutil.which("node"), opts.dsh, endpoint.server_port
        synthetic_art(stack)
        faults = Faults(stack)
        binary = build(args, opts.output / "build")
        catalog = Catalog(root/"assets")
        rec = Recording(opts, stream)
        core = args.core_state
        with owned_host(args) as host:
            initial = asyncio.run(ready(core))
            char, other = [ipc(core, "character_create", profile={"display_name": n})["character_id"] for n in ("甲鱼","乙鱼")]
            conv = ipc(core, "conversation_create", character_id=char)
            scope = {k: conv[k] for k in ("character_id","conversation_id")}
            with session(args, binary, catalog, opts.output/"first.jsonl") as pet:
                open_chat(pet)
                choose(pet, "甲鱼", f"会话 {conv['number']}")
                if opts.seconds:
                    report["elapsed_s"] = residency(pet, core, scope, opts, rec)
                else:
                    sid = functional(pet, core, scope, other, faults, endpoint)
                pet.quit()
            if not opts.seconds:
                with session(args, binary, catalog, opts.output/"reopen.jsonl") as pet:
                    open_chat(pet)
                    act(pet, "open")
                    assert act(pet, "active")["items"]
                    forgotten(core, scope, sid)
                    archived = ipc(core, "character_archive", character_id=char, expected_version=1)
                    settled(pet, lambda r: not r["items"] and not r["evidence"] and "归档" in r["title"])
                    ipc(core, "character_restore", character_id=char, expected_version=archived["version"])
                    choose(pet, "甲鱼", f"会话 {conv['number']}")
                    assert not act(pet, "active")["items"]
                    assert "来源已失效" in source(pet, "我的工作日是周五")["notice"]
                    pet.quit()
            final = ipc(core, "status")
            ipc(core, "stop")
            assert host.wait(timeout=15) == 0
        pids = rec.pids | {r[k] for r in (initial,final) for k in ("host_pid","core_pid","dsh_pid")}
        for f in opts.output.glob("*.jsonl"):
            if f.name == "resources.jsonl":
                continue
            rows = [json.loads(line) for line in f.read_text().splitlines()]
            assert rows[-1]["kind"] == "process_ended" and rows[-1]["returncode"] == 0
            pids.add(rows[-1]["pid"])
            shutdown, = [r for r in rows if r["kind"] == "workshop_shutdown"]
            assert not shutdown["timer_count"] and not shutdown["snapshot"]["active_timers"]
            for r in rows:
                if r["kind"] == "webkit_processes":
                    pids.update(r["services"].values())
        for pid in pids:
            asyncio.run(gone(pid))
    report.update(status="passed", ended=utc(), remaining_owned_pids=[], mode="residency" if opts.seconds else "functional")
    summary.write_text(json.dumps(report, indent=2)+"\n")
    print(summary, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--seconds", type=int, choices=(0, FULL_RESIDENCY_SECONDS, 1800), default=0)
    run(cli.parse_args())
