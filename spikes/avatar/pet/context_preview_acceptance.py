"""Exercise the AppKit turn selector against a private Host, real DSH and loopback Provider."""

import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import sqlite3
import tempfile
from threading import Event
from unittest.mock import patch

from memory_acceptance import (
    act,
    choose,
    control,
    inspect,
    ipc,
    memory,
    open_chat,
    review,
    seed,
    send_from_field,
    source,
)
from quick_chat import QuickChat
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art
from m0.tests.cognitive_integration import discarded
from m0.tests.identity_integration import expect_rejected, history, state
from m0.tests.integration import gone, ready
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory


def save(file, value):
    file.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def user_turn(core, scope, text):
    (row,) = [r for r in asyncio.run(history(core, scope)) if r["kind"] == "user" and r["content"] == text]
    return {k: row[k] for k in ("seq", "operation", "turn_id")}


def select_turn(pet, turn):
    prefix = f"#{turn['seq']}　"
    page = control(pet, "inspect")
    moved = False
    while not any(t.startswith(prefix) for t in page["turns"]):
        if not page["focus"]:
            page = inspect(pet, lambda r: bool(r["focus"]))
        direction = "older" if turn["seq"] < page["focus"][0] else "newer"
        if not page[direction]:
            page = inspect(pet, lambda r: any(t.startswith(prefix) for t in r["turns"]))
            break
        control(pet, direction)
        page = inspect(pet, lambda r: r["page_reads"] > page["page_reads"])
        moved = True
    choices = page["turns"]
    (index,) = [i for i, title in enumerate(choices) if title.startswith(prefix)]
    row = control(pet, "turn", index=index)
    assert row["selected_turn"] == {k: turn[k] for k in ("operation", "turn_id")}
    if moved:
        control(pet, "latest")
        inspect(pet, lambda r: r["page_reads"] > row["page_reads"] and r["selected_turn"] == row["selected_turn"])


def basis(pet, turn, expected):
    select_turn(pet, turn)
    control(pet, "basis")
    return inspect(pet, lambda r: expected in r["basis"])["basis"]


def ask(pet, core, scope, text):
    send_from_field(pet, text)
    inspect(pet, lambda r: text in r["history"])
    turn = user_turn(core, scope, text)
    result = asyncio.run(state(core, scope, turn["operation"], "completed"))
    inspect(pet, lambda r: not r["operation"] and "回复　" + result["response"] in r["history"])
    return turn, result["response"]


def witness(out, label, pet, core, endpoint, scope, text, turn, expected, ui):
    # Read the persisted turn/session join independently of the new socket method.
    with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
        (saved,) = db.execute(
            """
            SELECT b.metadata FROM conversation_turns t JOIN context_builds b ON t.context_session=b.session
            JOIN conversation_contexts c ON c.session=b.session
            WHERE (t.operation,t.id,t.character_id,t.conversation_id)=(?,?,?,?)
              AND (t.owner_id,t.character_id,t.conversation_id)=(c.owner_id,c.character_id,c.conversation_id)
        """,
            (turn["operation"], turn["turn_id"], scope["character_id"], scope["conversation_id"]),
        ).fetchone()
    bound = json.loads(saved).get("cognitive_manifest")
    received = endpoint.archives[text]
    assert endpoint.requested[text] == 1 and text in endpoint.history[text]
    assert received["identity"]["character_id"] == scope["character_id"]
    assert received["identity"]["conversation_id"] == scope["conversation_id"]
    assert received.get("memory", []) == expected
    refs = [{k: v[k] for k in ("memory_id", "version")} for v in expected]
    assert (bound or {}).get("memory_versions", []) == refs
    if bound:
        assert {k: bound[k] for k in scope} == scope
    chosen = control(pet, "inspect")["selected_turn"]
    assert chosen == {k: turn[k] for k in ("operation", "turn_id")}
    info = ipc(core, "turn_memory_context", **scope, **chosen)
    assert [{k: i[k] for k in ("memory_id", "version")} for i in info["items"]] == refs
    save(
        out / (label + ".json"),
        dict(
            scope=scope,
            native_turn=chosen,
            display=ui,
            context=info,
            manifest=bound,
            provider_archive=received,
            provider_user_blocks=endpoint.history[text],
        ),
    )


