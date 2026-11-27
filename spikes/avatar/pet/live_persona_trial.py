"""Verify prepared A12 fields at the native, durable and actual transport boundaries."""
import argparse
import asyncio
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.history import encode
from aetheria_m0.live import BASE_CATEGORIES, COMBINED_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES, read_route
from context_preview_acceptance import select_turn, user_turn
from live_memory_acceptance import ask_live, read_bound_manifest, witness_metadata
from live_persona_acceptance import MANUAL, PROMPTS, PUBLIC, ROLE, UPDATED, edit, native, persona_basis
from memory_acceptance import act, choose, control, inspect, ipc, memory, open_chat, send_from_field
from m0.tests.cognitive_integration import discarded
from m0.tests.identity_integration import expect_rejected
from m0.tests.integration import ready
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory
from quick_chat import QuickChat
from workshop_acceptance import provenance
from context_preview_acceptance import save

GROWTH = dict(field="expression_style", value="先给短结论", scene="解释复杂问题时")


def record(core, pet, scope, prompt, out, *, persona, version=None, memory_items=(), endpoint=None, manual_field="habit"):
    assert not ipc(core, "conversation_history", **scope)["items"]
    control(pet, "traceStream")
    turn, operation = ask_live(pet, core, scope, prompt)
    route = read_route(core)
    prefix = route.runtime_root(core)/"witness"/operation["session"]
    report = dict(operation=turn["operation"], turn=turn["turn_id"], scope=scope, route=operation["route"],
                  turn_state=operation["turn_state"], response=operation["response"],
                  visible_stream_renders=sum(r["kind"] == "chat_stream_rendered" and r.get("operation") == turn["operation"]
                                             for r in pet.runtime.recent()))
    if prefix.with_suffix(".request.json").exists():
        report["http"] = witness_metadata(prefix)
    save(out, report)
    assert operation["turn_state"] == "completed", report["turn_state"]
    payload = json.loads(prefix.with_suffix(".request.json").read_bytes())
    assert not payload.get("tools") and payload["model"] == route.public["model"]
    assert payload["max_tokens"] == route.public["max_output_tokens"]
    blocks = payload["messages"][0]["content"]
    assert blocks[1] == dict(type="text", text=prompt) and len(blocks) == 2
    archive = json.loads(blocks[0]["text"].split("AETHERIA_HISTORY_V1 ", 1)[1])
    assert archive["turns"] == []
    expected_keys = {"version", "identity", "turns"}
    if persona:
        expected_keys.add("persona")
        assert archive["persona"] == persona
    if memory_items:
        expected_keys.add("memory")
        assert archive["memory"] == list(memory_items)
    assert set(archive) == expected_keys
    assert archive["identity"] == dict(display_name=ROLE, description="虚构的观察记录伙伴", language="zh")
    if endpoint:
        assert archive == endpoint.archives[prompt] and payload == endpoint.requests[-1]
    manifest = read_bound_manifest(core, scope, turn)
    ui = persona_basis(pet, turn, "当时人格" if version else "本回合未启用角色人格")
    assert route.public["endpoint"] in ui and route.public["model"] in ui
    if version:
        assert manifest["composition_strategy"] == "live_persona_v1"
        assert manifest["route_grant"] == route.grant and manifest["persona_version"] == version
        for i, (value, ref, mapping) in enumerate(zip(persona, manifest["included_refs"].get("persona", ()),
                                                      manifest["outbound_mapping"]["persona"], strict=True)):
            assert ref["field_id"] == value["field"] and ref["slot"] == i and mapping["outbound_path"] == f"persona[{i}]"
            assert ref["content_sha256"] == mapping["content_sha256"] == sha256(encode(value)).hexdigest()
            assert value["value"] in ui and value["scene"] in ui and f"当时人格 v{version}" in ui
            if value["field"] != manual_field:
                assert ref["origin"] == "growth" and len(ref["evidence"]) == 2 and "人工接受成长" in ui
            else:
                assert ref["origin"] == "manual" and not ref["evidence"] and "手动" in ui
        if not route.memory_enabled:
            assert not manifest["memory_versions"] and "memory" not in manifest["blocks"]
    elif route.memory_enabled:
        assert manifest["composition_strategy"] == "live_memory_v1" and "persona_version" not in manifest
    else:
        assert manifest is None
    save(out, {**report, "received_archive": archive, "manifest": manifest, "native_basis": ui})
    return turn


