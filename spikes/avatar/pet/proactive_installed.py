"""Drive the installed non-instrumented app through LaunchServices and scoped AX."""
import argparse
import asyncio
from contextlib import ExitStack, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sqlite3
import time
from uuid import uuid4
from unittest.mock import patch
from m0.tests.live_integration import configure as configure_route

from aetheria_m0.live import MEMORY_CATEGORIES, PERSONA_CATEGORIES
from aetheria_m0.proactive_generation import INSTRUCTION
from aetheria_m0.store import Store
from credential_signing_acceptance import InstalledWindow, codesign
from history_window_acceptance import cash, save
from local_app_acceptance import until
from proactive_acceptance import ledger
from quick_chat_acceptance import ipc
from workshop_acceptance import domain_state, owned_host, parser
from m0.tests.integration import gone, ready
from m0.tests.provider import provider

SETTINGS = "主动陪伴 · 本机实验"
BUBBLE = "本机主动陪伴"
PACING_ORIGINAL = "节奏验收原会话"
PACING_PEER = "节奏验收对照会话"


def renderer_controls(app, bootstrap_pid, helper):
    renderer = app / "Contents/Helpers/AetheriaPet.app"

    def renderer_pid():
        def children(pid):
            proc = subprocess.run(["pgrep","-P",str(pid)], capture_output=True, text=True)
            return [int(p) for p in proc.stdout.split()]
        for launcher in children(bootstrap_pid):
            for pid in children(launcher):
                result = subprocess.run(["ps","-p",str(pid),"-o","comm="], capture_output=True, text=True)
                if result.stdout.strip() == str(renderer/"Contents/MacOS/AetheriaPet"):
                    return pid

    pid = until(renderer_pid, bool)

    def act(action, *fields):
        result = subprocess.run([helper,renderer,str(pid),action,*fields], capture_output=True, timeout=8)
        return ((json.loads(result.stdout) if result.stdout else True) if result.returncode == 0 else None)

    def press(action, *fields):
        try:
            result = until(lambda:act(action, *fields), bool)
            if action=="companion-choice":
                until(lambda:act("companion-selected",*fields),bool)
            return result
        except AssertionError:
            if fields and (action.startswith("companion-") or action.startswith("memory-")):
                save(helper.parent/"failed-control.json",dict(action=action,fields=fields,
                     window=act("companion-controls",fields[0])))
            raise

    return pid, act, press


def installed_bubble_pause(core, scope, sibling, peer, act, press, endpoint, model):
    def settings(target):
        return ipc(core, "proactive_status", **target._asdict())["settings"]

    def recent():
        return [event for event in ledger(core) if event["character_id"] == scope.character_id]

    peer_before = settings(peer)
    assert not settings(scope)["enabled"] and not endpoint.requests and cash(core) == [0, 0, 0]
    press("inspect")
    press("open-companion")
    press("companion-check", SETTINGS, "1")
    if model:
        press("companion-model", SETTINGS)
    press("companion-press", SETTINGS, "保存")
    press("companion-press", SETTINGS, "授权并启用" if model else "启用")
    enabled = until(lambda: settings(scope), lambda row: row["enabled"])
    assert enabled["content_mode"] == ("model" if model else "local")
    press("close-window", "快捷聊天")
    press("close-window", SETTINGS)

    rows = until(recent, lambda rows: any(row["status"] == "displayed" for row in rows), 55)
    displayed, = [row for row in rows if row["status"] == "displayed"]
    event_id = displayed["event_id"]
    before = len(endpoint.requests)
    assert before == int(model)
    window = until(lambda: act("companion-state", BUBBLE),
                   lambda row: row and displayed["message"] in row["labels"])
    assert not window["focused"] and json.loads(displayed["stages"]) == [
        "accepted", "started", "visual_committed", "completed"]
    press("companion-press", BUBBLE, "暂停此角色搭话 1 小时")
    notice = until(lambda: act("companion-state", BUBBLE),
                   lambda row: row and any("此角色已暂停搭话至 " in label for label in row["labels"]))
    assert not notice["focused"]
    target = dict(character_id=scope.character_id, conversation_id=scope.conversation_id,
                  surface_id=displayed["surface_id"], event_id=event_id)
    closed = until(lambda: ipc(core, "proactive_event", **target), lambda event: event["status"] == "closed")
    assert closed["outcome"] == "paused_hour" and closed["displayed_at"] == displayed["displayed_at"]
    paused = settings(scope)
    deadline = closed["settled_at"] + 3_600_000
    assert paused["paused_until"] == deadline and paused["version"] == enabled["version"] + 1
    assert settings(sibling) == paused and settings(peer) == peer_before
    assert paused["enabled"] and paused["grant_id"] == enabled["grant_id"]

    replay = ipc(core, "proactive_settle", **target, action="pause_hour", stages=[])
    assert replay == dict(event_id=event_id, status="closed", outcome="paused_hour", paused_until=deadline)
    assert closed["paused_until"] == deadline and settings(scope)["paused_until"] == deadline
    assert settings(scope)["version"] == paused["version"]
    until(lambda: act("companion-state", BUBBLE), lambda bubble: bubble is None)
    assert act("inspect") is None
    # Wait for the normal accelerated scheduler to evaluate a subsequent opportunity.
    rows = until(recent, lambda rows: any(row["outcome"] == "paused" and row["due_at"] > displayed["due_at"]
                                         for row in rows), 60)
    suppressed = [row for row in rows if row["due_at"] > displayed["due_at"]]
    assert all(row["status"] == "suppressed" and row["displayed_at"] is None for row in suppressed)
    assert not act("companion-state", BUBBLE)
    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        attempts = db.execute("SELECT event_id FROM proactive_attempts ORDER BY rowid").fetchall()
    assert attempts == ([(event_id,)] if model else [])
    assert len(endpoint.requests) == before and cash(core) == [0, 0, 0]

    # Check that the existing settings surface can see and explicitly resume this pause.
    press("open-companion")
    summary = until(lambda: act("companion-state", SETTINGS),
                    lambda row: row and any("已暂停至" in label for label in row["labels"]))
    press("companion-press", SETTINGS, "恢复搭话")
    resumed = until(lambda: settings(scope), lambda row: row["paused_until"] is None)
    assert resumed["version"] == paused["version"] + 1 and resumed["enabled"]
    assert settings(peer) == peer_before and len(endpoint.requests) == before
    return dict(displayed=displayed, bubble=window, notice=notice, receipt=closed, replay=replay, paused=paused,
                suppressed=suppressed, settings_window=summary, resumed=resumed,
                other_character=peer_before, sibling_conversation=sibling.conversation_id,
                proactive_attempts=len(attempts), proactive_loopback_posts=before,
                pause_additional_posts=len(endpoint.requests) - before, real_provider_http=0)


def discovery_counts(core, endpoint):
    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        sources = db.execute("SELECT count(*) FROM cognition_opportunities").fetchone()[0]
        attempts, sent = db.execute("SELECT count(*), count(sent_at) FROM continuous_attempts").fetchone()
        grants = db.execute("SELECT count(*) FROM continuous_grants").fetchone()[0]
        admissions = db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]
    return dict(sources=sources, discovery_attempts=attempts, discovery_sent=sent, grants=grants,
                chat_model_admissions=admissions, chat_loopback_posts=len(endpoint.requests))


def save_discovery_progress(out, core, endpoint, progress):
    # Runs after the isolated Host stops, including when a window assertion failed.
    save(out / "discovery-progress.json", {**progress, **discovery_counts(core, endpoint)})


