"""AVA-A13 native lifecycle controls, synthetic data and a single visible residency."""
import argparse
import asyncio
import json
from threading import Event
from contextlib import contextmanager
import os
from pathlib import Path
import time
from unittest.mock import patch

from evidence import FULL_RESIDENCY_SECONDS
from character_editor_acceptance import profile, save_fields, selected, settled
from context_preview_acceptance import save
from context_preview_residency import audit, visible
from live_persona_acceptance import MANUAL, ROLE, native, prepare_fields
from live_persona_trial import GROWTH, db_count, record
from aetheria_m0.live import COMBINED_CATEGORIES, MEMORY_CATEGORIES, read_route
from m0.tests.social_integration import approved_memory
from context_preview_acceptance import basis
from persona_review_acceptance import action, item, new_conversation, probe
from memory_acceptance import act, memory
from m0.tests.provider import provider
from m0.tests.identity_integration import state
from persona_review_acceptance import chat_turn
from quick_chat import QuickChat
from quick_chat_acceptance import control, inspect, ipc, send_from_field
from workshop_acceptance import provenance
from workshop_residency import Recording


def manager(pet, action="inspect", **fields):
    row = control(pet, "manager", manager=action, **fields)["manager"]
    deadline = time.monotonic() + 12
    while row["busy"]:
        assert time.monotonic() < deadline, row
        row = control(pet, "manager", manager="inspect")["manager"]
    return row


def create_source(pet, core):
    profile(pet, "new")
    assert not save_fields(pet, dict(display_name=ROLE, description="虚构的观察记录伙伴", language="zh"))["visible"]
    card, = ipc(core, "character_list")["items"]
    selected(pet, card["character_id"])
    return card


@contextmanager
def count_requests():
    counts = dict(total=0, active=0, peak=0)
    original = QuickChat.lifecycle

    async def counted(chat, key, item):
        counts["total"] += 1
        counts["active"] += 1
        counts["peak"] = max(counts["peak"], counts["active"])
        try:
            return await original(chat, key, item)
        finally:
            counts["active"] -= 1

    with patch.object(QuickChat, "lifecycle", counted):
        yield counts


def resident(opts, out, core, endpoint):
    core.mkdir(mode=0o700)
    with count_requests() as counts, native(opts, core, out, synthetic=True, endpoint=endpoint) as pet:
        create_source(pet, core)
        control(pet, "create")
        scope = inspect(pet, lambda r: r["send_enabled"])["scope"]
        opened = manager(pet, "open")
        assert opened["visible"] and opened["selected"]["character_id"] == scope["character_id"]
        preflight = pet.window("restore", "restored")
        save(out/"visibility.json", dict(window=preflight, manager=opened))
        assert visible(preflight), "owned pet window is occluded or off Space before measurement"
        chat_turn(pet, endpoint, scope, "常驻赋图核对", out)
        window = pet.window()
        assert visible(window) and window["window_number"] == preflight["window_number"]
        initial = counts.copy()
        assert initial == dict(total=1, active=0, peak=1)
        links = []
        with (out/"resources.jsonl").open("x") as stream:
            rec = Recording(opts, stream)
            rec.started = time.monotonic()
            rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"],
                    manager_window=opened["window"])
            while True:
                rec.sample(pet, core)
                w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
                assert visible(w) and w["window_number"] == window["window_number"]
                current = manager(pet)
                assert current == opened and counts == initial
                links.append(dict(wall_ms=w["wall_ms"],window_seq=w["seq"],renderer_pid=pet.process.pid,
                                  window_number=w["window_number"],on_space=w["on_space"],occluded=w["occluded"],
                                  visible=w["visible"],manager_window=current["window"],manager_reads=counts["total"]))
                remaining = rec.started + opts.seconds - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(30, remaining))
            rec.log("measurement_end", elapsed_s=time.monotonic()-rec.started, manager_counts=counts)
        save(out/"manager-samples.json",links)
    report = audit(out) if opts.seconds >= FULL_RESIDENCY_SECONDS else {}
    samples = [r for r in map(json.loads, (out/"resources.jsonl").read_text().splitlines()) if r["kind"] == "sample"]
    cache = {(r["cached_images"],r["expression_images"]) for r in samples}
    assert len(cache) == 1
    report["image_cache"], report["expression_cache"] = cache.pop()
    return dict(**report, idle_manager_requests=0, manager_reads=counts["total"], manager_peak=counts["peak"])


