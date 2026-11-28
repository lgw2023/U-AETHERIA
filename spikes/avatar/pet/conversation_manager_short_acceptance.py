"""Serial AppKit exercises for A15, using isolated Core and loopback DSH."""
import argparse
import asyncio
from contextlib import ExitStack, closing
import json
import os
import signal
import shutil
import subprocess
import sys
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.history import build
from aetheria_m0.live import BASE_CATEGORIES, COMBINED_CATEGORIES, MEMORY_CATEGORIES, read_route
from aetheria_m0.store import Store
from character_editor_acceptance import profile, save_fields, selected
from character_lifecycle_acceptance import create_source
from context_preview_acceptance import basis, save
from conversation_manager_acceptance import manage, start
from live_persona_acceptance import MANUAL, ROLE, native, prepare_fields
from live_persona_trial import GROWTH, db_count, record
from persona_review_acceptance import chat_turn
from quick_chat import QuickChat
from quick_chat_acceptance import control, inspect, ipc, open_chat, send_from_field
from workshop_acceptance import Catalog, build as native_build, parser as pet_parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from m0.tests.identity_integration import state
from m0.tests.integration import gone, ready
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory
from m0.tests.test_identity_conversation import complete, new_conversation

SECRET_TITLE = "仅本机整理的标题 🫧"


def child(core, scope, method, **fields):
    return ipc(core, "conversation_" + method + "_receipted", **scope, **fields, request_key=uuid4().hex)


def bind(pet, identifier):
    manage(pet, "bind")
    return inspect(pet, lambda row: row["send_enabled"] and row["scope"].get("conversation_id") == identifier)["scope"]


def title(pet, value, *, marked=False):
    manage(pet, "compose" if marked else "title", title=value)
    return manage(pet, "rename")


def archive(pet):
    manage(pet, "state")
    row = manage(pet, "confirm")
    assert row["selected"]["state"] == "archived", row
    return row


def choose(pet, identifier):
    control(pet, "character", id=identifier)
    inspect(pet, lambda row: not row["busy"] and row["character_id"] == identifier)


def length_at(core, scope):
    return ipc(core, "conversation_status", **scope)["history_seq"]


def seeded_history(core):
    with closing(Store(core / "core.sqlite")) as store:
        _, scope = new_conversation(store, "分页历史夹具")
        for i in range(10):
            complete(store, scope, f"historical-{i}", f"既有输入 {i}", f"既有答复 {i}")
        store.submit("tool-history", "原生工具结果", scope=scope)
        store.record_context("tool-history", build(store, scope)[1], scope)
        store.claim("tool-history")
        store.bound("tool-history", "tool-user")
        store.turn("tool-history", 1)
        store.tool("tool-history", "large-tool")
        store.receipt("tool-history", "large-tool", {"state": "succeeded", "source": "dsh-session-log", "eventSeq": 5, "result": "大" * 28000})
        store.settle("tool-history", "completed", [])
    return dict(scope._asdict())


