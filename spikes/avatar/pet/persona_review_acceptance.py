"""Exercise native persona controls on an isolated cognitive-preview Host and loopback receiver."""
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
import time
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from evidence import FULL_RESIDENCY_SECONDS
from character_editor_acceptance import INITIAL, all_cards, profile, save_fields, selected
from context_preview_acceptance import save, user_turn
from context_preview_residency import audit, visible
from memory_acceptance import act, memory, review, seed
from quick_chat_acceptance import control, inspect, ipc, open_chat, send_from_field
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import Recording
from m0.tests.integration import gone, ready
from m0.tests.cognitive_integration import cold_forget, discarded
from m0.tests.social_integration import approved_memory, review_fault_environment
from m0.tests.identity_integration import create as create_scope, expect_rejected
from aetheria_m0.__main__ import request
from aetheria_m0.host import SOCKET
from m0.tests.provider import provider
from quick_chat import QuickChat, PERSONA_FIELDS

OBSERVATION = "我观察到你先给短结论再解释"
FIELD = {"value": "简要作答", "scene": "回答问题时"}


def probe(pet, action="inspect", **fields):
    return control(pet, "persona", persona=action, **fields)["persona"]


def action(pet, key, **fields):
    row = probe(pet, key, **fields)
    for _ in range(24):
        if not row["busy"]:
            return row
        row = probe(pet)
    raise AssertionError(row)


def item(pet, title):
    choices = probe(pet)["items"]
    index, = [i for i, text in enumerate(choices) if title in text]
    return action(pet, "item", index=index)


def chat_turn(pet, endpoint, scope, text, out=None, verify_paint=None):
    count = len(endpoint.requests)
    before = pet.window() if out else None
    gate = endpoint.hold(text)
    try:
        send_from_field(pet, text)
        row = inspect(pet, lambda r: r["cancel_enabled"] and "回复　" in r["history"])
        if out:
            image, ack = visual(pet, row["operation"], "speaking")
            window = pet.window()
            assert visible(before) and visible(window) and window["native_portrait"]
            assert window["image_digest"] == image["digest"] != before["image_digest"]
            assert ack["command_id"] == image["command_id"] and ack["conversation_id"] == scope["conversation_id"]
            if verify_paint:
                verify_paint()
            save(out/"preflight.json", dict(before=before, window=window, visual=image, ack=ack))
    finally:
        gate.set()
    inspect(pet, lambda r: not r["operation"] and r["status"] == "已连接" and text in r["history"])
    assert len(endpoint.requests) == count + 1


def residency(opts, out, pet, core, calls, traffic):
    editor = action(pet, "open")
    window = pet.window("restore", "restored")
    assert visible(window) and editor["visible"] and editor["version"] == 1
    baseline = calls.copy()
    links = []
    with (out / "resources.jsonl").open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = time.monotonic()
        rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"],
                persona_window=editor["window"])
        while True:
            rec.sample(pet, core)
            w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
            current = probe(pet)
            assert visible(w) and w["window_number"] == window["window_number"]
            assert current == editor and calls == baseline and traffic == {"active":0, "peak":1}
            assert control(pet, "inspect")["timer"]
            links.append(dict(window_seq=w["seq"], wall_ms=w["wall_ms"], persona_window=current["window"], window_number=w["window_number"], traffic=traffic.copy(),
                              renderer_pid=pet.process.pid, persona_requests=dict(calls)))
            remaining = rec.started + FULL_RESIDENCY_SECONDS - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(30, remaining))
        rec.log("measurement_end", elapsed_s=time.monotonic()-rec.started, persona_request_delta=0)
    save(out / "persona-samples.json", links)


def create(pet, core):
    profile(pet, "new")
    assert not save_fields(pet, INITIAL)["visible"]
    card, = all_cards(core)
    selected(pet, card["character_id"])
    return card


def new_conversation(pet):
    control(pet, "create")
    return inspect(pet, lambda r: r["send_enabled"] and not r["busy"])["scope"]


def external_edit(core, char, version, pair):
    return ipc(core, "persona_control", character_id=char, request_key=uuid4().hex,
               change=dict(action="edit", expected_persona_version=version, field_id="habit", value=pair))