def select_manager(pet, character, state=0):
    row = manager(pet, "filter", index=state)
    while True:
        for i, label in enumerate(row["items"]):
            if label.endswith(character):
                result = manager(pet, "select", index=i)
                assert result["selected"]["character_id"] == character
                return result
        assert row["next"], (character,row)
        row = manager(pet, "next")


def select_chat(pet, character):
    control(pet, "character", id=character)
    selected(pet, character)


def functional(opts, out, core, endpoint):
    core.mkdir(mode=0o700)
    renderer = out/"renderer-state"
    renderer.mkdir(mode=0o700)
    def stage(name, **kw):
        folder = out/name
        folder.mkdir()
        return native(opts,core,folder,renderer_state=renderer,endpoint=endpoint,**kw)

    with stage("prepare", synthetic=True) as pet:
        assert not control(pet,"inspect")["scope"]
        opened = manager(pet,"open")
        assert not opened["selected"] and not opened["items"]
        assert manager(pet,"open")["window"] == opened["window"]
        card = create_source(pet,core)
        char = card["character_id"]
        target = dict(character_id=char)
        manager(pet,"refresh")
        manager(pet,"state")
        assert "保留" in manager(pet)["detail"]
        manager(pet,"confirm")
        assert not manager(pet,"filter",index=0)["items"]
        select_manager(pet,char,1)
        manager(pet,"state")
        manager(pet,"confirm")
        assert not control(pet,"inspect")["scope"]
        select_chat(pet,char)
        scope = new_conversation(pet)
        prepare_fields(pet, endpoint, scope)
        asyncio.run(approved_memory(core,scope,"owner-fact","我的工作日是周一"))
        for change in (dict(action="lock",field_id="habit",locked=True),dict(action="pause",paused=True)):
            ipc(core,"persona_control",**target,request_key=change["action"],
                change=dict(expected_persona_version=3,**change))
        archived_conv = ipc(core,"conversation_create",**target)["conversation_id"]
        ipc(core,"conversation_archive",**target,conversation_id=archived_conv)
        select_manager(pet,char)
        manager(pet,"copy")
        manager(pet,"compose")
        manager(pet,"name",name=ROLE)
        manager(pet,"close")
        assert manager(pet,"open")["name"] == ROLE
        ipc(core,"character_edit",**target,expected_version=3,profile=dict(model_ref="model-a",outfit_ref="outfit-a"))
        conflict = manager(pet,"confirm")
        assert "冲突" in conflict["notice"] and conflict["name"] == ROLE
        manager(pet,"confirm")
        assert "v4" in manager(pet)["detail"]
        original = QuickChat.lifecycle
        async def lose(chat,key,item):
            answer = await original(chat,key,item)
            return {"error":"unavailable"} if key == "manage_copy" and "receipt" in answer else answer
        with patch.object(QuickChat,"lifecycle",lose):
            assert manager(pet,"double")["pending"]
        cards = ipc(core,"character_list")["items"]
        clone, = [r for r in cards if r["character_id"] != char]
        cid = clone["character_id"]
        assert len(cards) == 2 and clone["display_name"] == ROLE
        assert all(clone[k] == card[k] for k in ("display_name","description","language"))
        assert clone["actor_id"] != card["actor_id"] and clone["version"] == clone["permission_version"] == 1
        assert clone["model_ref"] is None and clone["outfit_ref"] is None
        assert ipc(core,"conversation_list",character_id=cid)["items"] == []
        persona = ipc(core,"persona_get",character_id=cid)
        assert persona["version"] == 1 and not persona["fields"] and not persona["paused"]
        assert control(pet,"inspect")["scope"] == scope
        ipc(core,"character_edit",character_id=cid,expected_version=1,profile={"description":"另一客户端已更新"})
        ipc(core,"character_archive",character_id=cid,expected_version=2)
        saved_history = ipc(core,"conversation_history",**scope)["items"]
    with stage("replay",synthetic=True) as pet:
        replay = manager(pet,"open")
        assert replay["selected"]["character_id"] == cid and replay["selected"]["state"] == "archived"
        assert replay["selected"]["description"] == "另一客户端已更新" and replay["selected"]["version"] == 3
        assert len(ipc(core,"character_list")["items"]) == 2 and control(pet,"inspect")["scope"] == scope
        for _ in range(17):
            ipc(core,"character_create",profile=dict(display_name=ROLE))
        page = manager(pet,"filter",index=0)
        assert len(set(page["items"])) == 16 and page["next"]
        tail = manager(pet,"next")
        assert len(tail["items"]) == 2 and not tail["next"] and set(page["items"]).isdisjoint(tail["items"])
        assert manager(pet,"filter",index=1)["selected"]["character_id"] == cid
        assert len(manager(pet,"filter",index=0)["items"]) == 16
    before_config = None
    for phase, categories in (("combined",COMBINED_CATEGORIES),("a9",MEMORY_CATEGORIES)):
        with stage(phase,categories=categories) as pet:
            select_chat(pet,char)
            initial = new_conversation(pet)
            if phase == "combined":
                record(core,pet,initial,"我的工作日是哪一天？",out/"before.json",endpoint=endpoint,
                       persona=[dict(field="habit",**MANUAL),GROWTH],version=3,
                       memory_items=[dict(type="fact",content="工作日：周一")])
                before_config = (core/"live-route.json").read_bytes()
                grant = read_route(core).grant
                used = db_count(core,grant)
                before = len(endpoint.requests)
                control(pet,"input",text="原会话草稿")
                manager(pet,"open")
                select_manager(pet,char)
                manager(pet,"state")
                stale = manager(pet,"confirm")
                assert stale["selected"]["character_id"] == char and stale["selected"]["state"] == "archived"
                chat = inspect(pet,lambda r: not r["send_enabled"] and "归档" in r["status"])
                assert chat["scope"] == initial and chat["draft"] == "原会话草稿" and "我的工作日" in chat["history"]
                manager(pet,"state")
                current = manager(pet,"confirm")["selected"]
                assert current["character_id"] == char and current["state"] == "active" and current["version"] == 6
                assert before_config == (core/"live-route.json").read_bytes()
                assert used == db_count(core,grant) and before == len(endpoint.requests)
                assert ipc(core,"conversation_status",**target,conversation_id=archived_conv)["state"] == "archived"
                assert ipc(core,"conversation_history",**scope)["items"] == saved_history
                select_chat(pet,char)
                control(pet,"conversation",title=f"会话 {ipc(core,'conversation_status',**scope)['number']}")
                control(pet,"bind")
                inspect(pet,lambda r: r["scope"] == scope and r["send_enabled"])
            fresh = new_conversation(pet)
            prompt = "我的工作日是哪一天？恢复后" + phase
            turn = record(core,pet,fresh,prompt,out/(phase+".json"),endpoint=endpoint,
                          persona=[dict(field="habit",**MANUAL)] if phase=="combined" else [],
                          version=3 if phase=="combined" else None)
            ui = basis(pet,turn,"未纳入记忆")
            save(out/(phase+"-memory.json"),dict(native_memory_basis=ui))
            assert not json.loads((out/(phase+".json")).read_text())["manifest"]["memory_versions"]
    return dict(source=char,copy=cid,scope=scope,original_history_entries=len(saved_history),
                lifecycle_http_delta=0, recovered_copy_version=3, restored_permission=5,
                local_requests=len(endpoint.requests))


