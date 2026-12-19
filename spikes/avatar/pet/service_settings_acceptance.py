"""A14 native settings and visible residency with an unconfigured live Host."""
import argparse
import asyncio
from datetime import datetime, timedelta
import json
from contextlib import contextmanager
import os
from pathlib import Path
from threading import Event
import time
from uuid import uuid4
from unittest.mock import patch

from evidence import FULL_RESIDENCY_SECONDS
from aetheria_m0.live import BASE_CATEGORIES
from character_lifecycle_acceptance import create_source
from context_preview_acceptance import basis, save
from context_preview_residency import audit, visible
from live_persona_acceptance import MANUAL, ROLE, edit, native
from live_persona_trial import record
from persona_review_acceptance import chat_turn, new_conversation
from quick_chat import QuickChat
from quick_chat_acceptance import control, inspect, ipc, send_from_field
from workshop_acceptance import provenance
from workshop_residency import Recording
from m0.tests.integration import gone
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory

REF = "AETHERIA_A14_FIXTURE_KEY"


def settings(pet, action="inspect", **fields):
    row = control(pet, "service", service=action, **fields)["service"]
    end = time.monotonic() + 35
    while row["busy"]:
        assert time.monotonic() < end, row
        row = control(pet, "service", service="inspect")["service"]
    return row


@contextmanager
def traffic():
    counts = dict(total=0, active=0, peak=0)
    original = QuickChat.service
    async def counted(chat, key, item):
        counts["total"] += 1
        counts["active"] += 1
        counts["peak"] = max(counts["peak"], counts["active"])
        try:
            return await original(chat, key, item)
        finally:
            counts["active"] -= 1
    with patch.object(QuickChat, "service", counted):
        yield counts


def apply(pet, endpoint, *, memory=False, persona=False, calls=3, ref=REF, failed=None, model="a14-fixture"):
    fields = dict(service="本机文字服务", endpoint=f"http://127.0.0.1:{endpoint.server_port}",
                  model=model, credential_ref=ref, max_calls=calls, max_output_tokens=180,
                  memory=memory, persona=persona)
    count = len(endpoint.requests)
    settings(pet, "fill", fields=fields)
    assert "已保存" in settings(pet, "save")["notice"]
    checked = settings(pet, "review")
    review = checked["checked"]["review"]
    if model == "deepseek-flash":
        assert "自然流式（只读）" in checked["review_text"] and checked["apply_enabled"]
    assert review["messages_url"] == fields["endpoint"] + "/v1/messages"
    assert ("approved_character_memory" in review["data_categories"]) == memory
    assert ("approved_character_persona" in review["data_categories"]) == persona
    assert review["credential_available"] == (ref == REF)
    applied = settings(pet, "apply")
    status = applied["status"]
    assert status["state"] == (failed or "ready"), applied
    assert status["applied"]["grant"] == review["grant"] and status["revision"] != checked["status"]["revision"]
    assert len(endpoint.requests) == count and not endpoint.discovery_requests
    return applied


def measured(opts, out, pet, core, endpoint, scope, counts):
    opened = settings(pet, "open")
    window = pet.window("restore", "restored")
    save(out/"visibility.json", dict(window=window, settings=opened))
    assert visible(window) and opened["visible"]
    chat_turn(pet, endpoint, scope, "常驻赋图核对", out)
    baseline = counts.copy()
    links = []
    with (out/"resources.jsonl").open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = time.monotonic()
        rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"], settings_window=opened["window"])
        while True:
            rec.sample(pet, core)
            w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
            current = settings(pet)
            assert current["visible"] and current["window"] == opened["window"] and counts == baseline
            assert visible(w) and w["window_number"] == window["window_number"]
            links.append(dict(wall_ms=w["wall_ms"], window_seq=w["seq"], renderer_pid=pet.process.pid,
                              window_number=w["window_number"], settings_window=current["window"], **counts))
            remaining = rec.started + opts.seconds - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(30, remaining))
        rec.log("measurement_end", elapsed_s=time.monotonic()-rec.started)
    save(out/"settings-samples.json", links)
    return dict(settings_peak=counts["peak"], idle_settings_requests=counts["total"]-baseline["total"])


