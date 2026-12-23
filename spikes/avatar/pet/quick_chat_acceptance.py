"""A3 control-driven native window, Core history, player and residency acceptance."""

import argparse
import asyncio
from contextlib import ExitStack
import json
import os
import plistlib
from pathlib import Path
import shutil
import tempfile
import time

from evidence import FULL_RESIDENCY_SECONDS
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import Recording, utc
from workshop_residency_report import native_epoch
from aetheria_m0.__main__ import request
from aetheria_m0.host import SOCKET
from m0.tests.integration import gone, ready
from m0.tests.provider import provider


def control(pet, action, **fields):
    return pet.send({"chat": action, **fields},
                    lambda r: r["kind"] == "chat_probe" and r["action"] == action)


def inspect(pet, check):
    deadline = time.monotonic() + 12
    while True:
        row = control(pet, "inspect")
        if check(row):
            return row
        if time.monotonic() >= deadline:
            raise AssertionError(row)


def open_chat(pet):
    pet.runtime.actions.append({"chat": "open"})
    return inspect(pet, lambda r: r["visible"] and not r["busy"])


def ipc(core, method, **fields):
    return asyncio.run(request(core, method, **fields))


def choose(pet, who, title=None):
    control(pet, "character", title=who)
    inspect(pet, lambda r: not r["busy"] and r["character"] == who)
    if title:
        control(pet, "conversation", title=title)
    control(pet, "bind" if title else "create")
    return inspect(pet, lambda r: not r["busy"] and r["heading"].startswith(who) and r["send_enabled"])


def send_from_field(pet, text):
    row = control(pet, "input", text=text)
    assert row["draft"] == text, row
    control(pet, "doubleSend")


def held_turn(pet, endpoint, text):
    # Hold the actual provider before its first delta so Core can acknowledge
    # the thinking image (including the work clip's return to serious).
    thinking = endpoint.hold(text, before_text=True)
    speaking = endpoint.hold(text)
    send_from_field(pet, text)
    op = inspect(pet, lambda r: bool(r["operation"]))["operation"]
    row, _ = visual(pet, op, "thinking")
    assert row["player"]["selection"] == "认真"
    thinking.set()
    return op, speaking


def history(core, scope):
    return ipc(core, "conversation_history", **scope)["items"]


def assert_history(pet, core, scope, texts):
    rows = history(core, scope)
    assert [r["content"] for r in rows if r["kind"] == "user"] == texts
    messages = [("我" if r["kind"] == "user" else "回复") + "　" + r["content"] + "\n\n"
                for r in rows if r["kind"] in ("user", "assistant")]
    inspect(pet, lambda r: r["history"] == "".join(messages) and r["status"] == "已连接")