def stream(opts, out, core, endpoint):
    core.mkdir(mode=0o700)
    original = QuickChat.handle
    capture, entered, release = Event(), Event(), Event()
    async def delayed(chat, key, body):
        reply = await original(chat,key,body)
        if key == "chat_snapshot" and capture.is_set() and reply.get("stream",{}).get("prefix"):
            capture.clear()
            entered.set()
            assert release.wait(8)
        return reply

    with patch.object(QuickChat,"handle",delayed), native(opts,core,out,synthetic=True,endpoint=endpoint) as pet:
        card = create_source(pet,core)
        scope = new_conversation(pet)
        peer = ipc(core,"character_create",profile=dict(display_name=ROLE))
        other = ipc(core,"conversation_create",character_id=peer["character_id"])
        peer_scope = {k:other[k] for k in scope}
        manager(pet,"open")
        select_manager(pet,card["character_id"])
        manager(pet,"state")
        control(pet,"traceStream")
        endpoint.responder = lambda text, archive: "撤回增量 迟到终态"
        held = endpoint.hold("归档前")
        try:
            send_from_field(pet,"归档前")
            showing = inspect(pet,lambda r: "回复　撤回增量" in r["history"])
            op = showing["operation"]
            ipc(core,"submit",**scope,operation="withdrawn",text="待撤销")
            ipc(core,"submit",**peer_scope,operation="other",text="其他角色")
            capture.set()
            assert entered.wait(4)
            result = manager(pet,"confirm")
            assert result["selected"]["state"] == "archived"
        finally:
            release.set()
            held.set()
        after = inspect(pet,lambda r: "归档" in r["status"] and not r["send_enabled"])
        assert after["scope"] == scope and "撤回增量" not in after["history"]
        retired = pet.wait(lambda r: r["kind"] == "chat_prefix_retired")
        manager(pet,"state")
        assert manager(pet,"confirm")["selected"]["state"] == "active"
        assert ipc(core,"get",**scope,operation="withdrawn")["turn_state"] == "cancelled"
        assert asyncio.run(state(core,scope,op,"failed"))["response"] is None
        assert asyncio.run(state(core,peer_scope,"other","completed"))["response"] == "撤回增量 迟到终态"
        assert not any(r["kind"]=="assistant" for r in ipc(core,"conversation_history",**scope)["items"])
        assert dict(endpoint.requested) == {"归档前":1,"其他角色":1}
        save(out/"stream.json",dict(rendered=showing,archived=after,retired=retired,requests=dict(endpoint.requested)))
    return dict(lifecycle_http_delta=0, withdrawn=1, peer_completed=1, stale_assistants=0)