def installed_discovery_status(core, scope, act, press, endpoint, progress):
    from aetheria_m0.memory_api import PROVIDERS

    memory = "角色记忆"
    observed = progress["states"]

    def click(label):
        press("companion-press", memory, label)

    def choose(label):
        press("companion-choice", memory, "持续认知操作", label)
        click("执行所选操作")

    def visible(*parts, alternatives=()):
        def texts():
            window = act("companion-state", memory)
            return "\n".join(window["labels"]) if window else ""
        return until(texts, lambda body: all(part in body for part in parts)
                     and (not alternatives or any(label in body for label in alternatives)))

    def check(stage, mode, state, state_label, provider, model, authorized=False):
        registration = {"closed": "已关闭", "local": "已开启", "paused": "已暂停"}[mode]
        where = "已授权接收方：" if authorized else "当前配置的接收方："
        display_name = {"dashscope": "阿里云百炼", "openai": "OpenAI"}[provider]
        url = PROVIDERS[provider][0]
        # A scheduler tick may have already retired the mismatched grant by
        # the time the user refreshes the window or we read the Core receipt.
        valid_states = {state, "not_authorized"} if state == "binding_changed" else {state}
        visible_states = {state_label, "尚未授权"} if state == "binding_changed" else {state_label}
        body = visible("本机来源登记：" + registration, where + display_name + " / " + model, url,
                       alternatives=["云端完整消息发现：" + label for label in visible_states])
        row = ipc(core, "cognition_status", **scope._asdict())
        info = row["full_message_api"]
        recipient = dict(provider=provider, model=model, messages_url=url)
        assert info["state"] in valid_states and info["configured_recipient"] == recipient, info
        assert info["authorized_recipient"] == (recipient if authorized else None), info
        assert ("已授权接收方：" in body) == authorized
        assert row["mode"] == mode and row["used"] == row["sent"] == 0
        assert not endpoint.requests
        observed[stage] = dict(status=info, mode=mode, labels=body)

    def grant_count():
        with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT count(*) FROM continuous_grants").fetchone()[0]

    press("inspect")
    press("press", memory)
    click("持续认知…")
    initial_model = "a34-status-openai"
    check("closed", "closed", "not_authorized", "尚未授权", "openai", initial_model)
    press("companion-selected", memory, "持续认知操作", "刷新状态")
    click("执行所选操作")
    check("refreshed", "closed", "not_authorized", "尚未授权", "openai", initial_model)
    choose("开启本机来源登记")
    check("sources", "local", "not_authorized", "尚未授权", "openai", initial_model)
    choose("核对云端完整消息授权…")
    visible("授权云端 API 发现待审记忆", initial_model, PROVIDERS["openai"][0])
    click("取消")
    click("持续认知…")
    check("cancelled", "local", "not_authorized", "尚未授权", "openai", initial_model)
    assert grant_count() == 0

    choose("核对后台模型授权…")
    click("授权未来新消息")
    check("legacy", "local", "legacy_only", "仅有原后台提取授权", "openai", initial_model)
    choose("核对云端完整消息授权…")
    click("授权未来新消息")
    check("authorized", "local", "authorized", "已授权", "openai", initial_model, authorized=True)
    choose("刷新状态")
    check("authorized_refresh", "local", "authorized", "已授权", "openai", initial_model, authorized=True)
    choose("暂停发现与提取")
    check("paused", "paused", "authorized", "已授权", "openai", initial_model, authorized=True)
    assert "当前不会发送" in observed["paused"]["labels"]
    choose("恢复本机来源登记")
    check("resumed", "local", "authorized", "已授权", "openai", initial_model, authorized=True)
    assert grant_count() == 2

    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        (old_grant_id, old_provider, old_model), = db.execute(
            "SELECT id, json_extract(binding,'$.provider'), json_extract(binding,'$.model') "
            "FROM continuous_grants WHERE enabled=1")
    assert (old_provider, old_model) == ("openai", initial_model)
    race = progress["recipient_switch"] = dict(old_grant_id=old_grant_id, confirmation_attempts=0)
    changed_model = "a34-status-dashscope"
    pending = core / "memory-api.new"
    save(pending, dict(provider="dashscope", model=changed_model))
    pending.replace(core / "memory-api.json")
    choose("刷新状态")
    check("changed", "local", "binding_changed", "接收方或凭据已变化", "dashscope", changed_model)
    assert initial_model not in observed["changed"]["labels"]
    choose("核对云端完整消息授权…")
    visible("授权云端 API 发现待审记忆", changed_model, PROVIDERS["dashscope"][0])
    # Wait on the real scheduler while the original review sheet stays open.
    # AX may be slower than the scheduler; record the ordering actually observed.
    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        def old_enabled():
            return db.execute("SELECT enabled FROM continuous_grants WHERE id=?", (old_grant_id,)).fetchone()[0]
        race["old_enabled_at_visible_review"] = old_enabled()
        race["old_enabled_before_confirm"] = until(old_enabled, lambda enabled: enabled == 0)
    visible("授权云端 API 发现待审记忆", changed_model, PROVIDERS["dashscope"][0])
    assert grant_count() == 2 and not endpoint.requests
    # A lost AX result is an inconclusive test. Never retry a confirmation press.
    race["confirmation_attempts"] = 1
    race["confirmation_ax_succeeded"] = bool(act("companion-press", memory, "授权未来新消息"))
    assert race["confirmation_ax_succeeded"]
    check("new_recipient", "local", "authorized", "已授权", "dashscope", changed_model, authorized=True)
    assert grant_count() == 3
    choose("撤销后台模型授权")
    check("revoked", "local", "not_authorized", "尚未授权", "dashscope", changed_model)
    click("返回记忆")
    press("close-window", memory)
    counts = discovery_counts(core, endpoint)
    assert counts["sources"] == counts["discovery_attempts"] == counts["discovery_sent"] == 0
    assert counts["chat_loopback_posts"] == 0 and cash(core) == [0, 0, 0]
    return dict(**progress, **counts, real_provider_http=0)