def witness(out, pet, core, endpoint, scope, text, ui, field):
    turn, = [r for r in ipc(core, "conversation_history", **scope)["items"]
             if r["kind"] == "user" and r["content"] == text]
    with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
        raw, = db.execute("""
            SELECT b.metadata FROM conversation_turns t JOIN context_builds b ON b.session=t.context_session
            WHERE (t.operation,t.id,t.character_id,t.conversation_id)=(?,?,?,?)
        """, (turn["operation"], turn["turn_id"], scope["character_id"], scope["conversation_id"])).fetchone()
    manifest = json.loads(raw)["cognitive_manifest"]
    received = endpoint.archives[text]
    assert endpoint.requested[text] == 1 and received["identity"]["conversation_id"] == scope["conversation_id"]
    assert manifest["persona_version"] == received["persona"]["version"] == ui["version"]
    assert received["persona"]["fields"][field] == {k: ui[k] for k in ("value", "scene")}
    ref, = [r for r in manifest["included_refs"]["persona"] if r["field_id"] == field]
    assert ref["version"] == ui["version"]
    if field == "expression_style":
        assert len(ref["evidence"]) == 2
    save(out / (turn["operation"] + ".json"), dict(scope=scope, operation=turn["operation"], turn_id=turn["turn_id"],
         appkit=ui, manifest=manifest, received=received))


def growth(out, pet, core, endpoint, scope, dropped):
    for _ in range(2):
        chat_turn(pet, endpoint, scope, OBSERVATION)
    row = act(pet, "open")
    sources = [i for i, text in enumerate(row["sources"]) if text.endswith("　" + OBSERVATION)]
    assert len(sources) == 2
    targets = []
    for index in sources:
        memory(pet, "source", index=index)
        targets.append(act(pet, "extract")["target"])
    assert targets[0] == targets[1] and targets[0]
    assert "已接受" in act(pet, "accept")["notice"]
    memory(pet, "close")
    action(pet, "pane", index=1)
    row = action(pet, "item", index=1)
    assert row["detail"].count("来源 ") == 2 and row["selected"]["version"] == 1
    dropped.add("persona_evaluate")
    assert action(pet, "evaluate")["pending"]
    row = action(pet, "retry")
    assert row["selected"]["status"] == "pending" and len(row["selected"]["evidence_refs"]) == 2
    action(pet, "fill", **FIELD)
    edited = action(pet, "save")
    assert not edited["accept"] and not edited["selected"] and "待审" in edited["notice"]
    row = action(pet, "item", index=1)
    assert row["selected"]["edited"] and row["selected"]["after"] == FIELD
    row = action(pet, "accept", double=True)
    assert not row["accept"] and not action(pet, "accept")["selected"]
    action(pet, "pane", index=0)
    ui = item(pet, "表达风格")
    assert ui["value"] == FIELD["value"]
    return ui


def functional(out, pet, core, endpoint, card, dropped):
    char = card["character_id"]
    row = action(pet, "open")
    assert row["version"] == 3 and not row["pending"]
    assert item(pet, "习惯")["value"] == "另一客户端"
    assert action(pet, "clear")["version"] == 4
    assert "未设置" in probe(pet)["detail"]
    assert action(pet, "lock")["version"] == 4
    action(pet, "fill", **FIELD)
    ui = action(pet, "save")
    assert ui["version"] == 5 and ui["selected"]["locked"]
    assert action(pet, "lock")["version"] == 5
    action(pet, "pane", index=4)
    assert action(pet, "pause")["version"] == 5
    scope = new_conversation(pet)
    assert not endpoint.requests
    ui = growth(out, pet, core, endpoint, scope, dropped)
    assert len(endpoint.requests) == 2
    text = "cognitive:普通编辑前"
    gate = endpoint.hold(text)
    try:
        send_from_field(pet, text)
        inspect(pet, lambda r: r["cancel_enabled"] and "回复　preview" in r["history"])
        witness(out, pet, core, endpoint, scope, text, ui, "expression_style")
        # Change a different field; the first turn retains its derived expression style.
        item(pet, "习惯")
        action(pet, "fill", value="核对依据", scene="讨论证据时")
        newer = action(pet, "save")
        assert newer["version"] == ui["version"] + 1
    finally:
        gate.set()
    inspect(pet, lambda r: not r["operation"] and "回复　preview none" in r["history"])
    second = new_conversation(pet)
    assert scope != second and scope["character_id"] == second["character_id"]
    text = "cognitive:另一会话"
    chat_turn(pet, endpoint, second, text)
    witness(out, pet, core, endpoint, second, text, newer, "habit")
    assert ipc(core, "character_get", character_id=char) == card
    act(pet, "open")
    assert act(pet, "active")["target"]
    hard_text = "cognitive:人格依据撤回"
    endpoint.responder = lambda text, archive: "撤回前缀 迟到终态" if text == hard_text else None
    gate = endpoint.hold(hard_text)
    try:
        send_from_field(pet, hard_text)
        inspect(pet, lambda r: r["history"].endswith("回复　撤回前缀"))
        turn = user_turn(core, second, hard_text)
        assert endpoint.archives[hard_text]["persona"]["fields"]["expression_style"] == FIELD
        assert "停止使用" in act(pet, "forget")["notice"]
        assert ipc(core, "stream_prefix", **second, operation=turn["operation"], turn_id=turn["turn_id"])["prefix"] is None
    finally:
        gate.set()
    asyncio.run(discarded(core, second, turn["operation"], "persona_evidence_invalidated"))
    inspect(pet, lambda r: not r["operation"] and "撤回前缀" not in r["history"] and "迟到终态" not in r["history"])
    assert item(pet, "表达风格")["value"] == ""
    action(pet, "pane", index=4)
    versions = probe(pet)
    if versions["next"] and not any(t.startswith(f'v{ui["version"]} ·') for t in versions["items"]):
        action(pet, "next")
    prev = item(pet, f'v{ui["version"]} ·')
    assert "expression_style" not in prev["selected"]["fields"]
    assert action(pet, "rollback")["version"] == newer["version"] + 1
    current = ipc(core, "persona_get", character_id=char)
    assert current["paused"] and not current["evidence_refs"] and current["restored_from"] == ui["version"]
    assert len(endpoint.requests) == 5
    save(out / "received.json", endpoint.requests)