def functional(opts, pet, endpoint, history_scope):
    core = opts.core
    profile(pet, "new")
    assert not save_fields(pet, dict(display_name=ROLE, description="虚构的观察记录伙伴", language="zh"))["visible"]
    card, = [row for row in ipc(core, "character_list")["items"] if row["display_name"] == ROLE]
    selected(pet, card["character_id"])
    card, scope = start(pet, core, card)
    original = scope["conversation_id"]
    assert manage(pet, "history")["history_status"] == "暂无已保存历史"
    count = len(endpoint.requests)
    row = title(pet, SECRET_TITLE, marked=True)
    assert row["selected"]["title"] == SECRET_TITLE
    assert row["selected"]["version"] == 1 and row["selected"]["metadata_revision"] == 2, row
    assert row["history_open"]
    assert bind(pet, original) == scope
    send_from_field(pet, "中文组字后的本机流式回复")
    gate = endpoint.hold("流式期间改会话标题")
    try:
        inspect(pet, lambda r: not r["operation"] and r["send_enabled"] and "中文组字后的本机流式回复" in r["history"])
        send_from_field(pet, "流式期间改会话标题")
        running = inspect(pet, lambda r: r["cancel_enabled"] and r["history"].count("回复　") >= 2)
        earlier = ipc(core, "status")["context"]["hash"]
        assert title(pet, SECRET_TITLE + "二")["selected"]["metadata_revision"] == 3
        still_running = inspect(pet, lambda r: r["cancel_enabled"] and r["operation"] == running["operation"])
        assert still_running["history"].count("回复　") >= 2
        assert ipc(core, "status")["context"]["hash"] == earlier
    finally:
        gate.set()
    asyncio.run(state(core, scope, running["operation"], "completed"))
    assert len(endpoint.requests) == count + 2
    assert SECRET_TITLE not in json.dumps(endpoint.requests, ensure_ascii=False)
    assert title(pet, SECRET_TITLE)["selected"]["title"] == SECRET_TITLE
    assert title(pet, "　 ")["selected"]["title"] is None
    assert title(pet, SECRET_TITLE)["selected"]["title"] == SECRET_TITLE
    peer = manage(pet, "create")["selected"]["conversation_id"]
    row = title(pet, SECRET_TITLE)
    assert row["selected"]["conversation_id"] == peer and peer != original
    assert control(pet, "inspect")["scope"] == scope
    assert archive(pet)["selected"]["conversation_id"] == peer
    manage(pet, "filter", archived=False)
    manage(pet, "select", id=original)
    control(pet, "input", text="归档保留的快捷草稿")
    assert archive(pet)["selected"]["conversation_id"] == original
    assert inspect(pet, lambda r: not r["send_enabled"] and "已归档" in r["status"])["draft"] == "归档保留的快捷草稿"
    assert manage(pet, "filter", archived=False)["list"] == []
    manage(pet, "filter", archived=True)
    manage(pet, "select", id=original)
    row = manage(pet, "state")
    assert row["selected"]["conversation_id"] == original and row["selected"]["title"] == SECRET_TITLE
    assert inspect(pet, lambda r: r["send_enabled"])["scope"] == scope
    assert control(pet, "inspect")["draft"] == "归档保留的快捷草稿"
    manage(pet, "close")
    opened = manage(pet, "open")
    assert opened["selected"]["conversation_id"] == original

    target = dict(owner_id=card["owner_id"], character_id=card["character_id"])
    child(core, dict(target, conversation_id=original), "rename", expected_permission_version=1,
          expected_metadata_revision=opened["selected"]["metadata_revision"], title="另一连接的标题")
    conflict = title(pet, "保留的冲突草稿")
    assert "资料已更新" in conflict["notice"] and conflict["title"] == "保留的冲突草稿", conflict
    assert conflict["selected"]["title"] == "另一连接的标题"
    manage(pet, "close")
    assert manage(pet, "open")["title"] == "保留的冲突草稿"
    assert manage(pet, "rename")["selected"]["title"] == "保留的冲突草稿"

    for i in range(35):
        created = child(core, target, "create", expected_permission_version=1)["current"]
        if i < 17:
            child(core, {**target, "conversation_id":created["conversation_id"]}, "archive",
                  expected_permission_version=1, expected_version=1)
    assert manage(pet, "refresh")["next"]
    assert len(manage(pet, "next")["list"]) == 3
    assert manage(pet, "filter", archived=True)["next"]
    assert len(manage(pet, "next")["list"]) == 2
    archived = ipc(core, "character_archive", character_id=card["character_id"], expected_version=card["version"])
    assert "恢复角色" in manage(pet, "refresh")["notice"]
    assert not manage(pet)["can_create"]
    ipc(core, "character_restore", character_id=card["character_id"], expected_version=archived["version"])
    assert manage(pet, "refresh")["can_create"]

    choose(pet, history_scope["character_id"])
    hs = {k: history_scope[k] for k in ("character_id", "conversation_id")}
    manage(pet, "open")
    first = manage(pet, "history")
    assert first["history_open"] and first["history_next"] and "既有输入 0" in first["history"]
    ipc(core, "submit", **hs, operation="other-client", text="并发新增历史项")
    asyncio.run(state(core, hs, "other-client", "completed"))
    texts = [first["history"]]
    row = first
    while row["history_next"]:
        row = manage(pet, "history_next")
        assert row["as_of"] == first["as_of"]
        texts.append(row["history"])
    old = "".join(texts)
    assert "并发新增历史项" not in old and "内容超出单页上限" in old and "已完成" in old
    for i in range(10):
        assert old.count(f"既有输入 {i}\n") == 1 and old.count(f"既有答复 {i}\n") == 1
    refreshed = row = manage(pet, "history_refresh")
    assert row["as_of"] > first["as_of"]
    seen = row["history"]
    while row["history_next"]:
        row = manage(pet, "history_next")
        seen += row["history"]
    assert seen.count("并发新增历史项") == 1
    entered, release = Event(), Event()
    request = QuickChat.conversation

    async def delay_history(chat, method, fields):
        result = await request(chat, method, fields)
        if method == "conversation_manage_history":
            entered.set()
            assert release.wait(10)
        return result

    with patch.object(QuickChat, "conversation", delay_history):
        control(pet, "conversation_manager", conversation_manager="history_refresh")
        try:
            assert entered.wait(6)
            choose(pet, scope["character_id"])
        finally:
            release.set()
        fresh = manage(pet, "open")
        assert fresh["scope"]["character_id"] == scope["character_id"]
        assert not fresh["history_open"] and not fresh["history"]
    assert control(pet, "inspect")["draft"] == "归档保留的快捷草稿"
    assert control(pet, "inspect")["scope"] == scope
    assert len(endpoint.requests) == count + 3
    assert db_count(core) == 0
    return dict(title_composition=True, rename_same_hash=True, archive_restore_same_binding=True, list_page_size=16,
                preview_old_as_of=first["as_of"], preview_new_as_of=refreshed["as_of"], provider_requests=3)