def current_fields(core, char):
    row = ipc(core, "persona_get", character_id=char)
    return row["version"], row["fields"]


def scope_number(core, scope):
    return f"会话 {ipc(core, 'conversation_status', **scope)['number']}"


def db_count(core, grant=None):
    with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
        if grant:
            return db.execute("SELECT count(*) FROM live_admissions WHERE grant_id=?", (grant,)).fetchone()[0]
        return db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]


def stale_read(pet, core, turn, scope):
    entered, release = Event(), Event()
    original = QuickChat.memory_call

    def delayed(bridge, method, body):
        res = original(bridge, method, body)
        if method == "turn_persona_context":
            entered.set()
            assert release.wait(10)
        return res

    number = scope_number(core, scope)
    for change in ("close", "create"):
        entered.clear()
        release.clear()
        with patch.object(QuickChat, "memory_call", delayed):
            select_turn(pet, turn)
            seq = pet.runtime.recent()[-1]["seq"]
            control(pet, "persona_basis")
            try:
                assert entered.wait(3)
                control(pet, change)
            finally:
                release.set()
            retired = pet.wait(lambda r: r["kind"] == "persona_basis_retired", after=seq)
            assert retired["received"]
        if change == "close":
            open_chat(pet)
            assert choose(pet, ROLE, number)["scope"] == scope
            assert MANUAL["value"] in persona_basis(pet, turn, MANUAL["value"])
        else:
            assert inspect(pet, lambda r: r["send_enabled"] and not r["busy"] and r["scope"] != scope)["basis"] == ""


def matrix(opts, core, out, endpoint):
    grants, previous = [], []
    for name, cats in (("a7", BASE_CATEGORIES), ("a9", MEMORY_CATEGORIES), ("persona", PERSONA_CATEGORIES),
                       ("both", COMBINED_CATEGORIES)):
        folder = out/name
        folder.mkdir()
        with native(opts, core, folder, endpoint=endpoint, categories=cats) as pet:
            route = read_route(core)
            scope = choose(pet, ROLE)["scope"]
            if name == "a7":
                asyncio.run(approved_memory(core, scope, "owner-work", "我的工作日是周一"))
                scope = choose(pet, ROLE)["scope"]
            for old_scope, turn, old_grant, was_on in previous:
                evidence = ipc(core, "turn_persona_context", **old_scope, operation=turn["operation"], turn_id=turn["turn_id"])
                assert evidence["route"]["grant"] == old_grant and evidence["persona_enabled"] == was_on
                assert all(row == {"field": row["field"], "status": "unavailable"} for row in evidence["items"])
            enabled = inspect(pet, lambda r: "可发送" in r["mode"] or "已完成文字回合" in r["mode"])["mode"]
            assert ("角色记忆已启用" in enabled) == route.memory_enabled
            assert ("角色人格已启用" in enabled) == route.persona_enabled
            expected = [dict(field="habit", **MANUAL), GROWTH] if route.persona_enabled else []
            turn = record(core, pet, scope, "我的工作日是哪一天？" + name, folder/"witness.json",
                          persona=expected, version=3 if expected else None,
                          memory_items=[dict(type="fact", content="工作日：周一")] if route.memory_enabled else [],
                          endpoint=endpoint)
            if route.persona_enabled:
                stale_read(pet, core, turn, scope)
            if name == "both":
                old_scope, old_turn, _, _ = previous[-1]
                choose(pet, ROLE, scope_number(core, old_scope))
                old_ui = persona_basis(pet, old_turn, "当前无权查看")
                assert GROWTH["value"] not in old_ui and MANUAL["value"] not in old_ui and "消息 #" not in old_ui
                peer = ipc(core, "character_create", profile=dict(display_name=ROLE, description="虚构的观察记录伙伴"))["character_id"]
                control(pet, "retry")
                inspect(pet, lambda r: not r["busy"])
                control(pet, "character", id=peer)
                inspect(pet, lambda r: r["character_id"] == peer and not r["busy"])
                control(pet, "create")
                empty = inspect(pet, lambda r: r["scope"].get("character_id") == peer and r["send_enabled"])["scope"]
                empty_turn = record(core, pet, empty, "同名角色的空人格", folder/"empty.json",
                                    persona=[], version=1, endpoint=endpoint)
                assert "本回合未纳入人格字段" in persona_basis(pet, empty_turn, "本回合未纳入人格字段")
            previous.append((scope, turn, route.grant, route.persona_enabled))
            grants.append(route.grant)
    assert len(set(grants)) == 4
    return dict(grants=grants, external_requests=0, fixture_requests=len(endpoint.requests))