def recovery(pet, core, endpoint, out, dropped, calls):
    card = create(pet, core)
    char = card["character_id"]
    scope = new_conversation(pet)
    action(pet, "open")
    item(pet, "习惯")
    action(pet, "fill", **FIELD)
    probe(pet, "close")
    external_edit(core, char, 1, dict(value="竞争值",scene="共同编辑"))
    row = action(pet, "open")
    assert row["conflict"] and row["value"] == FIELD["value"] and "竞争值" in row["detail"]
    action(pet, "rebase")
    external_edit(core, char, 2, dict(value="再次更新",scene="共同编辑"))
    row = action(pet, "save")
    assert row["conflict"] and row["value"] == FIELD["value"] and "再次更新" in row["detail"]
    action(pet, "rebase")
    socket = core / SOCKET
    offline = socket.with_suffix(".offline")
    socket.rename(offline)
    try:
        assert action(pet, "save")["pending"]
    finally:
        offline.rename(socket)
    probe(pet, "close")
    assert action(pet, "open")["version"] == 4
    with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
        key, = db.execute("SELECT request_key FROM persona_reviews WHERE character_id=? AND action='edit' ORDER BY seq DESC LIMIT 1", (char,)).fetchone()
    asyncio.run(expect_rejected(core, "id_conflict", "persona_control", character_id=char, request_key=key,
                change=dict(action="edit", expected_persona_version=3, field_id="habit", value=None)))
    assert not endpoint.requests
    # Another character with the same display name has independent state and no conversation.
    profile(pet, "new")
    assert not save_fields(pet, INITIAL)["visible"]
    other, = [c["character_id"] for c in all_cards(core) if c["character_id"] != char]
    assert selected(pet, other)["scope"] == scope
    row = action(pet, "open")
    assert row["target"] == other and row["version"] == 1
    item(pet, "习惯")
    action(pet, "fill", value="另一草稿", scene="角色乙")
    control(pet, "character", id=char)
    selected(pet, char)
    assert action(pet, "open")["value"] == FIELD["value"]
    entered, release = Event(), Event()
    original = QuickChat.handle

    async def delayed(chat, key, body):
        result = await original(chat, key, body)
        if key == "persona_get" and body["character_id"] == char and not entered.is_set():
            entered.set()
            assert release.wait(12)
        return result

    with patch.object(QuickChat, "handle", delayed):
        probe(pet, "refresh")
        try:
            assert entered.wait(3)
            control(pet, "character", id=other)
            assert selected(pet, other)["scope"] == scope
            probe(pet, "open")
        finally:
            release.set()
        row = action(pet, "inspect")
        assert row["target"] == other and row["value"] == "另一草稿" and row["version"] == 1
    control(pet, "character", id=char)
    selected(pet, char)
    action(pet, "open")
    own = asyncio.run(approved_memory(core, scope, "owner", "我的工作日是周一"))
    sid = seed(core, scope, "我同事喜欢咖啡")
    external = ipc(core, "memory_extract", character_id=char, source_event_id=sid, allow=True)["candidate_id"]
    actor = ipc(core, "memory_external_create", character_id=char, label="同事")["subject_actor_id"]
    review(core, char, external, "edit", subject_actor_id=actor)
    external_mid = review(core, char, external, "accept", version=2)["memory_id"]
    one = asyncio.run(approved_memory(core, scope, "one", "我观察到你主动了解园艺"))
    # Unapproved and rejected A5 candidates cannot appear in the authoritative picker.
    sid = seed(core, scope, "我观察到你先询问再给建议")
    pending = ipc(core, "memory_extract", character_id=char, source_event_id=sid, allow=True)["candidate_id"]
    action(pet, "pane", index=1)
    assert len(probe(pet)["items"]) == 2
    assert action(pet, "item", index=1)["selected"]["id"] == one
    assert "证据不足" in action(pet, "evaluate")["notice"]
    review(core, char, pending, "reject")
    for invalid in (own, external_mid, pending):
        asyncio.run(expect_rejected(core, "evidence_unavailable", "persona_evaluate",
                    character_id=char, memory_id=invalid, memory_version=1, permission_version=1,
                    expected_persona_version=4, allow=True))
    mids = {}
    for key, observation in (("expression_style", OBSERVATION), ("habit", "我观察到你先确认重点再回答")):
        mid = asyncio.run(approved_memory(core, scope, key, observation, count=2))
        result = ipc(core, "persona_evaluate", character_id=char, allow=True, memory_id=mid, memory_version=1,
                     expected_persona_version=4, permission_version=1)
        mids[result["candidate_id"]] = mid
    first, second = sorted(mids)
    review(core, char, mids[first], "forget")
    # Limit the real Core page size to one so it returns [] plus a valid continuation.
    async def single_page(chat, key, body):
        if key == "persona_candidates":
            body = {**body, "limit":1}
        return await original(chat, key, body)
    with patch.object(QuickChat, "handle", single_page):
        row = action(pet, "pane", index=2)
        assert row["next"] and len(row["items"]) == 1
        row = action(pet, "next")
        assert len(row["items"]) == 2
        row = action(pet, "item", index=1)
        assert row["selected"]["id"] == second
        action(pet, "pane", index=0)
        item(pet, "表达风格" if row["selected"]["field_id"] == "expression_style" else "习惯")
        assert action(pet, "lock")["version"] == 4
        action(pet, "pane", index=2)
        assert not probe(pet)["accept"]
        assert action(pet, "save")["selected"]["version"] == 1
        row = action(pet, "reject", double=True)
        assert not row["selected"] and not row["accept"]
        assert action(pet, "reject")["version"] == 4
    result = ipc(core, "persona_evaluate", character_id=char, allow=True, memory_id=mids[second],
                 memory_version=1, expected_persona_version=4, permission_version=1)
    assert result == {"status":"rejected", "candidate_id":second}
    action(pet, "pane", index=1)
    for i in range(1,len(probe(pet)["items"])):
        if action(pet, "item", index=i)["selected"]["id"] == mids[second]:
            break
    else:
        raise AssertionError("missing exact rejected version")
    dropped.add("persona_evaluate")
    assert action(pet, "evaluate")["pending"]
    external_edit(core, char, 4, dict(value="竞争推进",scene="评估回执丢失"))
    before = calls["persona_evaluate"]
    row = action(pet, "retry")
    assert "冲突" in row["notice"] and row["pane"] == 3 and row["version"] == 5
    assert calls["persona_evaluate"] == before+1
    assert ipc(core, "persona_inspect", character_id=char,candidate_id=second)["status"] == "rejected"
    audit_page = action(pet, "pane", index=5)
    assert len(audit_page["items"]) > 1 and "控制记录" in action(pet, "item", index=1)["detail"]
    save(out/"recovery.json", dict(empty_page_continued=True, frozen_evaluation_conflict=row,
         audit=ipc(core,"persona_audit",character_id=char), identity=card, other=other))