def exercise(args, opts, endpoint, binary, catalog, rec):
    core = args.core_state
    chars = [ipc(core, "character_create", profile={"display_name": label})["character_id"]
             for label in ("鲸鲸", "星星")]
    first = ipc(core, "conversation_create", character_id=chars[0])
    a = {k: first[k] for k in ("character_id", "conversation_id")}
    checks = []
    with session(args, binary, catalog, opts.output / "chat.jsonl") as pet:
        initial = open_chat(pet)
        assert open_chat(pet)["window"] == initial["window"] and initial["windows"] == 1
        assert not control(pet, "hide")["visible"]
        assert open_chat(pet)["window"] == initial["window"]
        assert choose(pet, "鲸鲸", f"会话 {first['number']}")["scope"] == a
        idle = pet.window()["image_digest"]
        assert control(pet, "compose")["draft"] == "你\n"
        assert history(core, a) == []
        checks.append("menu_singleton_select_marked_text_newline")
        for i, text in enumerate(("你好", "再聊一轮")):
            op, gate = held_turn(pet, endpoint, text)
            live = inspect(pet, lambda r: r["cancel_enabled"] and r["history"].endswith("回复　synthetic"))
            assert live["operation"] == op
            assert ipc(core, "get", **a, operation=op)["response"] is None
            row, ack = visual(pet, op, "speaking")
            assert ack["conversation_id"] == a["conversation_id"] and row["digest"] != idle
            assert row["generation"] == ack["generation"]
            gate.set()
            row, _ = visual(pet, op, "idle")
            assert row["digest"] == idle
            assert_history(pet, core, a, ["你好", "再聊一轮"][:i+1])
        checks.append("two_turns_partial_final_history_image_receipts")
        old, gate = held_turn(pet, endpoint, "remember:A专属")
        live = inspect(pet, lambda r: r["cancel_enabled"] and "confirmed:A专属" in r["history"])
        assert live["operation"] == old
        _, prior = visual(pet, old, "speaking")
        b = choose(pet, "星星")["scope"]
        fence = pet.runtime.sequence
        assert b["character_id"] == chars[1] and ipc(core, "get", **a, operation=old)["turn_state"] == "running"
        gate.set()
        send_from_field(pet, "B专属")
        displayed = inspect(pet, lambda r: "synthetic reply" in r["history"])
        assert "A专属" not in displayed["history"]
        assert ipc(core, "get", **a, operation=old)["turn_state"] == "completed"
        new_op = next(r["operation"] for r in history(core,b) if r["kind"] == "user")
        _, switched = visual(pet, new_op, "idle")
        assert switched["generation"] > prior["generation"] and switched["conversation_id"] == b["conversation_id"]
        assert all(r.get("operation") != old for r in pet.runtime.recent(fence)
                   if r["kind"] in ("workshop_ack", "workshop_visual"))
        checks.append("switch_retires_generation_without_cancelling")
        gate = endpoint.hold("取消这轮")
        send_from_field(pet, "取消这轮")
        op = inspect(pet, lambda r: r["cancel_enabled"])["operation"]
        pet.window("still", "still")
        assert ipc(core, "get", **b, operation=op)["turn_state"] == "running"
        pet.window("still", "still")
        pet.select("惊讶", False)
        assert ipc(core, "get", **b, operation=op)["turn_state"] == "running"
        resume_seq = pet.runtime.sequence
        pet.runtime.actions.append("workshop_resume")
        visual(pet, op, "speaking", after=resume_seq)
        closed = control(pet, "close")
        assert not closed["visible"] and not closed["timer"]
        reopened = open_chat(pet)
        assert reopened["scope"] == b and reopened["cancel_enabled"]
        control(pet, "cancel")
        inspect(pet, lambda r: "已取消回复" in r["history"] and not r["cancel_enabled"])
        assert ipc(core, "get", **b, operation=op)["turn_state"] == "cancelled"
        gate.set()
        checks.append("stop_manual_resume_close_reopen_cancel")
        # Core rejects the input at its normal 4000-codepoint admission limit.
        draft = "字" * 4001
        send_from_field(pet, draft)
        inspect(pet, lambda r: r["draft"] == draft and "草稿已保留" in r["notice"])
        # Temporarily disconnect only the synthetic Host's socket, keeping the generation and data intact.
        socket = core / SOCKET
        offline = socket.with_suffix(".offline")
        socket.rename(offline)
        try:
            inspect(pet, lambda r: not r["send_enabled"] and "重试" in r["status"])
        finally:
            offline.rename(socket)
        control(pet, "retry")
        inspect(pet, lambda r: r["send_enabled"] and r["draft"] == draft)
        send_from_field(pet, "恢复发送")
        inspect(pet, lambda r: r["draft"] == "" and "恢复发送" in r["history"] and r["status"] == "已连接")
        checks.append("submit_failure_draft_offline_retry")
        pet.quit()
    # Start a fresh launcher bridge and renderer without passing any identity flags.
    args.character, args.conversation = "local-avatar", None
    with session(args, binary, catalog, opts.output / "relaunch.jsonl") as pet:
        opened = open_chat(pet)
        assert opened["scope"] == b and "恢复发送" in opened["history"]
        ipc(core, "conversation_archive", **b)
        inspect(pet, lambda r: not r["send_enabled"] and "归档" in r["status"])
        chosen = choose(pet, "鲸鲸", f"会话 {first['number']}")
        assert chosen["scope"] == a and "A专属" in chosen["history"]
        checks.append("restart_revalidate_archived_reselect")
        endpoint.responder = lambda text, archive: "晚安，明天见。"
        control(pet, "input", text="说句晚安")
        for _ in range(2):
            assert control(pet, "onlyCurrent")["draft"] == "只看本条。说句晚安"
        control(pet, "send")
        inspect(pet, lambda r: "晚安，明天见。" in r["history"] and r["status"] == "已连接" and not r["draft"])
        assert endpoint.archives["只看本条。说句晚安"]["turns"] == []
        before = len(endpoint.requests)
        send_from_field(pet, "暂停主动陪伴一小时")
        inspect(pet, lambda r: "主动陪伴已关闭" in r["history"])
        assert len(endpoint.requests) == before
        checks.append("current_only_and_local_pause_receipt")
        if opts.seconds:
            rec.started = time.monotonic()
            rec.log("start", seconds=opts.seconds, renderer_pid=pet.process.pid)
            while True:
                rec.sample(pet, core)
                row = control(pet, "inspect")
                assert row["timer"] and row["windows"] == 1 and row["scope"] == a and row["send_enabled"]
                remaining = rec.started + opts.seconds - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(30, remaining))
            rec.log("measurement_end", elapsed_s=time.monotonic()-rec.started)
        pet.quit()
    return checks


