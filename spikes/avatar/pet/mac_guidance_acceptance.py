"""Drive the Mac guidance controls with a private Core and a loopback Messages receiver."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4

from evidence import FULL_RESIDENCY_SECONDS
from assisted_memory_acceptance import CASES, reply
from character_editor_acceptance import profile, save_fields
from context_preview_acceptance import ask, save
from live_persona_acceptance import native
from m0.tests.integration import gone
from m0.tests.provider import provider
from memory_acceptance import act, memory, review, settled
from quick_chat import QuickChat
from quick_chat_acceptance import control, inspect, ipc, open_chat
from service_settings_acceptance import REF, settings
from workshop_residency import Recording


def guide(pet, title):
    return inspect(pet, lambda r: not r["busy"] and r["guide_action"] == title)


def recover_create(pet, db):
    receipts = []
    original = QuickChat.conversation

    async def drop_first(bridge, method, fields):
        result = await original(bridge, method, fields)
        if method == "chat_prepare_create":
            receipts.append(result)
            if len(receipts) == 1:
                return {"error": "unavailable"}
        return result

    before = db.execute("SELECT count(*) FROM conversations").fetchone()[0]
    with patch.object(QuickChat, "conversation", drop_first):
        control(pet, "guide")
        guide(pet, "继续新建")
        control(pet, "guide")
        bound = inspect(pet, lambda r: not r["busy"] and r["send_enabled"] and not r["guide"])
    assert len(receipts) == 2 and receipts[0]["request_key"] == receipts[1]["request_key"]
    assert all(r["current"]["conversation_id"] == bound["scope"]["conversation_id"] for r in receipts)
    assert db.execute("SELECT count(*) FROM conversations").fetchone()[0] == before + 1
    return bound["scope"]


def memory_path(pet, core, endpoint, scope, db, report):
    quote, _, value, _ = CASES[0]
    source = "今天聊一件小事。" + quote
    control(pet, "input", text=source)
    control(pet, "send")
    inspect(pet, lambda r: source in r["history"] and "回复　" in r["history"] and not r["operation"])
    assert len(endpoint.requests) == 1
    report["first_explicit_send"] = len(endpoint.requests)
    row = act(pet, "open")
    index, = [i for i, text in enumerate(row["sources"]) if text.endswith(source)]
    act(pet, "source", index=index)
    act(pet, "assist")
    memory(pet, "select_text", text=quote)
    act(pet, "preview")
    act(pet, "authorize")
    act(pet, "confirm")
    candidate = settled(pet, lambda r: value in r["summary"] and quote in r["evidence"])
    accepted = act(pet, "accept")
    assert accepted["can_review"] and accepted["can_view"] and "已保存到本机" in accepted["notice"], accepted
    mid, version = db.execute("SELECT memory_id, version FROM memory_versions WHERE status='active'").fetchone()
    assert db.execute("SELECT memory_id FROM memory_candidates WHERE id=?", (candidate["target"],)).fetchone() == (mid,)
    act(pet, "captureAccepted")
    viewed = act(pet, "view_accepted")
    assert (viewed["target"], viewed["version"]) == (mid, version)
    assert act(pet, "review_accepted")["use_preview"]
    cancelled = act(pet, "cancel_use")
    assert not cancelled["use_preview"] and not db.execute("SELECT count(*) FROM assisted_recall WHERE enabled").fetchone()[0]
    assert len(endpoint.requests) == 2
    report["local_save"] = accepted["notice"]
    report["cancel"] = cancelled["notice"]
    preview = act(pet, "review_accepted")
    assert preview["use_preview"]
    confirmed = act(pet, "recall")
    assert "已允许" in confirmed["notice"]
    assert db.execute("SELECT memory_id,version FROM assisted_recall WHERE enabled").fetchall() == [(mid, version)]
    assert len(endpoint.requests) == 2
    question = "我喜欢喝什么？"
    turn, _ = ask(pet, core, scope, question)
    assert endpoint.archives[question]["memory"] == [dict(type="fact", content=value)]
    metadata, = db.execute("""SELECT b.metadata FROM context_builds b JOIN conversation_turns t
                            ON t.context_session=b.session WHERE t.operation=?""", (turn["operation"],)).fetchone()
    refs = json.loads(metadata)["cognitive_manifest"]["included_refs"]["memory"]
    assert [(r["memory_id"], r["version"]) for r in refs] == [(mid, version)] and refs[0]["recall_receipt"]
    report.update(accepted_version=version, manifest_version=refs[0]["version"], wire_memory=value,
                  confirm=confirmed["notice"], posts_after_recall=len(endpoint.requests))
    review(core, scope["character_id"], mid, "correct", version, content="我现在更喜欢红茶")
    stale = settled(pet, lambda r: not r["can_view"] and "v2" in r["notice"])
    assert not stale["can_review"] and not stale["target"]
    report["updated_version_notice"] = stale["notice"]
    memory(pet, "close")
    assert not act(pet, "open")["can_view"]


def resident(opts, pet, core, endpoint, report):
    count = len(endpoint.requests)
    resources = opts.output / "resources.jsonl"
    with resources.open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = time.monotonic()
        start = rec.log("start")
        while True:
            rec.sample(pet, core)
            chat = control(pet, "inspect")
            assert chat["visible"] and chat["timer"] and not chat["guide"]
            assert memory(pet)["visible"] and len(endpoint.requests) == count
            remain = opts.seconds - (time.monotonic() - rec.started)
            if remain <= 0:
                break
            time.sleep(min(25, remain))
        end = rec.log("end")
    report["residency"] = dict(start=start["utc"], end=end["utc"], seconds=end["t_s"], added_posts=0)
    return rec.pids


def run(opts):
    os.umask(0o077)
    opts.output.mkdir()
    report = dict(commit=subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="a29-", dir="/tmp") as tmp, provider() as endpoint:
        core, ui = Path(tmp)/"core", Path(tmp)/"ui"
        core.mkdir()
        ui.mkdir()
        endpoint.responder = reply
        def launch(label, creds):
            folder = opts.output / label
            folder.mkdir()
            return native(opts, core, folder, endpoint=endpoint, renderer_state=ui, host_credentials=creds)
        draft = dict(service="本机回环", endpoint=f"http://127.0.0.1:{endpoint.server_port}", model="draft-only",
                     credential_ref=REF, max_calls=12, max_output_tokens=256, memory=True)
        with launch("first", {REF:endpoint.key}) as pet:
            report["empty"] = guide(pet, "新建角色…")["guide"]
            control(pet, "captureGuide")
            control(pet, "guide")
            assert profile(pet)["visible"]
            save_fields(pet, dict(display_name="纸舟", description="合成测试角色", language="zh"))
            report["unconfigured"] = guide(pet, "文字服务…")["guide"]
            control(pet, "guide")
            settings(pet, "fill", fields=draft)
            saved = settings(pet, "save")
            assert not saved["status"]["applied"] and not saved["apply_enabled"]
            settings(pet, "captureDraft")
            report["draft_save"] = saved["notice"]
            settings(pet, "close")
        with launch("reopened", {REF:endpoint.key}) as pet, closing(sqlite3.connect(core/"core.sqlite")) as db:
            guide(pet, "文字服务…")
            control(pet, "guide")
            restored = settings(pet)
            assert "已读取本机草稿" in restored["notice"] and restored["draft"]["model"] == "draft-only"
            assert not restored["status"]["applied"]
            assert settings(pet, "review")["apply_enabled"]
            edited = settings(pet, "fill", fields=dict(model="guidance-fixture"))
            assert not edited["checked"] and not edited["apply_enabled"] and not edited["status"]["applied"]
            checked = settings(pet, "review")
            assert checked["apply_enabled"] and not checked["status"]["applied"]
            applied = settings(pet, "apply")
            assert applied["status"]["state"] == "ready" and applied["status"]["applied"]["model"] == "guidance-fixture"
            settings(pet, "close")
            report.update(restored=restored["notice"], edited=edited["notice"], reviewed=checked["notice"],
                          applied=applied["notice"], unbound=guide(pet, "新建会话")["guide"])
            scope = recover_create(pet, db)
            assert not endpoint.requests and not endpoint.discovery_requests
            report.update(before_send=0, create_receipts=2, sessions_created=1)
            memory_path(pet, core, endpoint, scope, db, report)
            control(pet, "input", text="重开后继续")
            control(pet, "close")
            assert open_chat(pet)["draft"] == "重开后继续"
            assert act(pet, "open")["visible"]
            assert act(pet, "active")["version"] == 2
            assert act(pet, "recall")["use_preview"]
            old = applied["status"]
            settled(pet, lambda r: r["service_revision"] == old["revision"])
            control(pet, "pauseStream")
            service_scope = {key:old[key] for key in ("host_id", "owner_id")}
            fields = dict(**service_scope, expected_revision=old["revision"], draft=applied["draft"])
            checked_again = ipc(core, "service_review", **fields, request_key=uuid4().hex)
            key = uuid4().hex
            ipc(core, "service_apply", **fields, review_key=checked_again["request_key"], request_key=key)
            deadline = time.monotonic() + 30
            while ipc(core, "service_receipt", **service_scope, request_key=key)["state"] == "applying":
                assert time.monotonic() < deadline
                time.sleep(.1)
            current = ipc(core, "service_status", **service_scope)
            assert current["state"] == "ready" and old["revision"] != current["revision"]
            assert current["applied"]["grant"] == old["applied"]["grant"]
            control(pet, "resumeStream")
            settled(pet, lambda r: not r["use_preview"] and r["service_revision"] == current["revision"])
            assert len(endpoint.requests) == 3
            report["same_grant_new_revision"] = True
            # External disk revision after review. Re-read without changing the active grant.
            settings(pet, "open")
            settings(pet, "review")
            route_file = core/"live-route.json"
            route_file.write_bytes(route_file.read_bytes()+b" ")
            drift = settings(pet, "refresh")
            assert not drift["apply_enabled"] and drift["status"]["state"] == "configuration_changed"
            report["disk_change"] = guide(pet, "文字服务…")["guide"]
            assert "核对" in report["disk_change"] and not memory(pet)["use_preview"]
            settings(pet, "review")
            settings(pet, "apply")
            settings(pet, "close")
            inspect(pet, lambda r: not r["busy"] and not r["guide"])
            # Only the isolated runtime receives this synthetic, intentionally mismatched source.
            settings(pet, "open")
            assert settings(pet, "disable")["status"]["state"] == "disabled"
            assert "停用" in guide(pet, "文字服务…")["guide"]
            shadow = core/"live-runtime"/applied["status"]["applied"]["grant"]/"dsh"/".credentials.yaml"
            shadow.write_text(f"version: 1\nrefs:\n  {REF}: shadow-fixture\n")
            shadow.chmod(0o600)
            settings(pet,"review")
            assert settings(pet,"apply")["status"]["state"] == "credential_source_mismatch"
            mismatch = inspect(pet, lambda r: "本机连接" in r["guide"])
            assert "凭据来源不匹配" in mismatch["mode"] and not mismatch["guide_action"]
            report["credential_source_mismatch"] = mismatch["guide"]
            shadow.unlink()
            settings(pet,"review")
            assert settings(pet,"apply")["status"]["state"] == "ready"
            settings(pet,"close")
            profile(pet,"new")
            save_fields(pet, dict(display_name="风筝", description="另一合成角色", language="zh"))
            guide(pet, "新建会话")
            control(pet, "guide")
            switched = inspect(pet, lambda r: r["send_enabled"] and r["scope"]["character_id"] != scope["character_id"])
            assert switched["draft"] == "" and not act(pet, "open")["can_view"]
            pids = resident(opts, pet, core, endpoint, report) if opts.seconds else set()
        for pid in pids:
            asyncio.run(gone(pid))
        events = [json.loads(s) for s in (opts.output/"reopened/native.jsonl").read_text().splitlines()]
        assert events[-1]["returncode"] == 0
        report["exit_timers"] = next(r["timer_count"] for r in reversed(events) if r["kind"] == "workshop_shutdown")
        assert report["exit_timers"] == 0
        with launch("without-key", {}) as pet:
            missing = inspect(pet, lambda r: "本机连接" in r["guide"])
            assert not missing["guide_action"] and "缺少凭据" in missing["mode"]
            report["credential_missing"] = missing["guide"]
        shutil.copyfile(core/"core.sqlite", opts.output/"qa.sqlite")
        save(opts.output/"loopback-bodies.json", endpoint.requests)
        core = Path(tmp)/"other-core"
        core.mkdir()
        with launch("other-core", {}) as pet:
            empty = guide(pet, "新建角色…")
            assert not empty["scope"] and not empty["draft"]
            other = settings(pet, "open")
            assert not other["draft"]["model"] and not other["status"]["applied"]
            assert not memory(pet)["can_view"]
            report["other_core"] = empty["guide"]
        assert len(endpoint.requests) == 3 and not endpoint.discovery_requests
        report.update(loopback_posts=len(endpoint.requests), real_provider_requests=0)
        for name in ("guide.png", "draft.png", "accepted.png"):
            shutil.copyfile(ui / name, opts.output / name)
        save(opts.output/"summary.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    parser.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    opts = parser.parse_args()
    opts.mode = "resident" if opts.seconds else "functional"
    run(opts)