def installed_adaptive_pacing(core, scope, act, press, endpoint, *, resident):
    def settings():
        return ipc(core, "proactive_status", **scope._asdict())["settings"]

    def rows():
        return [r for r in ledger(core) if r["character_id"] == scope.character_id]

    def state():
        return act("companion-pacing-state", SETTINGS)

    def chat_identity():
        heading = "安装验收角色 · " + PACING_ORIGINAL
        window = until(lambda: act("companion-state", "快捷聊天"),
                       lambda r: r and heading in r["labels"] and "已连接" in r["labels"])
        assert not any(PACING_PEER in label for label in window["labels"])
        return window

    def due_label(window):
        labels = [line for label in (window or {}).get("labels", [])
                  for line in label.splitlines() if line.startswith("下次搭话机会不早于 ")]
        return labels[0] if len(labels) == 1 else None

    assert not settings()["adaptive_pacing"] and not settings()["enabled"]
    press("inspect")
    original_chat = chat_identity()
    press("open-companion")
    press("companion-check", SETTINGS, "1")
    press("companion-adaptive", SETTINGS, "1")
    press("companion-press", SETTINGS, "保存")
    press("companion-press", SETTINGS, "启用")
    initial = until(settings, lambda r: r["enabled"] and r["adaptive_pacing"])
    until(state, lambda r: due_label(r) and r["ready"] and r["adaptive"])
    press("close-window", SETTINGS)
    press("close-window", "快捷聊天")
    seen = set()
    interval = 20_000

    def feedback(action, baseline, *, extend=False, due=None, previous=None):
        recent = until(rows, lambda rs: any(r["status"] == "displayed" and r["event_id"] not in seen for r in rs), 70)
        event, = [r for r in recent if r["status"] == "displayed" and r["event_id"] not in seen]
        seen.add(event["event_id"])
        assert all(event[k] == v for k, v in scope._asdict().items())
        bubble = until(lambda: act("companion-state", BUBBLE),
                       lambda r: r and event["message"] in r["labels"])
        assert not bubble["focused"]
        before = settings()
        assert before["next_due"] - event["created_at"] == interval
        if due is not None:
            assert event["due_at"] == due and event["created_at"] >= due
            assert not any(previous["created_at"] < r["created_at"] < event["created_at"] for r in recent)
        press("companion-press", BUBBLE, "继续聊天" if action == "continued" else "关闭")
        settled = until(rows, lambda rs: any(r["event_id"] == event["event_id"] and r["status"] == action for r in rs))
        row, = [r for r in settled if r["event_id"] == event["event_id"]]
        assert row["outcome"] == "user"
        after = settings()
        expected = max(before["next_due"], row["settled_at"] + 2 * interval) if extend else before["next_due"]
        assert after["next_due"] == expected
        for key in ("version", "frequency", "grant_id", "adaptive_pacing"):
            assert after[key] == baseline[key]
        result = dict(event=row, before=before, after=after, bubble=bubble)
        if action == "continued":
            chat = press("inspect")
            assert chat["history"] == "" and chat["draft"] == ""
            result["chat"] = chat_identity()
            press("close-window", "快捷聊天")
        return result

    # Preserve the original four-feedback test independently of opt-out.
    observed = []
    for action in ("closed", "closed", "continued", "closed"):
        index = len(observed)
        kwargs = {}
        if index == 2:
            kwargs.update(due=observed[-1]["after"]["next_due"], previous=observed[-1]["event"])
        observed.append(feedback(action, initial, extend=index == 1, **kwargs))

    # The fourth and fifth closes form a new pair. Opt out while its actual
    # extended deadline is still in the future, not after a normal interval.
    extended = feedback("closed", initial, extend=True)
    deadline = extended["after"]["next_due"]
    assert deadline > extended["before"]["next_due"]
    press("open-companion")
    window = until(state, lambda r: due_label(r) and r["ready"] and r["adaptive"])
    before = settings()
    assert before["next_due"] == deadline and int(time.time() * 1000) < deadline
    label = due_label(window)
    press("companion-adaptive", SETTINGS, "0")
    press("companion-press", SETTINGS, "保存")
    disabled = until(settings, lambda r: not r["adaptive_pacing"])
    assert disabled["next_due"] == deadline and disabled["enabled"]
    assert disabled["version"] == before["version"] + 1
    assert disabled["frequency"] == before["frequency"] and disabled["grant_id"] == before["grant_id"]
    # Reopen to require the saved state, rather than trusting the old label.
    press("close-window", SETTINGS)
    press("open-companion")
    press("companion-press", SETTINGS, "刷新")
    disabled_window = until(state, lambda r: due_label(r) == label and r["ready"] and r["adaptive"] == 0)
    assert settings() == disabled and int(time.time() * 1000) < deadline
    press("close-window", SETTINGS)
    after_opt_out = [
        feedback("closed", disabled, due=deadline, previous=extended["event"]),
        feedback("closed", disabled),
    ]
    press("open-companion")
    if resident:
        press("companion-press", SETTINGS, "暂停 1 小时")
        until(settings, lambda r: r["paused_until"])
    else:
        press("companion-check", SETTINGS, "0")
        press("companion-press", SETTINGS, "保存")
        until(settings, lambda r: not r["enabled"])
    press("close-window", SETTINGS)
    assert not endpoint.requests and cash(core) == [0, 0, 0]
    return dict(initial=initial, feedback=observed, original_chat=original_chat,
                extended=extended, disabled=disabled, window=window, disabled_window=disabled_window,
                after_opt_out=after_opt_out, loopback_http=0, proactive_http=0, real_provider_http=0)


def installed_followup(core, scope, act, press, endpoint, *, resident):
    from aetheria_m0.proactive import FOLLOWUP_MESSAGES
    from memory_acceptance import review, seed

    title = "角色记忆"
    message = FOLLOWUP_MESSAGES["preference.drink"]
    char = scope.character_id

    def state():
        return ipc(core, "proactive_status", **scope._asdict())

    def plan(button):
        press("companion-press", title, "安排一次续聊…")
        preview = until(lambda: act("memory-read", title),
                        lambda r: r and any(message in label for label in r["labels"]))
        press("companion-press", title, button)
        return preview

    press("inspect")
    original = "我喜欢咖啡"
    source = seed(core, {"character_id": char, "conversation_id": scope.conversation_id}, original)
    candidate = ipc(core, "memory_extract", character_id=char, allow=True, source_event_id=source)["candidate_id"]
    reviewed = review(core, char, candidate, "accept")
    assert len(endpoint.requests) == 1 and state()["followup"] is None
    press("open-companion")
    press("companion-check", SETTINGS, "1")
    press("companion-press", SETTINGS, "保存")
    press("companion-press", SETTINGS, "启用")
    until(state, lambda r: r["settings"]["enabled"])
    press("close-window", SETTINGS)

    press("press", "角色记忆")
    press("companion-segment", title, "有效记忆")
    preview = plan("取消")
    assert state()["followup"] is None
    plan("确认安排")
    waiting = until(state, lambda r: r["followup"] and r["followup"]["state"] == "waiting")
    press("close-window", title)
    press("open-companion")
    press("companion-press", SETTINGS, "撤销续聊使用")
    until(state, lambda r: r["followup"] is None)
    press("close-window", SETTINGS)

    press("press", "角色记忆")
    press("companion-segment", title, "有效记忆")
    plan("确认安排")
    replacement = until(state, lambda r: r["followup"])
    assert replacement["followup"]["key"] != waiting["followup"]["key"]
    press("close-window", title)
    press("close-window", "快捷聊天")
    rows = until(lambda: ledger(core),
                 lambda rows: any(r["status"] == "displayed" and r["reason"] == "memory_followup" for r in rows), 65)
    event, = [r for r in rows if r["status"] == "displayed" and r["reason"] == "memory_followup"]
    bubble = until(lambda: act("companion-state", BUBBLE), lambda r: r and message in r["labels"])
    assert event["message"] == message and not bubble["focused"] and original not in str(bubble)
    press("companion-press", BUBBLE, "查看原因")
    why = until(lambda: act("companion-state", BUBBLE),
                lambda r: r and any("模型出站：无" in label and "记忆主题" in label for label in r["labels"]))
    press("companion-press", BUBBLE, "继续聊天")
    chat = press("inspect")
    assert original in chat["history"] and message not in chat["history"] and chat["draft"] == ""
    settled = until(state, lambda r: r["last"] and r["last"]["status"] == "continued")
    assert settled["last"]["event_id"] == event["event_id"] and settled["followup"]["state"] == "offered"
    assert len(endpoint.requests) == 1
    press("open-companion")
    if resident:
        press("companion-press", SETTINGS, "暂停 1 小时")
        until(state, lambda r: r["settings"]["paused_until"] and r["followup"]["state"] == "offered")
    else:
        press("companion-check", SETTINGS, "0")
        press("companion-press", SETTINGS, "保存")
        until(state, lambda r: not r["settings"]["enabled"])
    press("close-window", SETTINGS)
    press("close-window", "快捷聊天")
    return dict(preview=preview, reviewed_version=reviewed["memory_version"], event=event, bubble=bubble,
                why=why, chat_returned=True, cancelled=True, explicit_loopback_http=1,
                proactive_http=0, real_provider_http=0)


AUTO_ORIGINAL = "自动续聊验收原会话"
AUTO_PEER = "自动续聊验收对照会话"