def recover(opts, endpoint, renderer):
    core = opts.core
    original_conversation = QuickChat.conversation
    original_handle = QuickChat.handle
    lost = {}
    attempted = Event()

    async def faults(chat, method, item):
        result = await original_conversation(chat, method, item)
        if method == "conversation_create_receipted" and "management" not in lost:
            lost["management"] = result
            return {"error": "unavailable"}
        if method == "chat_prepare_create" and "quick" not in lost:
            lost["quick"] = result
            return {"error": "unavailable"}
        return result

    async def fail_binding(chat, method, item):
        if method == "chat_bind" and item.get("conversation_id") == lost.get("quick", {}).get("receipt", {}).get("conversation_id"):
            attempted.set()
            return {"error": "unavailable"}
        return await original_handle(chat, method, item)

    first = opts.output / "first"
    first.mkdir()
    with native(opts, core, first, synthetic=True, endpoint=endpoint, renderer_state=renderer) as pet:
        card = create_source(pet, core)
        target = dict(owner_id=card["owner_id"], character_id=card["character_id"])
        manage(pet, "open")
        with patch.object(QuickChat, "conversation", faults), patch.object(QuickChat, "handle", fail_binding):
            assert manage(pet, "create", double=True)["pending"]
            original = lost["management"]["receipt"]["conversation_id"]
            child(core, dict(target, conversation_id=original), "rename", expected_metadata_revision=1,
                  expected_permission_version=1, title="由另一客户端命名")
            child(core, dict(target, conversation_id=original), "archive", expected_version=1, expected_permission_version=1)
            control(pet, "create")
            inspect(pet, lambda r: not r["busy"] and r["create_title"] == "继续新建")
            control(pet, "create")
            assert attempted.wait(5)
            assert not inspect(pet, lambda r: not r["busy"])["scope"]
        entered, release = Event(), Event()

        async def delay_create(chat, method, fields):
            result = await original_conversation(chat, method, fields)
            if method == "chat_prepare_create":
                entered.set()
                assert release.wait(8)
            return result

        with patch.object(QuickChat, "conversation", delay_create):
            control(pet, "create")
            try:
                assert entered.wait(5)
                control(pet, "close")
            finally:
                release.set()
            assert not open_chat(pet)["scope"]
            entered.clear()
            release.clear()
            profile(pet, "new")
            control(pet, "create")
            try:
                assert entered.wait(5)
                peer_name = "切换后的角色"
                assert not save_fields(pet, dict(display_name=peer_name, description="", language="zh"))["visible"]
            finally:
                release.set()
            peer = inspect(pet, lambda row: not row["busy"] and row["character"] == peer_name)
            assert not peer["scope"]
        assert len(ipc(core, "conversation_list", character_id=target["character_id"])["items"]) == 2
        quick = lost["quick"]["receipt"]["conversation_id"]
        child(core, dict(target, conversation_id=quick), "archive", expected_version=1, expected_permission_version=1)

    second = opts.output / "second"
    second.mkdir()
    with native(opts, core, second, synthetic=True, endpoint=endpoint, renderer_state=renderer) as pet:
        # Core and Renderer restart with the same isolated stores.
        choose(pet, target["character_id"])
        opened = manage(pet, "open")
        assert not opened["pending"] and opened["selected"]["conversation_id"] == original, opened
        assert opened["selected"]["title"] == "由另一客户端命名" and opened["selected"]["state"] == "archived"
        assert not control(pet, "inspect")["scope"]
        active = manage(pet, "state")["selected"]

        async def drop_archive(chat, method, fields):
            result = await original_conversation(chat, method, fields)
            if method == "conversation_archive_receipted":
                lost["archive"] = result
                return {"error": "unavailable"}
            return result

        with patch.object(QuickChat, "conversation", drop_archive):
            manage(pet, "state")
            pending = manage(pet, "confirm")
            assert pending["pending"]
        archived = lost["archive"]["current"]
        assert archived["version"] == active["version"] + 1
        child(core, dict(target, conversation_id=original), "restore", expected_permission_version=1,
              expected_version=archived["version"])
        child(core, dict(target, conversation_id=original), "rename", expected_permission_version=1,
              expected_metadata_revision=archived["metadata_revision"], title="恢复后的当前标题")
        current = manage(pet, "recover")["selected"]
        assert current["state"] == "active" and current["title"] == "恢复后的当前标题"
        assert current["version"] == active["version"] + 2
        assert control(pet, "inspect")["create_title"] == "继续新建"
        control(pet, "create")
        inspect(pet, lambda r: not r["busy"] and "原会话已创建" in r["notice"])
        row = manage(pet)
        assert row["selected"]["conversation_id"] == quick and row["selected"]["state"] == "archived"
        assert manage(pet, "state")["selected"]["conversation_id"] == quick
        control(pet, "create")
        bound = inspect(pet, lambda r: r["send_enabled"] and not r["busy"])["scope"]
        assert bound["conversation_id"] == lost["quick"]["receipt"]["conversation_id"]
        assert len(ipc(core, "conversation_list", character_id=target["character_id"])["items"]) == 2
    assert not endpoint.requests and not db_count(core)
    return dict(management_recovered=original, quick_recovered=bound["conversation_id"], persisted_conversations=2)