def correction(out, pet, core, endpoint):
    char = create(pet,core)["character_id"]
    scope = new_conversation(pet)
    mid = asyncio.run(approved_memory(core,scope,"walk","我们完成了散步",count=2))
    action(pet,"open")
    action(pet,"pane",index=1)
    assert action(pet,"item",index=1)["selected"]["id"] == mid
    row = action(pet,"evaluate")
    cid = row["selected"]["id"]
    action(pet,"fill",value="一起散步",scene="安排活动时")
    # A second client edits this suggestion without advancing the persona version.
    ipc(core,"persona_control",character_id=char,request_key="competing-edit",
          change=dict(action="edit_candidate",expected_persona_version=1,candidate_id=cid,
                      expected_candidate_version=1,value=dict(value="考虑户外",scene="休闲时")))
    conflict = action(pet,"save")
    assert conflict["conflict"] and conflict["value"] == "一起散步" and "考虑户外" in conflict["detail"]
    action(pet,"rebase")
    assert not action(pet,"save")["selected"]
    action(pet,"item",index=1)
    assert action(pet,"accept")["version"] == 2
    action(pet,"pane",index=4)
    assert "一起散步" in item(pet,"v2 ·")["detail"]
    act(pet,"open")
    assert act(pet,"active")["target"] == mid
    text = "cognitive:纠正进行中"
    endpoint.responder = lambda text, archive: "旧依据前缀 迟到回复"
    held = endpoint.hold(text)
    try:
        send_from_field(pet,text)
        inspect(pet,lambda r:r["history"].endswith("回复　旧依据前缀"))
        turn = user_turn(core,scope,text)
        assert endpoint.archives[text]["persona"]["fields"]["habit"]["value"] == "一起散步"
        entered, release = Event(), Event()
        original = QuickChat.handle
        async def delayed(chat,key,body):
            result = await original(chat,key,body)
            if key == "persona_get" and body.get("persona_version") == 2 and not entered.is_set():
                entered.set()
                assert release.wait(12)
            return result
        with patch.object(QuickChat,"handle",delayed):
            probe(pet,"refresh")
            try:
                assert entered.wait(4)
                memory(pet,"draft",text="共同完成：读书计划")
                assert act(pet,"save")["version"] == 2
                assert "一起散步" not in probe(pet)["detail"]
            finally:
                release.set()
            row = action(pet,"inspect")
            assert row["selected"]["version"] == 2 and not row["selected"]["fields"]
            assert not row["selected"]["evidence_refs"] and "一起散步" not in row["detail"]
        assert ipc(core,"stream_prefix",**scope,operation=turn["operation"],turn_id=turn["turn_id"])["prefix"] is None
    finally:
        held.set()
    asyncio.run(discarded(core,scope,turn["operation"],"persona_evidence_invalidated"))
    inspect(pet,lambda r:not r["operation"] and "旧依据前缀" not in r["history"] and "迟到回复" not in r["history"])
    action(pet,"pane",index=3)
    row = action(pet,"item",index=1)
    assert row["selected"]["after"] is None and row["selected"]["reason"] is None and not row["selected"]["evidence_refs"]
    save(out/"correction.json",dict(conflict=conflict,old_turn=turn,redacted=row,actual_provider=endpoint.archives[text]))
    assert endpoint.requested[text] == 1 and len(endpoint.requests) == 3