def installed_auto_followup(core, scope, sibling, act, press, endpoint):
    from aetheria_m0.auto_followup import MESSAGES, PLAN_TTL, REASON
    from m0.tests.test_auto_followup import FOOD, candidate_for
    from memory_acceptance import review, seed

    title = "角色记忆"
    chat_title = "快捷聊天"
    role = "安装验收角色"
    coffee = "我喜欢咖啡"

    def state(target=scope):
        return ipc(core, "proactive_status", **target._asdict())

    def plan():
        return state()["auto_followup"]

    def memory():
        press("press", "角色记忆")
        press("companion-segment", title, "有效记忆")

    def detail(label):
        view = press("memory-auto-detail", title, label)
        assert view["width"] >= 420 and view["height"] >= 170 and view["text"]
        return view

    def view_plan():
        press("companion-press", title, "查看自动续聊计划…")
        return detail("自动续聊计划详情")

    press("inspect")
    accepted = {}
    for text in (FOOD, coffee):
        source = seed(core, dict(character_id=scope.character_id, conversation_id=scope.conversation_id), text)
        with closing(Store(core / "core.sqlite")) as store:
            candidate = candidate_for(store, scope, source, text)
        accepted[text] = review(core, scope.character_id, candidate, "accept")
    assert len(endpoint.requests) == 2 and plan() is None
    initial_cash = cash(core)
    press("open-companion")
    press("companion-check", SETTINGS, "1")
    press("companion-press", SETTINGS, "保存")
    press("companion-press", SETTINGS, "启用")
    until(state, lambda r: r["settings"]["enabled"])
    press("close-window", SETTINGS)

    memory()
    empty = view_plan()
    assert "此会话没有自动续聊计划" in empty["text"]
    press("companion-press", title, "关闭")
    for value in (FOOD, "喜欢：咖啡"):
        press("companion-choice", title, "当前页条目", value)
        press("companion-press", title, "加入自动续聊草稿")

    def preview(action):
        press("companion-press", title, "核对自动续聊（2）…")
        result = detail("自动续聊授权详情")
        text = result["text"]
        assert all(value in text for value in (role, AUTO_ORIGINAL, FOOD, "喜欢：咖啡",
            "7 天", "2 次", "24 小时", "撤销单项或全部", MESSAGES["preference.food"], MESSAGES["preference.drink"]))
        assert text.index("饮食 v1") < text.index("饮品 v1")
        press("companion-press", title, action)
        return result

    cancelled = preview("取消")
    assert plan() is None
    deadline = state()["settings"]["next_due"]
    confirmed = preview("确认自动续聊")
    first_plan = until(plan, lambda p: p and p["remaining"] == 2)
    # Opening the memory window makes the pet busy, so any intervening schedule
    # change must correspond to a real original opportunity, not a save.
    if state()["settings"]["next_due"] != deadline:
        assert any(row["due_at"] == deadline and row["status"] == "suppressed" for row in ledger(core))
    waiting = view_plan()
    assert "剩余 2 次" in waiting["text"] and waiting["text"].count("等待机会") == 2
    press("companion-press", title, "关闭")
    press("close-window", title)
    press("close-window", chat_title)

    events, reasons = [], []
    for topic, action, terminal in [
        ("preference.food", "关闭", "closed"), ("preference.drink", "继续聊天", "continued")
    ]:
        message = MESSAGES[topic]
        rows = until(lambda: ledger(core),
                     lambda rows: any(r["status"] == "displayed" and r["reason"] == REASON for r in rows), 70)
        event, = [r for r in rows if r["reason"] == REASON and r["status"] == "displayed"]
        assert event["message"] == message and event["conversation_id"] == scope.conversation_id
        assert event["content_mode"] == "local" and event["displayed_at"] >= event["created_at"]
        bubble = until(lambda: act("companion-state", BUBBLE), lambda b: b and message in b["labels"])
        assert not bubble["focused"]
        assert all(text not in str(bubble) for text in (FOOD, coffee, "喜欢：咖啡"))
        press("companion-press", BUBBLE, "查看原因")
        reasons.append(until(lambda: act("companion-state", BUBBLE), lambda b: b and any(
            "本机自动续聊" in label and "模型出站：无" in label and "v1" in label and "计划有效至" in label
            for label in b["labels"])))
        press("companion-press", BUBBLE, action)
        receipt = until(state, lambda s: s["last"] and s["last"]["status"] == terminal)
        events.append(receipt["last"])
        sibling_state = state(sibling)
        assert sibling_state["auto_followup"] is None and sibling_state["last"] is None
        assert not sibling_state["latest"] or sibling_state["latest"]["event_id"] != event["event_id"]

    chat = press("inspect")
    identity = press("companion-state", chat_title)
    assert f"{role} · {AUTO_ORIGINAL}" in identity["labels"]
    assert FOOD in chat["history"] and coffee in chat["history"] and chat["draft"] == ""
    assert not any(message in chat["history"] for message in MESSAGES.values())
    used = plan()
    assert used["remaining"] == 0 and [i["delivery"] for i in used["items"]] == ["closed", "continued"]
    assert used["expires_at"] - first_plan["expires_at"] == 0
    assert events[1]["created_at"] - events[0]["created_at"] >= 20_000

    memory()
    used_ui = view_plan()
    assert "剩余 0 次" in used_ui["text"] and used_ui["text"].count("已使用") == 2
    press("companion-choice", title, "要撤销的自动续聊项目", "饮食 v1")
    press("companion-press", title, "撤销所选项")
    until(plan, lambda p: p["items"][0]["state"] == "invalid")
    fixed = review(core, scope.character_id, accepted[coffee]["memory_id"], "correct", content="喜欢：茶")
    assert fixed["version"] == 2
    until(plan, lambda p: p["items"][1]["state"] == "invalid")
    invalid = view_plan()
    assert invalid["text"].count("已失效") == 2 and "v2" not in invalid["text"]
    assert state()["last"]["message"] is None and "auto_followup" not in state()["last"]
    press("companion-press", title, "撤销全部")
    revoked = until(plan, lambda p: p["state"] == "revoked")
    press("close-window", title)
    press("close-window", chat_title)

    assert cash(core) == initial_cash and len(endpoint.requests) == 2
    assert len([r for r in ledger(core) if r["reason"] == REASON]) == 2
    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 25
        assert db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0] == 0
        authorized, expires = db.execute("SELECT authorized_at,expires_at FROM local_auto_followup_plans").fetchone()
        assert expires - authorized == PLAN_TTL
    return dict(schema=25, cancelled=cancelled, confirmed=confirmed, waiting=waiting, used=used_ui,
                invalid=invalid, revoked=revoked, events=events, reasons=reasons, chat_returned=True,
                source_seed_loopback_http=2, proactive_loopback_http=0, real_provider_http=0)


def followup_residency(opts, out, core, pids, endpoint):
    started = time.monotonic()
    start_wall = time.time()
    deadline = started + opts.resident_seconds
    samples = []
    observed_dsh = set()
    sent = len(endpoint.requests)
    with (out / "residency-samples.jsonl").open("w", buffering=1) as log:
        while True:
            status = ipc(core, "status")
            assert status["core_pid"] == pids["core"] and status["host_pid"] == pids["host"]
            processes = dict(pids, dsh=status["dsh_pid"])
            sample = {}
            for role, pid in processes.items():
                proc = subprocess.run(["ps", "-p", str(pid), "-o", "%cpu=,rss="],
                                      text=True, capture_output=True) if pid else None
                if role == "dsh":
                    if pid:
                        observed_dsh.add(pid)
                    if not proc or proc.returncode:
                        # DSH can exit between the Core status response and ps.
                        sample[role] = None
                        continue
                proc.check_returncode()
                cpu, rss = proc.stdout.split()
                sample[role] = dict(pid=pid, cpu=float(cpu), rss_mib=int(rss) / 1024)
            rows = ledger(core)
            assert not any(r["status"] in ("pending", "claimed", "displayed") for r in rows)
            now = time.monotonic()
            item = dict(elapsed_s=now-started, sampled_at_unix=time.time(), processes=sample)
            samples.append(item)
            log.write(json.dumps(item) + "\n")
            if now >= deadline:
                break
            time.sleep(min(30, deadline-now))
    assert len(endpoint.requests) == sent
    result = dict(started_at_unix=start_wall, finished_at_unix=time.time(), elapsed_s=samples[-1]["elapsed_s"],
                  new_loopback_http=0, samples=samples, observed_dsh_pids=sorted(observed_dsh))
    save(out / "residency.json", result)
    return dict(elapsed_s=result["elapsed_s"], samples=len(samples), new_loopback_http=0,
                observed_dsh_pids=sorted(observed_dsh))