def route_snapshot(core):
    route = read_route(core)
    return route.grant, route.revision, db_count(core, route.grant)


def lifecycle(opts, pet, endpoint, categories):
    core = opts.core
    card, scope = start(pet, core)
    original = scope["conversation_id"]
    target = dict(owner_id=card["owner_id"], character_id=card["character_id"])
    assert bind(pet, original) == scope
    if categories == COMBINED_CATEGORIES:
        prepare_fields(pet, endpoint, scope)
        asyncio.run(approved_memory(core, scope, "one-workday", "我的工作日是周一"))
    else:
        chat_turn(pet, endpoint, scope, "归档前已有完整历史")
    old_page = ipc(core, "conversation_history", **scope)
    old_permission = ipc(core, "character_get", character_id=scope["character_id"])["permission_version"]
    before = route_snapshot(core)
    initial_requests = len(endpoint.requests)
    managed = manage(pet, "open")
    assert managed["selected"]["conversation_id"] == original
    assert title(pet, SECRET_TITLE)["selected"]["title"] == SECRET_TITLE
    assert len(endpoint.requests) == initial_requests and route_snapshot(core) == before

    for restore in (False, True):
        text = f"待撤销流式 {restore}"
        gate = endpoint.hold(text)
        try:
            send_from_field(pet, text)
            running = inspect(pet, lambda r: r["cancel_enabled"] and r["history"].count("回复　") >
                              sum(item["kind"] == "assistant" for item in old_page["items"]))
            op = running["operation"]
            portrait, ack = visual(pet, op, "speaking")
            assert portrait["command_id"] == ack["command_id"]
            ipc(core, "submit", **scope, operation=f"queued-{restore}", text=f"同会话排队 {restore}")
            prior = route_snapshot(core)
            archived = archive(pet)["selected"]
            if restore:
                restored = manage(pet, "state")["selected"]
                assert restored["version"] == archived["version"] + 1
            assert route_snapshot(core) == prior
            asyncio.run(state(core, scope, op, "failed"))
            assert ipc(core, "get", **scope, operation=f"queued-{restore}")["turn_state"] == "cancelled"
            assert ipc(core, "get", **scope, operation=op)["response"] is None
        finally:
            gate.set()
        if not restore:
            inspect(pet, lambda r: not r["send_enabled"] and "已归档" in r["status"])
            assert manage(pet, "state")["selected"]["conversation_id"] == original
        inspect(pet, lambda r: r["send_enabled"] and not r["operation"])

    archived = archive(pet)["selected"]
    current_history = ipc(core, "conversation_history", **scope)
    assert current_history["items"][:len(old_page["items"])] == old_page["items"]
    assert all(r["operation"] not in {"queued-False", "queued-True"} for r in current_history["items"] if r["kind"] == "assistant")
    assert ipc(core, "character_get", character_id=scope["character_id"])["permission_version"] == old_permission
    quota = route_snapshot(core)
    received = len(endpoint.requests)
    replacement = manage(pet, "create")["selected"]
    assert replacement["conversation_id"] != original
    assert control(pet, "inspect")["scope"] == scope
    empty = bind(pet, replacement["conversation_id"])
    assert length_at(core, empty) == 0
    assert route_snapshot(core) == quota and received == len(endpoint.requests)
    if categories == COMBINED_CATEGORIES:
        turn = record(core, pet, empty, "我的工作日是哪天？写观察记录时你会怎么开始？", opts.output / "witness.json",
                      persona=[dict(field="habit", **MANUAL), GROWTH], version=3,
                      memory_items=[dict(type="fact", content="工作日：周一")], endpoint=endpoint)
        memory_ui = basis(pet, turn, "本回合上下文纳入的记忆")
        assert "工作日：周一" in memory_ui
        save(opts.output / "memory-basis.json", {"basis": memory_ui})
        assert SECRET_TITLE not in json.dumps(endpoint.requests, ensure_ascii=False)
    assert len(endpoint.requests) == received + int(categories == COMBINED_CATEGORIES)
    return dict(original=original, archived_version=archived["version"], replacement=empty["conversation_id"],
                route_admissions=route_snapshot(core)[-1], provider_requests=len(endpoint.requests),
                original_history_items=len(old_page["items"]), retained_permission=old_permission)