def receipts_and_stream(out, pet, core, endpoint, scope):
    current = settings(pet, "refresh")["status"]
    owner = {k:current[k] for k in ("owner_id", "host_id")}
    original = QuickChat.service
    lost = []
    async def drop_once(chat, key, fields):
        reply = await original(chat, key, fields)
        if key == "service_apply" and not lost:
            lost.append(fields.copy())
            return {"error":"unavailable"}
        return reply

    settings(pet, "review")
    with patch.object(QuickChat, "service", drop_once):
        pending = settings(pet, "apply")
    assert pending["pending"]["fields"] == lost[0]
    def wait_receipt(key):
        deadline = time.monotonic()+30
        while True:
            r = ipc(core, "service_receipt", **owner, request_key=key)
            if r["state"] != "applying":
                return r
            assert time.monotonic() < deadline
            time.sleep(.1)
    enabled = wait_receipt(lost[0]["request_key"])
    assert enabled["state"] == "applied"
    status = ipc(core, "service_status", **owner)
    off = ipc(core, "service_disable", **owner, request_key=uuid4().hex, expected_revision=status["revision"])
    assert wait_receipt(off["request_key"])["state"] == "applied"
    settings(pet,"close")
    recovered = settings(pet,"open")
    assert not recovered["pending"] and "已应用" in recovered["notice"] and recovered["status"]["state"] == "disabled"
    assert not ipc(core,"status")["dsh_pid"]
    # External edit after offline review retains the user's input on conflict.
    settings(pet,"review")
    path = core/"live-route.json"
    path.write_bytes(path.read_bytes()+b" ")
    conflict = settings(pet,"apply")
    assert "草稿已保留" in conflict["notice"] and conflict["status"]["state"] == "configuration_changed"
    assert conflict["draft"] == recovered["draft"]
    apply(pet,endpoint)
    before = ipc(core,"status")
    control(pet,"traceStream")
    hold = endpoint.hold("等待停用")
    entered, release = Event(), Event()
    original_snapshot = QuickChat.handle
    async def delay(chat, method, fields):
        reply = await original_snapshot(chat, method, fields)
        if method == "chat_snapshot" and (reply.get("stream") or {}).get("prefix") and not entered.is_set():
            entered.set()
            release.wait(14)
        return reply
    try:
        send_from_field(pet,"等待停用")
        prefix = pet.wait(lambda r:r["kind"] == "chat_prefix_probe")
        with patch.object(QuickChat,"handle",delay):
            assert entered.wait(4)
            queued = ipc(core,"submit",**scope,operation=uuid4().hex,text="旧队列")
            disabled = settings(pet,"disable")
            assert disabled["status"]["state"] == "disabled"
            release.set()
            pet.wait(lambda r:r["kind"] == "chat_prefix_retired")
    finally:
        release.set()
        hold.set()
    settled = inspect(pet,lambda r:not r["operation"] and "已取消回复" in r["history"])
    assert prefix["visible_text"] not in settled["history"]
    assert len(endpoint.requests) == 1 and not endpoint.requested["旧队列"]
    for op in (queued["id"],prefix["operation"]):
        row = ipc(core,"get",**scope,operation=op)
        assert row["turn_state"] == "cancelled" and not row["response"]
    after = ipc(core,"status")
    assert after["core_restarts"] == before["core_restarts"] == 0 and before["core_pid"] == after["core_pid"]
    asyncio.run(gone(before["dsh_pid"]))
    again = apply(pet,endpoint)
    assert again["status"]["applied"]["used_calls"] == 2 and len(endpoint.requests) == 1
    save(out/"interleavings.json",dict(receipt=enabled, replay=recovered, drift=conflict,
                                       prefix=prefix, settled=settled, resumed=again))
    return dict(lost_replayed=True, retired_prefix=True, cancelled_admissions=2)