def race(opts, core, out, endpoint):
    combined = opts.mode == "prefix-forget"
    categories = COMBINED_CATEGORIES if combined else PERSONA_CATEGORIES
    with native(opts, core, out, endpoint=endpoint, categories=categories) as pet:
        scope = choose(pet, ROLE)["scope"]
        char = scope["character_id"]
        manual_field, growth, version = "habit", GROWTH, 3
        expected = [dict(field=manual_field, **MANUAL), growth]
        if not combined:
            # The observation vocabulary has one admissible expression-style assertion.
            # Use a shared activity with two distinct admissible values for a genuine A5 correction.
            mid = asyncio.run(approved_memory(core, scope, "walk", "我们完成了散步", count=2))
            manual_field = "expression_style"
            ipc(core, "persona_control", character_id=char, request_key="style", change=dict(
                action="edit", field_id=manual_field, value=MANUAL, expected_persona_version=3))
            candidate = ipc(core, "persona_evaluate", character_id=char, memory_id=mid, memory_version=1,
                            permission_version=1, expected_persona_version=4, allow=True)
            ipc(core, "persona_control", character_id=char, request_key="accept-walk", change=dict(
                action="accept", candidate_id=candidate["candidate_id"], expected_persona_version=4, expected_candidate_version=1))
            growth = dict(field="habit", value="愿意陪伴散步", scene="共同安排户外活动时")
            expected, version = [growth, dict(field=manual_field, **MANUAL)], 5
            scope = choose(pet, ROLE)["scope"]
        first = record(core, pet, scope, PROMPTS[0], out/"before.json",
                       persona=expected, version=version, endpoint=endpoint, manual_field=manual_field)
        prompt = "按本回合依据写一句话"
        endpoint.responder = lambda text, archive: "旧字段增量 迟到终态"
        held = endpoint.hold(prompt)
        entered, release = Event(), Event()
        old = QuickChat.handle

        async def hold_prefix(chat, method, body):
            result = await old(chat, method, body)
            if method == "chat_snapshot" and (result.get("stream", {}).get("prefix") or {}).get("text") and not entered.is_set():
                entered.set()
                await asyncio.to_thread(release.wait, 12)
            return result

        try:
            send_from_field(pet, prompt)
            row = inspect(pet, lambda r: r["history"].endswith("回复　旧字段增量"))
            turn = user_turn(core, scope, prompt)
            assert row["operation"] == turn["operation"]
            act(pet, "open")
            active = act(pet, "active")
            if not combined and active["target"] != mid:
                memory(pet, "keyword", text="共同完成")
                active = act(pet, "search")
            assert active["version"] == 1 and (combined or active["target"] == mid)
            with patch.object(QuickChat, "handle", hold_prefix):
                assert entered.wait(4)
                try:
                    if combined:
                        assert "已在本机停止使用" in act(pet, "forget")["notice"]
                    else:
                        memory(pet, "draft", text="共同完成：读书计划")
                        assert act(pet, "save")["version"] == 2
                    bound = {k: turn[k] for k in ("operation", "turn_id")}
                    assert ipc(core, "stream_prefix", **scope, **bound)["prefix"] is None
                finally:
                    release.set()
        finally:
            release.set()
            held.set()
        memory(pet, "close")
        asyncio.run(discarded(core, scope, turn["operation"], "persona_evidence_invalidated"))
        inspect(pet, lambda r: not r["operation"] and "旧字段增量" not in r["history"] and "迟到终态" not in r["history"])
        ui = persona_basis(pet, first, "来源已失效")
        assert MANUAL["value"] in ui and growth["value"] not in ui and "消息 #" not in ui
        assert current_fields(core, char) == (version, {manual_field: MANUAL})
        save(out/"after.json", dict(native_basis=ui, original_turn=first, invalidated_turn=turn))
    return dict(external_requests=0, fixture_requests=len(endpoint.requests))