def installed_social(core, scope, out, act, press, endpoint):
    from memory_acceptance import review, seed

    char = scope.character_id
    target = {"character_id":char,"owner_id":scope.owner_id}
    title = f"关系与情绪 · 安装验收角色 · {char}"
    def state():
        return ipc(core,"social_status",**target)
    def use(label):
        press("companion-press",title,label)
    def domain(label):
        press("companion-segment",title,label)

    press("inspect")
    for texts in (("我们一起核对了分工，也都完成了约定的任务","我们核对过分工，也都按约定完成了任务"),("我们一起完成了阅读计划",)):
        for text in texts:
            event = seed(core,dict(character_id=char,conversation_id=scope.conversation_id),text)
            candidate = ipc(core,"memory_extract",character_id=char,allow=True,source_event_id=event)["candidate_id"]
        review(core,char,candidate,"accept")
    assert len(endpoint.requests)==3
    press("press","关系与情绪…")
    before = state()
    assert all(not row["enabled"] for row in before["settings"].values())
    for index,(section,service,purpose,toggle) in enumerate((
        ("与 Owner 的关系","relationship","wording","启用关系措辞联动"),
        ("角色自身情绪","emotion","expression","启用情绪表情联动"))):
        if index:
            domain(section)
        use("查看来源")
        domain("已审核记忆")
        use("允许评估所选记忆")
        use("接受")
        until(state,lambda r:r[service]["version"]==1)
        use(toggle)
        until(state,lambda r:r["settings"][purpose]["enabled"])
    accepted = state()
    press("close-window",title)
    press("open-companion")
    press("companion-check",SETTINGS,"1")
    press("companion-press",SETTINGS,"保存")
    press("companion-press",SETTINGS,"启用")
    press("close-window","快捷聊天")
    press("close-window",SETTINGS)
    rows = until(lambda:ledger(core),lambda rows:any(r["status"]=="displayed" for r in rows),55)
    event = next(r for r in rows if r["status"]=="displayed")
    bubble = until(lambda:act("companion-state",BUBBLE),lambda r:r and event["message"] in r["labels"])
    press("companion-press",BUBBLE,"查看原因")
    why = until(lambda:act("companion-state",BUBBLE),lambda r:r and any("default/认真" in s for s in r["labels"]))
    with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        frozen,visual=map(json.loads,db.execute("SELECT frozen,visual FROM proactive_social WHERE event_id=?",(event["event_id"],)).fetchone())
    assert visual["resource"]=="default/认真" and len(visual["digest"])==64 and not visual["fallback"]
    assert event["message"]=="想一起理理思路吗？我在。" and set(frozen)=={"expression","wording"}
    press("companion-press",BUBBLE,"继续聊天")
    press("press","关系与情绪…")
    use("关闭关系措辞联动")
    domain("角色自身情绪")
    use("关闭情绪表情联动")
    use("停止使用当前情绪")
    stopped=until(state,lambda r:r["emotion"]["validity"]=="stopped")
    assert not any(r["enabled"] for r in stopped["settings"].values()) and len(endpoint.requests)==3
    return dict(before=before,accepted=accepted,stopped=stopped,event=event,frozen=frozen,visual=visual,
                bubble=bubble,why=why,explicit_loopback=3,management_http=0,proactive_http=0,real_provider_http=0)


def installed_assisted(core, scope, act, press, endpoint):
    from assisted_memory_acceptance import CASES
    from aetheria_m0.assisted_claim import INSTRUCTION
    quote, _, value, _ = CASES[0]
    message = "今天聊一件小事。" + quote
    title = "角色记忆"

    def labels():
        result = act("memory-read",title)
        return " ".join(result["labels"]) if result else ""

    def click(label):
        press("companion-press",title,label)

    press("input",message)
    press("press","发送")
    until(lambda:act("inspect"),lambda r:r and "回复　" in r["history"])
    press("press",title)
    press("memory-source",title,"#1　"+message)
    click("模型辅助提取…")
    until(lambda:act("memory-read",title),lambda r:r and r["evidence"]==message)
    press("memory-select",title,quote)
    click("核对选段")
    preview = until(lambda:act("memory-read",title),lambda r:r and INSTRUCTION in r["evidence"])
    assert preview["evidence"].endswith(quote)
    click("授权额度")
    until(labels,lambda s:"获准累计 3 次" in s)
    assert len(endpoint.requests)==1
    click("确认本次提取")
    candidate = until(lambda:act("memory-read",title), lambda r:r and "模型提议" in r["evidence"])
    assert quote in candidate["evidence"] and value in candidate["evidence"]
    click("接受")
    until(labels,lambda s:"已接受" in s)
    press("companion-segment",title,"有效记忆")
    until(labels,lambda s:value in s)
    click("文字聊天用途…")
    click("允许此版本用于文字聊天")
    until(labels,lambda s:"已允许此版本" in s)
    press("close-window",title)
    press("press","新建会话")
    with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        other = until(lambda:db.execute("SELECT id FROM conversations WHERE character_id=? AND id<>?",
            (scope.character_id,scope.conversation_id)).fetchone(),bool)[0]
    question = "拿铁应该怎么点"
    press("input",question)
    press("press","发送")
    until(lambda:act("inspect"),lambda r:r and question in r["history"] and "回复　" in r["history"])
    assert len(endpoint.requests)==3 and endpoint.requests[1]["system"]==INSTRUCTION
    assert endpoint.requests[1]["messages"] == [{"role":"user","content":[{"type":"text","text":quote}]}]
    assert endpoint.archives[question]["memory"] == [dict(type="fact",content=value)]
    with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        meta = json.loads(db.execute("""SELECT b.metadata FROM context_builds b JOIN conversation_turns q
            ON q.context_session=b.session WHERE conversation_id=?""",(other,)).fetchone()[0])
    ref, = meta["cognitive_manifest"]["included_refs"]["memory"]
    assert ref["version"]==1 and ref["recall_receipt"] and ref["evidence"]
    return dict(preview=preview,candidate=candidate,memory=ref,source_conversation=scope.conversation_id,recall_conversation=other,
                extraction=endpoint.requests[1],ordinary=endpoint.requests[2],real_provider_http=0)