def run(opts):
    out, core = opts.output, opts.core
    out.mkdir(mode=0o700)
    core.mkdir(mode=0o700)
    with provider() as a, provider() as b, traffic() as counts:
        for endpoint in (a, b):
            endpoint.responder = lambda text, archive: "合成回执 已完成"
        snapshots = []
        with native(opts, core, out, endpoint=a, host_credentials={REF:a.key}) as pet:
            assert REF not in os.environ and not control(pet, "inspect")["scope"]
            opened = settings(pet, "open")
            assert opened["status"]["state"] == "unconfigured" and opened["draft"]["data_categories"] == BASE_CATEGORIES
            assert settings(pet, "open")["window"] == opened["window"]
            daily = opts.mode == "natural" and os.getenv("AETHERIA_DEV_CONTINUOUS") == "1"
            receipt = apply(pet, a, memory=daily, calls=12 if daily and os.getenv("AETHERIA_MEMORY_ONNX_DIR") else 4 if daily else 3, model="deepseek-flash" if opts.mode == "natural" else "a14-fixture")
            save(out/"first-settings.json", receipt)
            create_source(pet, core)
            scope = new_conversation(pet)
            if opts.mode == "natural":
                route = receipt["status"]["applied"]
                assert route["reply_schema"] == "natural_chat_v1"
                prompt = "你叫什么？"
                prefix = "我叫" + ROLE + "。"
                a.responder = lambda *_: prefix + " 很高兴见到你。"
                gate = a.hold(prompt)
                try:
                    send_from_field(pet, prompt)
                    partial = inspect(pet, lambda r: r["operation"] and "回复　" + prefix in r["history"])
                    assert "很高兴见到你" not in partial["history"]
                    assert ipc(core, "get", operation=partial["operation"], **scope)["turn_state"] == "running"
                finally:
                    gate.set()
                final = inspect(pet, lambda r: not r["operation"] and "很高兴见到你。" in r["history"])
                assert final["history"].count(prefix) == 1 and a.requested[prompt] == 1
                assert a.archives[prompt]["identity"]["display_name"] == ROLE
                assert "grounding" not in a.archives[prompt]
                a.responder = lambda *_: "紧张很正常。 要不要一起试试开头？"
                send_from_field(pet, "帮我记住下周汇报我好紧张")
                receipt = inspect(pet, lambda r: not r["operation"] and "记忆 · 未保存" in r["history"])
                assert "回复　紧张很正常。 要不要一起试试开头？" in receipt["history"]
                assert receipt["history"].count("记忆 · 未保存") == 1
                send_from_field(pet, "记住这次教训！")
                final = inspect(pet, lambda r: not r["operation"] and r["history"].count("试试开头") == 2)
                assert final["history"].count("记忆 · 未保存") == 1
                assert "记忆 · 未保存" not in str(a.archives["记住这次教训！"])
                result = dict(protocol=route["reply_schema"], prefix_visible_while_running=True, separate_receipt=True)
                if daily:
                    from continuous_acceptance import manager, choose, memory, settled, back
                    settings(pet, "close")
                    manager(pet)
                    choose(pet, "local", "本机来源登记：已开启")
                    consent = choose(pet, "daily_review", "开启日常自动保存")
                    assert "不限次数" in consent["cognition_state"] and "单独撤销" in consent["cognition_state"]
                    memory(pet, "cognition_confirm")
                    settled(pet, lambda r: "已开启日常自动保存" in r["cognition_state"])
                    back(pet)
                    from m0.tests.daily_memory_integration import plan
                    text = "我明天打算去旅游。"
                    a.responder = lambda _, archive: "去哪里呀？" if archive else json.dumps(plan(text, "去旅游"))
                    day = (datetime.now() + timedelta(days=1)).strftime("%m/%d")
                    send_from_field(pet, text)
                    line = f"已自动保存　{text}（{day}）"
                    inspect(pet, lambda r: line + "　查看　撤回" in r["history"])
                    memory(pet, "receipt", label="查看")
                    row = settled(pet, lambda r: "〔自动〕" in r["summary"])
                    assert row["items"] == ["〔自动〕" + text] and text in row["evidence"]
                    memory(pet, "recall")
                    settled(pet, lambda r: r["use_preview"])
                    memory(pet, "recall")
                    settled(pet, lambda r: "已撤销" in r["notice"])
                    inspect(pet, lambda r: line + " · 已撤销文字聊天用途" in r["history"])
                    memory(pet, "close")
                    memory(pet, "receipt", label="撤回")
                    settled(pet, lambda r: "已在本机停止使用" in r["notice"] and not r["items"])
                    inspect(pet, lambda r: line not in r["history"] and text in r["history"])
                    result.update(receipt_links=True, version_revoked=True, source_retained=True)
                    manager(pet)
                    choose(pet, "revoke", "尚未授权")
                    back(pet)
                    result.update(daily_consent_and_revoke=True)
                    manager(pet)
                    preview = choose(pet, "batch_review", "开启批次提取")
                    assert "45 秒" in preview["cognition_state"] and "逐项审核" in preview["cognition_state"]
                    memory(pet, "cognition_confirm")
                    settled(pet, lambda r: "已授权同角色跨会话批次提取" in r["cognition_state"])
                    choose(pet, "revoke", "尚未授权")
                    back(pet)
                    result.update(batch_consent_and_revoke=True)
                    if os.getenv("AETHERIA_MEMORY_ONNX_DIR"):
                        manager(pet)
                        choose(pet, "policy", "记忆与文字聊天")
                        memory(pet, "cognition_confirm")
                        settled(pet, lambda r: "确认此角色" in r["cognition_sheet"])
                        memory(pet, "cognition_confirm")
                        settled(pet, lambda r: "偏好习惯" in r["cognition_state"] and "0/60" in r["cognition_state"])
                        back(pet)
                        habit = dict(source=1, stance="like", basis="explicit", actor="owner",
                                     phase="in_progress", action="喜欢", object="口琴", content="我喜欢口琴")
                        outing = dict(source=1, stance="event", basis="explicit", actor="owner",
                                      phase="planned", action="去", object="外滩", content="我明天去外滩", time_quote="明天")

                        def four(first, items):
                            a.responder = lambda _, archive: "好啊。" if archive else json.dumps(
                                dict(schema="memory_batch_v1", items=items), ensure_ascii=False)
                            for msg in (first, "呜哇", "嘿嘿", "哇塞"):
                                send_from_field(pet, msg)
                                inspect(pet, lambda r: not r["operation"] and msg in r["history"])

                        four("我喜欢口琴，明天去外滩。", [habit, outing])
                        pair = inspect(pet, lambda r: "已自动保存　我明天去外滩" in r["history"])
                        assert pair["history"].count("查看　撤回") == 2
                        four("我现在不喜欢口琴了", [dict(habit, stance="dislike", content="我现在不喜欢口琴了")])
                        inspect(pet, lambda r: "确认更新　忽略" in r["history"])
                        memory(pet, "receipt", label="确认更新")
                        updated = inspect(pet, lambda r: "确认更新　忽略" not in r["history"])
                        if "我喜欢口琴，明天去外滩。" not in updated["history"]:
                            control(pet, "older")
                            updated = inspect(pet, lambda r: "我喜欢口琴，明天去外滩。" in r["history"])
                        assert "已自动保存　我喜欢口琴" not in updated["history"]
                        assert "已自动保存　我明天去外滩" in updated["history"]
                        memory(pet, "receipt", label="撤回")
                        settled(pet, lambda r: "已在本机停止使用" in r["notice"])
                        inspect(pet, lambda r: "已自动保存　我明天去外滩" not in r["history"])
                        result.update(policy_receipts=True, conflict_confirmed=True, sibling_withdrawn=True)
            elif opts.mode == "resident":
                result = measured(opts, out, pet, core, a, scope, counts)
            elif opts.mode == "races":
                result = receipts_and_stream(out,pet,core,a,scope)
            else:
                edit(pet, MANUAL)
                asyncio.run(approved_memory(core, scope, "owner-work", "我的工作日是周一"))
                for name, mem, persona, receiver in (("a7",False,False,a),("a9",True,False,b),
                        ("persona",False,True,b),("both",True,True,b),("return",False,False,a)):
                    opened = apply(pet, receiver, memory=mem, persona=persona)
                    snapshot = opened["status"]["applied"]
                    assert snapshot["used_calls"] == {"a7":1,"return":2}.get(name, 0)
                    scope = new_conversation(pet)
                    turn = record(core, pet, scope, "我的工作日是哪一天？"+name, out/(name+".json"),
                                  persona=[dict(field="habit", **MANUAL)] if persona else [],
                                  version=2 if persona else None,
                                  memory_items=[dict(type="fact",content="工作日：周一")] if mem else [], endpoint=receiver)
                    memory_basis = basis(pet, turn, "本回合上下文纳入的记忆" if mem else "本回合未启用角色记忆")
                    assert snapshot["endpoint"] in memory_basis
                    snapshots.append(dict(scope=scope, turn=turn, settings=snapshot, memory_basis=memory_basis))
                    for old in snapshots:
                        item = ipc(core, "turn_persona_context", **old["scope"], operation=old["turn"]["operation"],
                                   turn_id=old["turn"]["turn_id"])
                        assert item["route"]["grant"] == old["settings"]["grant"]
                disabled = settings(pet, "disable")
                assert disabled["status"]["state"] == "disabled" and disabled["draft"]["service"] == "本机文字服务"
                settings(pet,"close")
                assert settings(pet,"open")["draft"] == disabled["draft"]
                apply(pet,a,ref="AETHERIA_ABSENT_KEY",failed="credential_missing")
                shadow = core/"live-runtime"/snapshots[0]["settings"]["grant"]/"dsh"/".credentials.yaml"
                shadow.write_text(f"version: 1\nrefs:\n  {REF}: shadow-fixture\n")
                shadow.chmod(0o600)
                mismatch = apply(pet,a,failed="credential_source_mismatch")
                shadow.unlink()
                exhausted = apply(pet,a)
                assert exhausted["status"]["applied"]["remaining_calls"] == 0 and not exhausted["status"]["can_send"]
                result = dict(matrix=snapshots, source_mismatch=mismatch["status"]["state"])
            result["requests"] = [len(a.requests),len(b.requests)]
            assert not a.discovery_requests and not b.discovery_requests
    if opts.mode == "resident" and opts.seconds >= FULL_RESIDENCY_SECONDS:
        result.update(audit(out))
    save(out/"summary.json", dict(provenance(), **result, external_requests=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["resident","functional","races","natural"], required=True)
    parser.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    for key in ("core","output","dsh"):
        parser.add_argument("--"+key,type=Path,required=True)
    os.umask(0o077)
    run(parser.parse_args())