async def cold(core, endpoint, args):
    _, scope = await create_scope(core, "冷对账角色")
    char = scope["character_id"]
    mid = await approved_memory(core, scope, "source", OBSERVATION, count=2)
    proposal = await request(core, "persona_evaluate", character_id=char, allow=True, memory_id=mid,
                             memory_version=1, expected_persona_version=1, permission_version=1)
    await request(core, "persona_control", character_id=char, request_key="accept",
                  change=dict(action="accept", candidate_id=proposal["candidate_id"],
                              expected_candidate_version=1, expected_persona_version=1))

    def reply(text, archive):
        return "已采用 " + archive["persona"]["fields"]["expression_style"]["value"]

    endpoint.responder = reply
    async def forget():
        return await request(core, "memory_review", character_id=char, target_id=mid, request_key="cold-forget",
                             change=dict(action="forget", expected_version=1))
    config = SimpleNamespace(node=Path(args.node), dsh=args.dsh)
    return await cold_forget(core, endpoint, config, scope, forget, expected_reply="已采用 先给短结论",
                             invalidation="persona_evidence_invalidated")


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial", mode=opts.mode)
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a11-", dir="/tmp") as tmp, ExitStack() as stack:
        root = Path(tmp)
        core = root / "core"
        endpoint = stack.enter_context(provider())
        args = parser().parse_args(["--state",tmp,"--core-state",str(core),"--start-host","dsh","--cognitive-context-preview"])
        args.probe, args.node, args.dsh, args.provider_port = True, shutil.which("node"), opts.dsh.resolve(), endpoint.server_port
        (root/"window.plist").write_bytes(plistlib.dumps({"top":True,"placement":{"width":186,"x":.04,"y":.02}}))
        synthetic_art(stack)
        binary = build(args, out / "build")
        catalog = Catalog(root/"assets")
        calls, dropped = Counter(), set()
        traffic = {"active":0, "peak":0}
        original = QuickChat.handle

        async def counted(chat, key, body):
            if key not in PERSONA_FIELDS:
                return await original(chat, key, body)
            calls[key] += 1
            traffic["active"] += 1
            traffic["peak"] = max(traffic["active"], traffic["peak"])
            try:
                result = await original(chat, key, body)
                if key in dropped and "error" not in result:
                    dropped.remove(key)
                    return {"error":"unavailable"}
                return result
            finally:
                traffic["active"] -= 1

        stack.enter_context(patch.object(QuickChat, "handle", counted))
        if opts.mode == "cold":
            stack.enter_context(patch.dict(os.environ, review_fault_environment(root/"fault", "memory_review", "cold-forget")))
        with owned_host(args):
            status = asyncio.run(ready(core))
            if opts.mode == "functional":
                with session(args, binary, catalog, out/"first.jsonl") as pet:
                    assert not open_chat(pet)["scope"]
                    card = create(pet, core)
                    char = card["character_id"]
                    row = action(pet, "open")
                    assert row["visible"] and row["version"] == 1 and row["window"] == action(pet, "open")["window"]
                    assert "未设置" in item(pet, "习惯")["detail"]
                    action(pet, "compose")
                    assert probe(pet)["version"] == 1
                    action(pet, "fill", **FIELD)
                    dropped.add("persona_control")
                    assert action(pet, "save", double=True)["pending"]
                    external_edit(core, char, 2, dict(value="另一客户端",scene="核对时"))
                    assert not endpoint.requests and not control(pet, "inspect")["scope"]
                    pet.quit()
                os.kill(status["core_pid"], signal.SIGKILL)
                status = asyncio.run(ready(core, lambda r: r["core_pid"] != status["core_pid"]))
            if opts.mode == "cold":
                terminal = asyncio.run(cold(core, endpoint, args))
                meta.update(terminal=terminal)
                status = asyncio.run(ready(core))
            else:
                native(args, binary, catalog, out, opts, core, endpoint, calls, traffic, dropped,
                       card if opts.mode == "functional" else None)
        shutil.copy2(core/"core.sqlite", out/"core.sqlite")
        for k in ("host_pid", "core_pid", "dsh_pid"):
            asyncio.run(gone(status[k]))
    if opts.mode == "resident":
        meta.update(audit(out))
        samples = [json.loads(l) for l in (out/"resources.jsonl").read_text().splitlines()][1:-1]
        cache = {(r["cached_images"],r["expression_images"]) for r in samples}
        assert len(cache) == 1
        meta.update(cache=cache.pop(), persona_request_delta=0)
    meta.update(status="passed", persona_calls=dict(calls), persona_traffic=traffic, loopback_requests=len(endpoint.requests))
    save(out/"summary.json", meta)


def native(args, binary, catalog, out, opts, core, endpoint, calls, traffic, dropped, card):
    with session(args, binary, catalog, out/"native.jsonl") as pet:
        open_chat(pet)
        if opts.mode == "resident":
            card = create(pet, core)
            scope = new_conversation(pet)
            pet.window("restore", "restored")
            chat_turn(pet, endpoint, scope, "cognitive:常驻预检", out)
            residency(opts, out, pet, core, calls, traffic)
            assert len(endpoint.requests) == 1
        elif opts.mode == "correction":
            correction(out, pet, core, endpoint)
        elif opts.mode == "review":
            recovery(pet, core, endpoint, out, dropped, calls)
        else:
            functional(out, pet, core, endpoint, card, dropped)
        pet.quit()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--mode", required=True, choices=("functional", "resident", "cold", "review", "correction"))
    run(cli.parse_args())