def verify_negatives(core, scope, other):
    char = scope["character_id"]
    for text, action in (("我喜欢牛奶", None), ("我喜欢豆浆", "reject"), ("我同事喜欢红茶", "external")):
        sid = seed(core, scope, text)
        candidate = ipc(core, "memory_extract", character_id=char, source_event_id=sid, allow=True)[
            "candidate_id"
        ]
        if action == "reject":
            review(core, char, candidate, "reject")
        if action == "external":
            subject = ipc(core, "memory_external_create", character_id=char, label="同事")["subject_actor_id"]
            review(core, char, candidate, "edit", subject_actor_id=subject)
            review(core, char, candidate, "accept", version=2)
    asyncio.run(approved_memory(core, other, "peer-workday", "我的工作日是周五"))


def flow(pet, args, endpoint, out, peer):
    core = args.core_state
    open_chat(pet)
    first = choose(pet, "甲鱼", "会话 1")["scope"]
    verify_negatives(core, first, peer)
    text = "我的工作日是周一"
    original, _ = ask(pet, core, first, text)
    act(pet, "open")
    source(pet, text)
    act(pet, "accept")
    row = act(pet, "active")
    mid = row["target"]
    assert row["version"] == 1 and "工作日：周一" in row["summary"]
    memory(pet, "close")
    second = choose(pet, "甲鱼")["scope"]
    assert not asyncio.run(history(core, second))
    question = "cognitive:workday-1 我的工作日是哪天？"
    one, reply = ask(pet, core, second, question)
    assert "周一" not in question and not endpoint.archives[question]["turns"]
    assert reply == "preview 工作日：周一"
    ui = basis(pet, one, "工作日：周一")
    assert "事实 · v1" in ui and f"会话 1，消息 #{original['seq']}" in ui

    def expected(version, day):
        return [dict(memory_id=mid, type="fact", version=version, content="工作日：" + day)]

    witness(out, "accepted", pet, core, endpoint, second, question, one, expected(1, "周一"), ui)
    for wrong in (
        dict(second, owner_id="another"),
        first,
        peer,
        dict(second, character_id=peer["character_id"]),
    ):
        asyncio.run(
            expect_rejected(
                core,
                "not_found",
                "turn_memory_context",
                **wrong,
                operation=one["operation"],
                turn_id=one["turn_id"],
            )
        )
    asyncio.run(
        expect_rejected(
            core,
            "not_found",
            "turn_memory_context",
            **second,
            operation=one["operation"],
            turn_id=original["turn_id"],
        )
    )

    changing = "cognitive:correct-live 我的工作日是哪天？"
    gate = endpoint.hold(changing)
    try:
        send_from_field(pet, changing)
        inspect(pet, lambda r: r["history"].endswith("回复　preview"))
        stale = user_turn(core, second, changing)
        assert endpoint.archives[changing]["memory"] == expected(1, "周一")
        act(pet, "open")
        assert act(pet, "active")["target"] == mid
        memory(pet, "draft", text="工作日：周二")
        assert act(pet, "save")["version"] == 2
        memory(pet, "close")
    finally:
        gate.set()
    asyncio.run(discarded(core, second, stale["operation"], "memory_corrected"))
    inspect(pet, lambda r: "〔回复失败〕" in r["history"] and not r["history"].endswith("回复　preview"))
    save(
        out / "correction-inflight.json",
        dict(
            turn=stale, provider_archive=endpoint.archives[changing], history=asyncio.run(history(core, second))
        ),
    )
    old = basis(pet, one, "已更新")
    assert "当时 v1" in old and "周二" not in old
    query2 = "cognitive:workday-2 我的工作日是哪天？"
    two, reply = ask(pet, core, second, query2)
    ui = basis(pet, two, "工作日：周二")
    assert "事实 · v2" in ui and reply == "preview 工作日：周二"
    witness(out, "corrected", pet, core, endpoint, second, query2, two, expected(2, "周二"), ui)
    query3 = "cognitive:excluded 牛奶 豆浆 红茶 矿物"
    nohit, reply = ask(pet, core, second, query3)
    ui = basis(pet, nohit, "未纳入记忆")
    assert reply == "preview none"
    witness(out, "excluded", pet, core, endpoint, second, query3, nohit, [], ui)

    blocker = "cognitive:blocker 矿物"
    queued = "cognitive:queued 矿物"
    held = endpoint.hold(blocker)
    try:
        send_from_field(pet, blocker)
        inspect(pet, lambda r: r["history"].endswith("回复　preview"))
        send_from_field(pet, queued)
        inspect(pet, lambda r: queued in r["history"])
        waiting = user_turn(core, second, queued)
        assert "尚无已绑定" in basis(pet, waiting, "尚无已绑定")
        assert queued not in endpoint.archives
    finally:
        held.set()
    asyncio.run(state(core, second, waiting["operation"], "completed"))
    assert "未纳入记忆" in basis(pet, waiting, "未纳入记忆")

    pending = "cognitive:inflight 我的工作日是哪天？"
    gate = endpoint.hold(pending)
    try:
        send_from_field(pet, pending)
        live = inspect(pet, lambda r: r["cancel_enabled"] and r["history"].endswith("回复　preview"))
        turn = user_turn(core, second, pending)
        assert live["operation"] == turn["operation"]
        ui = basis(pet, turn, "工作日：周二")
        witness(out, "inflight", pet, core, endpoint, second, pending, turn, expected(2, "周二"), ui)
        act(pet, "open")
        assert act(pet, "active")["target"] == mid
        assert "已在本机停止使用" in act(pet, "forget")["notice"]
        memory(pet, "close")
    finally:
        gate.set()
    terminal = asyncio.run(discarded(core, second, turn["operation"], "memory_forgotten"))
    inspect(pet, lambda r: "〔回复失败〕" in r["history"] and not r["history"].endswith("回复　preview"))
    old = basis(pet, one, "已在本机停止使用")
    assert "当时 v1" in old and "周一" not in old and "来源" not in old
    query4 = "cognitive:forgotten 我的工作日是哪天？"
    after, reply = ask(pet, core, second, query4)
    ui = basis(pet, after, "未纳入记忆")
    assert reply == "preview none"
    witness(out, "forgotten", pet, core, endpoint, second, query4, after, [], ui)
    assert any(r["content"] == text for r in asyncio.run(history(core, first)))
    save(
        out / "invalidation.json",
        dict(operation=turn["operation"], terminal=terminal, history=asyncio.run(history(core, second))),
    )
    return second, one