def windows(opts, out, core, endpoint):
    core.mkdir(mode=0o700)
    with native(opts,core,out,synthetic=True,endpoint=endpoint) as pet:
        card = create_source(pet,core)
        char = card["character_id"]
        scope = new_conversation(pet)
        manager(pet,"open")
        none = manager(pet,"select",index=-1)
        assert not none["selected"] and not none["copy_enabled"]
        manager(pet,"select",index=0)
        manager(pet,"copy")
        manager(pet,"compose")
        manager(pet,"name",name="键盘副本")
        clone = manager(pet,"return")["selected"]
        assert clone["character_id"] != char and clone["display_name"] == "键盘副本"
        select_chat(pet,char)
        asyncio.run(approved_memory(core,scope,"owner","我的工作日是周一"))
        act(pet,"open")
        assert act(pet,"active")["target"]
        memory(pet,"draft",text="待核对记忆")
        action(pet,"open")
        item(pet,"习惯")
        action(pet,"fill",value="待核对人格",scene="记录时")
        fetched_memory, fetched_persona, release = Event(), Event(), Event()
        original_memory, original_persona = QuickChat.memory, QuickChat.persona
        async def delay_memory(chat,key,body):
            answer = await original_memory(chat,key,body)
            if key == "memory_search" and not fetched_memory.is_set():
                assert answer["items"]
                fetched_memory.set()
                assert release.wait(8)
            return answer
        async def delay_persona(chat,key,body):
            answer = await original_persona(chat,key,body)
            if key == "persona_get" and not fetched_persona.is_set():
                assert answer["version"] == 1
                fetched_persona.set()
                assert release.wait(8)
            return answer
        with patch.object(QuickChat,"memory",delay_memory), patch.object(QuickChat,"persona",delay_persona):
            try:
                memory(pet,"refresh")
                probe(pet,"refresh")
                assert fetched_memory.wait(2) and fetched_persona.wait(2)
                ipc(core,"character_archive",character_id=char,expected_version=1)
                inspect(pet,lambda r: "归档" in r["status"] and not r["send_enabled"])
            finally:
                release.set()
        retired = memory(pet)
        assert not any(retired[k] for k in ("draft","items","evidence"))
        assert not probe(pet)["visible"]
        ipc(core,"character_restore",character_id=char,expected_version=2)
        control(pet,"retry")
        selected(pet,char)
        action(pet,"open")
        assert item(pet,"习惯")["value"] == "待核对人格"
        select_chat(pet,clone["character_id"])
        action(pet,"open")
        assert item(pet,"习惯")["value"] == ""
        assert control(pet,"inspect")["scope"] == scope
        opened = manager(pet,"open")
        time.sleep(20)
        assert manager(pet) == opened
        save(out/"retired.json",dict(memory_after=retired, manager_idle_seconds=20, manager_calls=opened["calls"]))
    return dict(memory_and_persona_late_reads=2, idle_manager_requests=0)