def unknown(opts, endpoint, renderer):
    core = opts.core
    first = opts.output / "first"
    first.mkdir()
    with native(opts, core, first, endpoint=endpoint, categories=COMBINED_CATEGORIES, renderer_state=renderer) as pet:
        card, scope = start(pet, core)
        bind(pet, scope["conversation_id"])
        gate = endpoint.hold("Unknown 保持原回合身份")
        try:
            send_from_field(pet, "Unknown 保持原回合身份")
            running = inspect(pet, lambda r: r["cancel_enabled"] and "回复　" in r["history"])
            operation = running["operation"]
            before = ipc(core, "get", **scope, operation=operation)
            assert before["attempt"]
            owned = ipc(core, "status")["dsh_pid"]
            os.kill(owned, signal.SIGKILL)
            asyncio.run(gone(owned))
            unknown = asyncio.run(state(core, scope, operation, "unknown"))
            archive(pet)
            assert manage(pet, "state")["selected"]["version"] == 3
            assert len(endpoint.requests) == db_count(core) == 1
        finally:
            gate.set()
    second = opts.output / "second"
    second.mkdir()
    with native(opts, core, second, endpoint=endpoint, categories=COMBINED_CATEGORIES, renderer_state=renderer) as pet:
        inspect(pet, lambda r: r["send_enabled"] and "回复结果未知" in r["history"])
        current = ipc(core, "get", **scope, operation=operation)
        identifiers = ("id", "turn_id", "session", "message", "attempt", "turn")
        assert all(before[k] == unknown[k] == current[k] for k in identifiers)
        assert current["turn_state"] == "unknown" and current["response"] is None
        assert manage(pet, "open")["scope"]["character_id"] == card["character_id"]
        assert "结果未知" in manage(pet, "history")["history"]
        assert len(endpoint.requests) == db_count(core) == 1
    return dict(unknown_preserved=True, provider_requests=1, admissions=1)