def run(opts):
    os.umask(0o077)
    out = opts.output
    out.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial")
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a6-", dir="/tmp") as tmp, ExitStack() as stack:
        root = Path(tmp)
        args = parser().parse_args(
            [
                "--state",
                tmp,
                "--start-host",
                "dsh",
                "--core-state",
                tmp + "/core",
                "--cognitive-context-preview",
            ]
        )
        (root / "window.plist").write_bytes(
            plistlib.dumps({"top": True, "placement": {"width": 186, "x": 0.04, "y": 0.02}})
        )
        endpoint = stack.enter_context(provider())
        args.probe, args.node, args.dsh, args.provider_port = (
            True,
            shutil.which("node"),
            opts.dsh.resolve(),
            endpoint.server_port,
        )
        synthetic_art(stack)
        binary = build(args, out / "build")
        catalog = Catalog(root / "assets")
        core = args.core_state
        with owned_host(args):
            asyncio.run(ready(core))
            for name in ("甲鱼", "乙鱼"):
                char = ipc(core, "character_create", profile={"display_name": name})["character_id"]
                conv = ipc(core, "conversation_create", character_id=char)
            peer = {k: conv[k] for k in ("character_id", "conversation_id")}
            with session(args, binary, catalog, out / "native.jsonl") as pet:
                second, one = flow(pet, args, endpoint, out, peer)
                assert "本机认知预览" in control(pet, "inspect")["mode"]
                control(pet, "close")
                open_chat(pet)
                assert "当时 v1" in basis(pet, one, "已在本机停止使用")
                # Delay a real reply after it leaves Core; rebinding must invalidate its delivery.
                original = QuickChat.memory_call
                entered, release, rebound = Event(), Event(), Event()
                handle = QuickChat.handle

                async def mark_binding(bridge, key, item):
                    result = await handle(bridge, key, item)
                    if key == "chat_bind" and result.get("binding") == peer:
                        rebound.set()
                    return result

                def delay(bridge, method, item):
                    result = original(bridge, method, item)
                    if method == "turn_memory_context":
                        entered.set()
                        assert release.wait(4.8)
                    return result

                with (
                    patch.object(QuickChat, "memory_call", delay),
                    patch.object(QuickChat, "handle", mark_binding),
                ):
                    control(pet, "basis")
                    assert entered.wait(2)
                    try:
                        control(pet, "character", title="乙鱼")
                        inspect(pet, lambda r: not r["busy"] and r["character"] == "乙鱼")
                        control(pet, "bind")
                        assert rebound.wait(1)
                    finally:
                        release.set()
                    switched = inspect(pet, lambda r: r["send_enabled"] and r["scope"] == peer)
                    assert not switched["basis"]
                old = ipc(core, "status")
                os.kill(old["core_pid"], signal.SIGKILL)
                asyncio.run(ready(core, lambda r: r["core_pid"] != old["core_pid"]))
                for k in ("core_pid", "dsh_pid"):
                    asyncio.run(gone(old[k]))
                pet.quit()
            with session(args, binary, catalog, out / "recovery.jsonl") as pet:
                open_chat(pet)
                number = ipc(core, "conversation_status", **second)["number"]
                choose(pet, "甲鱼", f"会话 {number}")
                assert "当时 v1" in basis(pet, one, "已在本机停止使用")
                query = "cognitive:recovered 工作日？"
                turn, reply = ask(pet, core, second, query)
                assert reply == "preview none"
                witness(
                    out,
                    "recovered",
                    pet,
                    core,
                    endpoint,
                    second,
                    query,
                    turn,
                    [],
                    basis(pet, turn, "未纳入记忆"),
                )
                pet.quit()
        args.cognitive_context_preview = False
        with owned_host(args):
            asyncio.run(ready(core))
            # Connect with an opposite launcher option while leaving ownership with the outer fixture.
            args.start_host = None
            args.cognitive_context_preview = True
            with session(args, binary, catalog, out / "ordinary-native.jsonl") as pet:
                open_chat(pet)
                assert "普通模式" in inspect(pet, lambda r: r["send_enabled"])["mode"]
                assert "本机认知预览" in basis(pet, one, "已在本机停止使用")
                choose(pet, "乙鱼", f"会话 {conv['number']}")
                query = "cognitive:ordinary 我的工作日是哪天？"
                turn, reply = ask(pet, core, peer, query)
                ui = basis(pet, turn, "本回合使用普通模式")
                assert reply == "preview none" and ipc(core, "memory_search", character_id=char)["items"]
                witness(out, "ordinary", pet, core, endpoint, peer, query, turn, [], ui)
                pet.quit()
    meta.update(
        status="passed",
        witnesses=["accepted", "corrected", "excluded", "inflight", "forgotten", "recovered", "ordinary"],
    )
    save(out / "summary.json", meta)
    print(out / "summary.json", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    run(cli.parse_args())