def races(opts, out, core, endpoint):
    core.mkdir(mode=0o700)
    original = QuickChat.handle
    faults = set()
    entered, released = Event(), Event()
    calls = []
    async def intercept(chat, key, body):
        if key == "profile_edit" and "unsent" in faults:
            faults.remove("unsent")
            calls.append(dict(body))
            return {"error":"unavailable"}
        answer = await original(chat,key,body)
        if key in ("profile_edit","manage_archive"):
            calls.append(dict(body))
            if key in faults and answer.get("receipt"):
                faults.remove(key)
                return {"error":"unavailable"}
        if key == "profile_get" and "late-read" in faults:
            faults.remove("late-read")
            entered.set()
            assert released.wait(10)
        return answer
    with patch.object(QuickChat,"handle",intercept), native(opts,core,out,synthetic=True,endpoint=endpoint) as pet:
        card = create_source(pet,core)
        char = card["character_id"]
        target = dict(character_id=char)
        scope = new_conversation(pet)
        manager(pet,"open")
        manager(pet,"state")
        faults.add("manage_archive")
        lost = manager(pet,"double")
        assert lost["pending"]
        ipc(core,"character_restore_receipted",**target,owner_id=card["owner_id"],expected_version=2,request_key="remote")
        replay = manager(pet,"confirm")
        assert replay["selected"]["state"] == "active" and replay["selected"]["version"] == 3
        assert calls[-1] == calls[-2]
        assert control(pet,"inspect")["scope"] == scope
        profile(pet,"edit")
        assert settled(pet)["version"] == 3
        fields = dict(display_name=ROLE,description="已提交草稿",language="zh")
        faults.add("profile_edit")
        assert save_fields(pet,fields)["pending"]
        ipc(core,"character_archive",**target,expected_version=4)
        inspect(pet,lambda r: "归档" in r["status"] and not r["send_enabled"])
        assert settled(pet)["pending"]
        profile(pet,"save")
        assert not settled(pet)["visible"] and calls[-1] == calls[-2]
        assert ipc(core,"character_get",**target)["version"] == 5
        ipc(core,"character_restore",**target,expected_version=5)
        control(pet,"retry")
        selected(pet,char)
        faults.add("late-read")
        profile(pet,"edit")
        assert entered.wait(3)
        try:
            ipc(core,"character_archive",**target,expected_version=6)
            inspect(pet,lambda r: "归档" in r["status"] and not r["send_enabled"])
        finally:
            released.set()
        retired = settled(pet)
        assert retired["archived"] and not retired["editable"]
        profile(pet,"close")
        ipc(core,"character_restore",**target,expected_version=7)
        control(pet,"retry")
        selected(pet,char)
        profile(pet,"edit")
        assert settled(pet)["version"] == 8
        faults.add("unsent")
        fields["description"] = "未提交草稿"
        assert save_fields(pet,fields)["pending"]
        ipc(core,"character_archive",**target,expected_version=8)
        inspect(pet,lambda r: "归档" in r["status"] and not r["send_enabled"])
        profile(pet,"save")
        denied = settled(pet)
        assert denied["pending"] and denied["archived"] and denied["fields"] == fields
        assert calls[-1] == calls[-2] and not faults
        assert ipc(core,"character_get",**target)["description"] == "已提交草稿"
        save(out/"interleavings.json",dict(archive_replay=replay,late_profile=retired,denied_edit=denied,requests=calls))
        assert len(endpoint.requests) == 0
    return dict(lifecycle_http_delta=0, lost_edit_replayed=True, uncommitted_archived_edit_retained=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["resident", "functional", "races", "stream", "windows"], required=True)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    opts = parser.parse_args()
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir(mode=0o700)
    with provider() as endpoint:
        endpoint.key = "synthetic-m0"
        endpoint.responder = lambda text, archive: "合成回执 已完成"
        result = {"resident":resident, "functional":functional, "races":races, "stream":stream, "windows":windows}[opts.mode](opts, out, opts.core, endpoint)
    save(out/"summary.json", dict(provenance(), **result, external_requests=0))


if __name__ == "__main__":
    main()