def unsupported(opts, endpoint, renderer):
    old = opts.old_host.resolve()
    tested = subprocess.check_output(["git", "-C", old, "rev-parse", "HEAD"], text=True).strip()
    env = {**os.environ, "PYTHONPATH": str(old)}
    command = [sys.executable, "-B", "-m", "aetheria_m0", "--state", opts.core, "start", "--adapter", "dsh",
               "--node", shutil.which("node"), "--dsh", opts.dsh.resolve(), "--provider-port", str(endpoint.server_port)]
    with subprocess.Popen(command, cwd=old, env=env) as host, ExitStack() as stack:
        try:
            status = asyncio.run(ready(opts.core))
            owner = ipc(opts.core, "owner")
            assert status["schema"] == 11 and "conversation_manager" not in owner
            synthetic_art(stack)
            args = pet_parser().parse_args(["--state", str(renderer), "--core-state", str(opts.core)])
            args.probe = True
            binary = native_build(args, opts.output / "build")
            with session(args, binary, Catalog(renderer / "assets"), opts.output / "native.jsonl") as pet:
                open_chat(pet)
                card = create_source(pet, opts.core)
                assert not control(pet, "inspect")["conversation_capability"]
                assert not manage(pet, "open")["visible"]
                assert "升级本机 Core" in control(pet, "inspect")["notice"]
                control(pet, "create")
                assert not control(pet, "inspect")["scope"]
                assert not ipc(opts.core, "conversation_list", character_id=card["character_id"])["items"]
                pet.quit()
        finally:
            host.terminate()
            assert host.wait(timeout=20) == 0
    for key in ("core_pid", "dsh_pid", "host_pid"):
        asyncio.run(gone(status[key]))
    assert not endpoint.requests and not db_count(opts.core)
    return dict(unsupported_capability=True, old_core_schema=status["schema"], old_core_sha=tested, provider_requests=0)


def run(opts):
    os.umask(0o077)
    opts.output.mkdir()
    opts.core.mkdir()
    renderer = opts.output / "renderer"
    renderer.mkdir()
    save(opts.output / "summary.json", dict(provenance(), status="started"))
    categories = {"a7": BASE_CATEGORIES, "a9": MEMORY_CATEGORIES, "a12": COMBINED_CATEGORIES}.get(opts.mode)
    with provider() as endpoint:
        endpoint.responder = lambda text, archive: "流式合成答复"
        if opts.mode == "recovery":
            result = recover(opts, endpoint, renderer)
        elif opts.mode == "unknown":
            result = unknown(opts, endpoint, renderer)
        elif opts.mode == "unsupported":
            result = unsupported(opts, endpoint, renderer)
        else:
            history = seeded_history(opts.core) if opts.mode == "functional" else None
            with native(opts, opts.core, opts.output, synthetic=not categories, endpoint=endpoint, categories=categories,
                        renderer_state=renderer) as pet:
                result = functional(opts, pet, endpoint, history) if history else lifecycle(opts, pet, endpoint, categories)
        assert not endpoint.discovery_requests
    save(opts.output / "summary.json", dict(provenance(), **result, external_requests=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["functional", "recovery", "a7", "a9", "a12", "unknown", "unsupported"], required=True)
    for name in ("output", "core", "dsh"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--old-host", type=Path)
    args = parser.parse_args()
    if args.mode == "unsupported" and not args.old_host:
        parser.error("unsupported mode requires --old-host pointing to the A14 checkout")
    run(args)