def installed_selection_sequence(core, scope, out, act, press, endpoint):
    from aetheria_m0.assisted_claim import INSTRUCTION as extraction_instruction
    fixtures = Path(__file__).resolve().parents[3] / "m0/tests/fixtures/manual_selection_mac.json"
    cases = json.loads(fixtures.read_text())
    # Start with the original installed-app sequence (reported speech, lost qualifier, independent clause).
    cases = cases[-3:] + cases[:-3]
    title = "角色记忆"
    observations = []
    with closing(sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        def counts():
            attempts = db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0]
            return len(endpoint.requests), attempts

        def read():
            return act("memory-read", title)

        def preview(case):
            source, quote = case["source"], case["selection"]
            start, end = case["start"], case["end"]
            assert source[start:end] == quote and source.count(quote) == 1
            utf16 = [len(source[:i].encode("utf-16-le")) // 2 for i in (start, end)]
            press("memory-select", title, quote)
            selected = until(read, lambda r: r and r["evidence"] == source and r["selection_utf16"] == utf16)
            save(out / "last-selection.json", dict(case=case, window=selected, completed=len(observations)))
            press("companion-press", title, "核对选段")
            if case["expected"] == "allow":
                expected = f"固定指令\n{extraction_instruction}\n\n准确选段\n{quote}"
                result = until(read, lambda r: r and r["evidence"] == expected)
            else:
                result = until(read, lambda r: r and "请选择符合所选观察主题的本人完整陈述" in r["labels"]
                               and r["evidence"] == source)
            return dict(selected=selected, result=result)

        for case in cases:
            before = counts()
            source = case["source"]
            press("input", source)
            press("press", "发送")
            seq, = until(lambda: db.execute("""
                SELECT h.seq FROM conversation_history h JOIN turns t USING(operation)
                JOIN conversation_turns q USING(operation)
                WHERE q.conversation_id=? AND h.kind='user' AND h.content=? AND t.state='completed'
            """, (scope.conversation_id, source)).fetchone(), bool)
            until(lambda: act("inspect"), lambda r: r and f"我　{source}\n\n回复　" in r["history"])
            sent = counts()
            assert sent == (before[0] + 1, before[1]), (before, sent)
            press("press", title)
            label = f"#{seq}　{source.splitlines()[0]}"
            press("memory-source", title, label)
            press("memory-selected", title, label)
            press("companion-press", title, "模型辅助提取…")
            until(read, lambda r: r and r["evidence"] == source)
            result = preview(case)
            assert counts() == sent, (case, counts(), sent)
            observations.append(dict(seq=seq, **case, **result, preview_http=0, extraction_attempts=0))
            save(out / "selection-sequence.json", observations)

        # A second action for the same source must preserve an already loaded original.
        press("companion-press", title, "模型辅助提取…")
        until(read, lambda r: r and r["evidence"] == source and r["preview_enabled"])
        press("memory-source", title, label)
        press("memory-selected", title, label)
        reselected = preview(case)
        assert counts() == (len(cases), 0)
    return dict(cases=observations, same_source_reselection=reselected, conversation=scope.conversation_id,
                source_chat_loopback_http=len(cases), preview_http=0, extraction_attempts=0, real_provider_http=0)


def installed_reflection(core, scope, act, press, endpoint, *, continuous=False):
    from m0.tests.assisted_persona_integration import CASES
    from aetheria_m0.reflection_contract import INSTRUCTION
    field,one,two,value,scene = CASES[0]
    persona = "安装验收角色 · 角色人格 · "+scope.character_id
    memory = "角色记忆"
    with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
        def chat(text):
            press("input",text)
            press("press","发送")
            return until(lambda:db.execute("""SELECT h.seq FROM conversation_history h JOIN turns t USING(operation)
                         WHERE h.kind='user' AND h.content=? AND t.state='completed'""",(text,)).fetchone(),bool)[0]
        automatic = {}
        if continuous:
            from continuous_acceptance import FACT
            from aetheria_m0.assisted_claim import INSTRUCTION as extraction_instruction
            def click(label):
                press("companion-press",memory,label)
            def choose(label):
                press("companion-choice",memory,"持续认知操作",label)
                click("执行所选操作")
            assert ipc(core,"cognition_status",**scope._asdict())["mode"]=="closed"
            press("press",memory)
            click("持续认知…")
            choose("开启本机来源登记")
            choose("核对后台模型授权…")
            click("授权未来新消息")
            click("返回记忆")
            press("close-window",memory)
            chat(FACT)
            state=until(lambda:ipc(core,"cognition_status",**scope._asdict()),lambda s:s["pending"]==1,timeout=40)
            assert state["used"]==state["sent"]==1 and len(endpoint.requests)==2
            assert endpoint.requests[-1]["system"]==extraction_instruction
            press("press",memory)
            until(lambda:act("memory-read",memory),lambda r:r and FACT in r["evidence"])
            click("接受")
            until(lambda:db.execute("SELECT 1 FROM memory_versions WHERE content=?",(FACT[:-1],)).fetchone(),bool)
            press("close-window",memory)
            automatic=dict(continuous_http=1,background_candidate=state["items"][0]["candidate_id"],default="closed")
        start=len(endpoint.requests)
        for (_,quote),label in zip((one,two),("概括重点","展开说明")):
            seq=chat(quote)
            press("press",memory)
            press("memory-source",memory,f"#{seq}　{quote}")
            press("memory-selected",memory,f"#{seq}　{quote}")
            press("companion-press",memory,"记录角色行为观察…")
            press("companion-choice",memory,"观察主题","表达风格 · "+label)
            press("companion-press",memory,"我确认并提交待审")
            until(lambda:act("memory-read",memory),lambda r:r and quote in r["evidence"])
            press("companion-press",memory,"接受")
            until(lambda:db.execute("SELECT 1 FROM memory_versions WHERE content=? AND status='active'",(quote,)).fetchone(),bool)
            press("close-window",memory)
        press("press","角色人格…")
        press("companion-choice",persona,"选择条目","特质 · 表达风格 · 可编辑")
        if continuous:
            press("companion-press",persona,"有新的成长材料…")
        else:
            press("companion-press",persona,"模型辅助成长评估…")
            for _ in range(2):
                press("companion-press",persona,"加入证据")
        press("companion-press",persona,"核对本次出站")
        press("companion-press",persona,"设置累计额度")
        assert len(endpoint.requests)==start+2
        press("companion-press",persona,"确认本次反思")
        press("companion-press",persona,"接受")
        version=until(lambda:db.execute("SELECT max(version) FROM persona_versions").fetchone()[0],lambda v:v==2)
        press("companion-segment",persona,"当前人格")
        press("companion-choice",persona,"选择条目","特质 · 表达风格 · 可编辑")
        press("companion-press",persona,"文字聊天用途…")
        press("companion-press",persona,"允许此字段用于文字聊天")
        press("close-window",persona)
        text="合成安装验收文字表达"
        chat(text)
        assert endpoint.archives[text]["persona"]==[dict(field=field,value=value,scene=scene)]
        assert len(endpoint.requests)==start+4 and endpoint.requests[start+2]["system"]==INSTRUCTION
        manifest=json.loads(db.execute("""SELECT b.metadata FROM context_builds b JOIN conversation_turns t
            ON t.context_session=b.session JOIN conversation_history h USING(operation) WHERE h.content=?""",(text,)).fetchone()[0])
        ref,=manifest["cognitive_manifest"]["included_refs"]["persona"]
        assert ref["reflection_receipt"] and len(ref["evidence"])==2
        return dict(version=version,reflection=endpoint.requests[start+2],ordinary=endpoint.requests[start+3],reference=ref,
                    **automatic,real_provider_http=0,explicit_loopback_http=start+4)


def run(opts):
    os.umask(0o077)
    out, app = opts.output.resolve(), opts.app.resolve()
    out.mkdir()
    core, home = out / "db", out / "home"
    core.mkdir()
    root = home / "Library/Application Support/U-AETHERIA/Local"
    ui = root / "ui" / sha256(os.fsencode(core)).hexdigest()
    ui.mkdir(parents=True)
    profile = dict(id=str(uuid4()), core=str(core), mode="attach", ui=str(ui),
                   runtime_manifest="Contents/Resources/build.json")
    save(root / "profile.json", profile)
    approved = {"expression_style":"A22-style", "interaction_preference":"A22-preference"}
    with closing(Store(core / "core.sqlite")) as store:
        character = store.identity.create({"display_name":"安装验收角色"})["character_id"]
        scope = store.conversations.scope(character, store.conversations.create(character)["conversation_id"])
        if opts.auto_followup:
            sibling = store.conversations.scope(character, store.conversations.create(character)["conversation_id"])
            with store.db:
                store.db.executemany("UPDATE conversations SET title=? WHERE id=?",
                                     [(AUTO_ORIGINAL, scope.conversation_id), (AUTO_PEER, sibling.conversation_id)])
        if opts.adaptive_pacing:
            peer = store.conversations.create(character)["conversation_id"]
            with store.db:
                store.db.executemany("UPDATE conversations SET title=? WHERE id=?",
                                     [(PACING_ORIGINAL, scope.conversation_id), (PACING_PEER, peer)])
        if opts.bubble_pause:
            sibling = store.conversations.scope(character, store.conversations.create(character)["conversation_id"])
            other = store.identity.create({"display_name":"另一个安装验收角色"})["character_id"]
            peer = store.conversations.scope(other, store.conversations.create(other)["conversation_id"])
        if opts.model:
            for version, (field, value) in enumerate(approved.items(), start=1):
                store.persona.control(character,field,dict(action="edit", field_id=field, expected_persona_version=version,
                                                           value={"value":value,"scene":"synthetic"}))
    save(ui / "chat-binding.json", dict(core=str(core), **scope._asdict()))
    placement = dict(width=186, x=.83, y=.64)
    if display_uuid := opts.display_uuid or os.environ.get("AETHERIA_VISIBLE_DISPLAY_UUID"):
        placement["screen"] = display_uuid
    (ui / "window.plist").write_bytes(plistlib.dumps(dict(top=True, placement=placement)))

    helper = out / "pet-control"
    subprocess.run(["xcrun","clang","-fobjc-arc",Path(__file__).resolve().parents[1]/"tests/ContextResetControl.m",
                    "-framework","AppKit","-framework","ApplicationServices","-o",helper], check=True)
    code = app / "Contents/Resources/build.json"
    manifest = json.loads(code.read_bytes())
    assert manifest["renderer"]["mode"] == "web"
    args = parser().parse_args(["--state",str(out),"--core-state",str(core),"--start-host","dsh"])
    deps = manifest["dependencies"]
    args.node, args.dsh = (Path(deps[name]["path"]) for name in ("node", "dsh"))
    assert args.dsh.resolve() == opts.dsh.resolve()
    if opts.node is not None:
        assert args.node.resolve() == opts.node.resolve()
    args.bundled = True
    runtime = app / "Contents/Resources/runtime/spikes/avatar"
    args.proactive_test_interval = 20
    with provider() as endpoint, ExitStack() as evidence:
        env = {}
        if opts.discovery_status:
            progress = {"states": {}}
            evidence.callback(save_discovery_progress, out, core, endpoint, progress)
            args.start_host, args.provider_port = "live", None
            route = configure_route(core, endpoint, calls=1, categories=MEMORY_CATEGORIES)
            # No source messages are created. Override both inherited discovery
            # credentials so this status-only scenario uses synthetic values.
            env.update({route["credential_ref"]: endpoint.key,
                        "huawei_dashscope": "a34-fixture-only", "OPENAI_API_KEY": "a34-fixture-only"})
            save(core / "memory-api.json", dict(provider="openai", model="a34-status-openai"))
        elif opts.reflection or opts.continuous:
            from assisted_persona_acceptance import reply
            if opts.continuous:
                from continuous_acceptance import reply
            args.start_host, args.provider_port = "live", None
            route = configure_route(core,endpoint,calls=8,categories=PERSONA_CATEGORIES)
            env[route["credential_ref"]] = endpoint.key
            endpoint.responder = reply
        elif opts.assisted or opts.selection_sequence:
            from assisted_memory_acceptance import reply
            args.start_host, args.provider_port = "live", None
            route = configure_route(core,endpoint,calls=16 if opts.selection_sequence else 8,categories=MEMORY_CATEGORIES)
            env[route["credential_ref"]] = endpoint.key
            endpoint.responder = reply
        elif opts.model:
            args.start_host, args.provider_port = "live", None
            route = configure_route(core,endpoint,calls=1,categories=PERSONA_CATEGORIES)
            env[route["credential_ref"]] = endpoint.key
            endpoint.responder = lambda text, _: ('{"kind":"speak","text":"要聊一会儿吗？"}'
                                                   if "scheduled_check_in" in text else "synthetic reply")
        else:
            args.provider_port = endpoint.server_port
        args.host_credentials = env
        with patch("pet_window.HERE",runtime), owned_host(args) as host:
            asyncio.run(ready(core))
            initial = ipc(core, "status")
            launch = subprocess.Popen(["/usr/bin/open","-n","-W","--env",f"CFFIXED_USER_HOME={home}",app],
                                      env={"HOME":str(Path.home()),"PATH":"/usr/bin:/bin"}, cwd="/")
            bootstrap = InstalledWindow(app, opts.control)
            try:
                saved = bootstrap.wait("核对目录后连接")
                bootstrap_pid = saved["pid"]
                # Confirm that AX will only drive the isolated launch from the installed path.
                assert saved["path"] == str(app)
                lock = root / "instance.lock"
                subprocess.run(["/usr/sbin/lsof","-a","-p",str(bootstrap_pid),lock],
                               stdout=subprocess.DEVNULL, check=True)
                bootstrap.press("保存并连接")
                bootstrap.wait(f"已连接 · {args.start_host} Host")
                bootstrap.press("角色、文字服务与会话…")
                pid, act, press = renderer_controls(app, bootstrap_pid, helper)

                if opts.discovery_status:
                    installed = installed_discovery_status(core, scope, act, press, endpoint, progress)
                elif opts.bubble_pause:
                    installed = installed_bubble_pause(core, scope, sibling, peer, act, press, endpoint, opts.model)
                elif opts.reflection or opts.continuous:
                    installed = installed_reflection(core,scope,act,press,endpoint,continuous=opts.continuous)
                elif opts.selection_sequence:
                    installed = installed_selection_sequence(core, scope, out, act, press, endpoint)
                elif opts.assisted:
                    installed = installed_assisted(core, scope, act, press, endpoint)
                elif opts.adaptive_pacing:
                    installed = installed_adaptive_pacing(core, scope, act, press, endpoint, resident=bool(opts.resident_seconds))
                    if opts.resident_seconds:
                        installed["residency"] = followup_residency(opts, out, core, dict(
                            bootstrap=bootstrap_pid, renderer=pid, host=initial["host_pid"],
                            core=initial["core_pid"]), endpoint)
                elif opts.auto_followup:
                    installed = installed_auto_followup(core, scope, sibling, act, press, endpoint)
                elif opts.followup:
                    installed = installed_followup(core, scope, act, press, endpoint, resident=bool(opts.resident_seconds))
                    if opts.resident_seconds:
                        installed["residency"] = followup_residency(opts, out, core, dict(
                            bootstrap=bootstrap_pid, renderer=pid, host=initial["host_pid"],
                            core=initial["core_pid"]), endpoint)
                elif opts.social:
                    installed = installed_social(core,scope,out,act,press,endpoint)
                else:
                    def settings_state():
                        return ipc(core, "proactive_status", **scope._asdict())["settings"]

                    def bubble():
                        return act("companion-state", BUBBLE)

                    assert not settings_state()["enabled"] and cash(core) == [0,0,0]
                    press("inspect")
                    draft = "A22-private-unsent-draft" if opts.model else ""
                    if draft:
                        press("input", draft)
                        until(lambda:act("inspect"), lambda chat:chat and chat["draft"] == draft)
                    protected = domain_state(core)
                    press("open-companion")
                    press("companion-check", SETTINGS, "1")
                    review = {}
                    if opts.model:
                        press("companion-model", SETTINGS)
                        for label in ("表达风格","互动偏好"):
                            press("companion-persona", SETTINGS, label)
                        press("companion-press", SETTINGS, "保存")
                        review = until(lambda:act("companion-state", SETTINGS),
                                       lambda r:r and any(route["model"] in label for label in r["labels"]))
                        press("companion-press", SETTINGS, "取消")
                        until(lambda:act("companion-state", SETTINGS),
                              lambda r:r and not any(route["model"] in label for label in r["labels"]))
                        assert not settings_state()["enabled"] and cash(core) == [0,0,0] and not endpoint.requests
                    press("companion-press", SETTINGS, "保存")
                    press("companion-press", SETTINGS, "授权并启用" if opts.model else "启用")
                    enabled = until(settings_state, lambda r:r["enabled"])
                    press("close-window", "快捷聊天")
                    press("close-window", SETTINGS)
                    row = until(lambda:ledger(core), lambda rows:any(r["status"] == "displayed" for r in rows), 45)[-1]
                    visible = until(bubble, lambda b:b and row["message"] in b["labels"])
                    assert json.loads(row["stages"]) == ["accepted","started","visual_committed","completed"]
                    assert not visible["focused"] and row["displayed_at"] and len(endpoint.requests) == int(opts.model)
                    press("companion-press", BUBBLE, "查看原因")
                    reason = until(bubble, lambda b:b and any("搭话间隔" in text for text in b["labels"]))
                    press("companion-press", BUBBLE, "继续聊天")
                    chat = press("inspect")
                    assert chat["history"] == "" and chat["draft"] == draft and cash(core) == [0,0,0]
                    assert domain_state(core) == protected
                    assert ledger(core)[-1]["status"] == "continued"
                    sent = "从实际安装的桌宠继续聊天。"
                    press("input",sent)
                    press("press","发送")
                    reply = until(lambda:act("inspect"), lambda r:r and "回复　" in r["history"])
                    assert sent in reply["history"] and row["message"] not in reply["history"]
                    press("open-companion")
                    press("companion-check", SETTINGS, "0")
                    press("companion-press", SETTINGS, "保存")
                    disabled = until(settings_state, lambda r:not r["enabled"])
                    assert cash(core)[:2] == [1,int(opts.model)] and len(endpoint.requests) == 1 + int(opts.model)
                    if opts.model:
                        assert enabled["content_mode"] == row["content_mode"] == "model"
                        with closing(sqlite3.connect((core/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
                            attempt, = db.execute("SELECT input_hash,categories FROM proactive_attempts")
                            assert json.loads(attempt[1]) == ["instruction","trigger","display_name","language",*approved]
                            outgoing = endpoint.requests[0]
                            block, = outgoing["messages"][0]["content"]
                            assert outgoing["system"] == INSTRUCTION and sha256(
                                (INSTRUCTION+"\0"+block["text"]).encode()).hexdigest() == attempt[0]
                            doc = json.loads(block["text"])
                            assert doc == dict(display_name="安装验收角色",language="zh",trigger="scheduled_check_in",
                                               persona=[dict(field=k,value=v,scene="synthetic") for k,v in approved.items()])
                            assert any("角色名称和语言、表达风格、互动偏好" in line for line in reason["labels"])
                            assert db.execute("SELECT event_id,generation,delivery FROM proactive_attempts").fetchall() == [
                                (row["event_id"],"speak","continued")]
            finally:
                if launch.poll() is None:
                    bootstrap.act("quit")
                assert launch.wait(timeout=35) == 0
            exits = json.loads((root / "connection-exit.json").read_bytes())
            assert exits["renderer_pid"] == pid and exits["renderer_exit"] == 0
            launcher = json.loads((root / "launcher-exit.json").read_bytes())
            assert launcher["status"] == 0
            assert ipc(core,"status")["host_pid"] == host.pid
            ipc(core,"stop")
            assert host.wait(timeout=15) == 0
    pids = {bootstrap_pid,pid,initial["host_pid"],initial["core_pid"],initial["dsh_pid"]}
    if (opts.followup or opts.adaptive_pacing) and opts.resident_seconds:
        pids.update(installed["residency"]["observed_dsh_pids"])
    for owned in pids:
        asyncio.run(gone(owned))
    if opts.bubble_pause or opts.discovery_status or opts.followup or opts.auto_followup or opts.adaptive_pacing:
        assert not (core / "host.sock").exists()
    if opts.discovery_status or opts.bubble_pause or opts.followup or opts.auto_followup or opts.adaptive_pacing or opts.social or opts.assisted or opts.selection_sequence or opts.reflection or opts.continuous:
        save(out/"summary.json",dict(app=str(app),source=manifest["source"],cdhash=codesign(app),**installed,
                                    renderer=pid,pids_gone=sorted(pids),exits=exits,launcher=launcher,
                                    host_socket_gone=not (core / "host.sock").exists()))
        return
    save(out/"summary.json", dict(app=str(app), source=manifest["source"], cdhash=codesign(app), enabled=enabled,
         review=review, visible=visible, reason=reason, wire=endpoint.requests, event=row,
         protected_tables=sorted(protected), continued_draft=chat["draft"], reply=reply, disabled=disabled, pids_gone=sorted(pids),
         admissions=int(opts.model), proactive_http=int(opts.model), explicit_loopback_http=1, real_provider_http=0, exits=exits, launcher=launcher))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("app","output","control","dsh"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--continuous", action="store_true")
    cli.add_argument("--reflection", action="store_true")
    cli.add_argument("--assisted", action="store_true")
    cli.add_argument("--selection-sequence", action="store_true")
    cli.add_argument("--discovery-status", action="store_true", help="inspect cloud discovery authorization without sending source messages")
    cli.add_argument("--bubble-pause", action="store_true",
                     help="pause a displayed bubble for one hour; add --model for a loopback-generated bubble")
    cli.add_argument("--social", action="store_true")
    cli.add_argument("--followup", action="store_true")
    cli.add_argument("--auto-followup", action="store_true")
    cli.add_argument("--adaptive-pacing", action="store_true")
    cli.add_argument("--resident-seconds", type=int, default=0)
    cli.add_argument("--model", action="store_true")
    cli.add_argument("--display-uuid")
    cli.add_argument("--node", type=Path)
    args = cli.parse_args()
    if args.resident_seconds < 0 or (args.resident_seconds and not (args.followup or args.adaptive_pacing)):
        cli.error("--resident-seconds requires --followup or --adaptive-pacing")
    if args.auto_followup and any((args.followup, args.adaptive_pacing, args.assisted, args.selection_sequence,
                                  args.reflection, args.continuous, args.bubble_pause, args.model,
                                  args.discovery_status, args.social)):
        cli.error("--auto-followup is a separate installed-app scenario")
    if args.adaptive_pacing and any((args.followup, args.assisted, args.selection_sequence, args.reflection,
                                      args.continuous, args.bubble_pause, args.model, args.discovery_status, args.social)):
        cli.error("--adaptive-pacing is a separate installed-app scenario")
    if args.followup and any((args.assisted, args.selection_sequence, args.reflection, args.continuous,
                               args.bubble_pause, args.model, args.discovery_status, args.social)):
        cli.error("--followup is a separate installed-app scenario")
    if args.discovery_status and any((args.assisted, args.selection_sequence, args.reflection, args.continuous,
                                      args.bubble_pause, args.model, args.social)):
        cli.error("--discovery-status is a separate installed-app scenario")
    if args.bubble_pause and any((args.assisted, args.selection_sequence, args.reflection, args.continuous, args.social)):
        cli.error("--bubble-pause can run alone or with --model")
    run(args)