def run(opts):
    os.umask(0o077)
    opts.output.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial", started=utc(), requested_s=opts.seconds)
    report = opts.output / "summary.json"
    report.write_text(json.dumps(meta, indent=2))
    with (tempfile.TemporaryDirectory(prefix="a3-") as tmp, ExitStack() as stack,
          (opts.output / "resources.jsonl").open("x") as stream):
        root = Path(tmp)
        # Keep the long-running panel clear of short native fixtures, as in A2.
        x = .04 if opts.seconds else .97
        placement = {"width": 186, "x": x, "y": .02}
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": placement}))
        args = parser().parse_args(["--state", tmp, "--core-state", str(root / "core"), "--start-host", "dsh"])
        endpoint = stack.enter_context(provider())
        args.probe, args.node, args.dsh, args.provider_port = True, opts.node, opts.dsh, endpoint.server_port
        synthetic_art(stack)
        binary = build(args, opts.output / "build")
        rec = Recording(opts, stream)
        with owned_host(args) as host:
            asyncio.run(ready(args.core_state))
            children = ipc(args.core_state, "status")
            checks = exercise(args, opts, endpoint, binary, Catalog(root/"assets"), rec)
            ipc(args.core_state, "stop")
            assert host.wait(timeout=15) == 0
        pids = rec.pids | {children[k] for k in ("host_pid","core_pid","dsh_pid")}
        meta["epochs"] = []
        for name in ("chat", "relaunch"):
            rows = [json.loads(line) for line in (opts.output/(name+".jsonl")).read_text().splitlines()]
            meta["epochs"].append(native_epoch(rows))
            assert rows[-1]["kind"] == "process_ended" and rows[-1]["returncode"] == 0
            pids.add(rows[-1]["pid"])
            for row in rows:
                if row["kind"] == "webkit_processes":
                    pids.update(row["services"].values())
                if row["kind"] == "health":
                    pids.update(row[k] for k in ("host_pid", "core_pid", "dsh_pid") if row.get(k))
            shutdown, = [r for r in rows if r["kind"] == "workshop_shutdown"]
            assert shutdown["timer_count"] == 0 and not shutdown["snapshot"]["active_timers"]
        for pid in pids:
            asyncio.run(gone(pid))
    if opts.seconds:
        measurements = [json.loads(line) for line in (opts.output / "resources.jsonl").read_text().splitlines()]
        elapsed = measurements[-1]["elapsed_s"]
        assert elapsed >= opts.seconds
        samples = [row for row in measurements if row["kind"] == "sample"]
        meta.update(elapsed_s=elapsed, samples=len(samples), rss_peak_mib={
            role: max(row["processes"][role]["rss_mib"] for row in samples)
            for role in ("renderer", "host", "core", "dsh")})
    meta.update(status="passed", checks=checks, ended=utc(), remaining_owned_pids=[], renderer_exits=[0,0])
    report.write_text(json.dumps(meta, indent=2)+"\n")
    print(report, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--node", default=shutil.which("node"))
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--seconds", type=int, choices=(0, FULL_RESIDENCY_SECONDS, 1800), default=0)
    run(cli.parse_args())