def trial(opts, core, out, endpoint):
    route = read_route(core)
    expected_config = dict(PUBLIC)
    if endpoint:
        expected_config.update(endpoint=f"http://127.0.0.1:{endpoint.server_port}", service="A12 rehearsal",
                               credential_ref="AETHERIA_TRIAL_KEY")
    try:
        if route.public != {**expected_config, "mode": "local_fixture" if endpoint else "live"}:
            raise ValueError("trial requires the exact approved recipient, persona-only grant and 3 × 256 budget")
        if not route.enabled:
            raise ValueError("grant or credential unavailable")
        assert db_count(core) == 0
        with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
            character, = db.execute("SELECT id FROM characters WHERE state='active'").fetchall()
            char = character[0]
        for stage in (1, 2):
            folder = out/f"stage-{stage}"
            folder.mkdir()
            with native(opts, core, folder) as pet:
                if stage == 1:
                    scope = choose(pet, ROLE)["scope"]
                    assert scope["character_id"] == char
                    assert current_fields(core, char) == (3, dict(habit=MANUAL, expression_style={k:GROWTH[k] for k in MANUAL}))
                    first = record(core, pet, scope, PROMPTS[0], folder/"one.json",
                                   persona=[dict(field="habit", **MANUAL), GROWTH], version=3, endpoint=endpoint)
                    number = scope_number(core, scope)
                    edit(pet, UPDATED)
                    assert MANUAL["value"] in persona_basis(pet, first, MANUAL["value"])
                    second_scope = choose(pet, ROLE)["scope"]
                    assert second_scope != scope
                    record(core, pet, second_scope, PROMPTS[1], folder/"two.json",
                           persona=[dict(field="habit", **UPDATED), GROWTH], version=4, endpoint=endpoint)
                    act(pet, "open")
                    detail = act(pet, "active")
                    assert detail["version"] == 1 and detail["target"]
                    assert "已在本机停止使用" in act(pet, "forget")["notice"]
                    memory(pet, "close")
                else:
                    assert db_count(core, route.grant) == 2
                    assert choose(pet, ROLE, number)["scope"] == scope
                    ui = persona_basis(pet, first, "来源已失效")
                    assert MANUAL["value"] in ui and GROWTH["value"] not in ui
                    scope3 = choose(pet, ROLE)["scope"]
                    assert scope3 not in (scope, second_scope)
                    assert current_fields(core, char) == (4, dict(habit=UPDATED))
                    record(core, pet, scope3, PROMPTS[2], folder/"three.json",
                           persona=[dict(field="habit", **UPDATED)], version=4, endpoint=endpoint)
                    asyncio.run(ready(core))
                    asyncio.run(expect_rejected(core, "live_budget_exhausted", "submit", **scope3,
                                                operation="budget-four", text="额度检查"))
        assert db_count(core, route.grant) == 3
        if endpoint:
            assert len(endpoint.requests) == 3
    finally:
        path = core/"live-route.json"
        cfg = json.loads(path.read_bytes())
        cfg["enabled"] = False
        tmp = path.with_suffix(".disabled")
        save(tmp, cfg)
        tmp.replace(path)
    return dict(grant=route.grant, admissions=3, status_after=read_route(core).state, external_requests=0 if endpoint else 3)


def main(opts):
    os.umask(0o077)
    core, out = opts.core.resolve(), opts.output.resolve()
    out.mkdir(mode=0o700)
    with ExitStack() as stack:
        endpoint = None
        if opts.mode != "trial":
            endpoint = stack.enter_context(provider())
            endpoint.responder = lambda text, archive: "合成回执 已完成"
            endpoint.key = uuid4().hex
        if opts.mode == "rehearsal":
            cfg = {**PUBLIC, "endpoint": f"http://127.0.0.1:{endpoint.server_port}", "service": "A12 rehearsal",
                   "credential_ref": "AETHERIA_TRIAL_KEY", "enabled": False, "approved_scope": ""}
            save(core/"live-route.json", cfg)
            cfg.update(enabled=True, approved_scope=read_route(core).grant)
            save(core/"live-route.json", cfg)
            stack.enter_context(patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}))
        if opts.mode == "matrix":
            result = matrix(opts, core, out, endpoint)
        elif opts.mode in ("prefix-correct", "prefix-forget"):
            result = race(opts, core, out, endpoint)
        else:
            result = trial(opts, core, out, endpoint)
    save(out/"summary.json", dict(provenance(), status="passed", mode=opts.mode, **result))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode", required=True, choices=("matrix", "prefix-correct", "prefix-forget", "rehearsal", "trial"))
    cli.add_argument("--core", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--dsh", required=True, type=Path)
    main(cli.parse_args())
