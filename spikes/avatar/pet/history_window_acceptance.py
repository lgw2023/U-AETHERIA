"""A18 scoped Core fixture and actual QuickChat controls. All traffic is local."""
import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import time
from threading import Event
from unittest.mock import patch

import quick_chat
from evidence import FULL_RESIDENCY_SECONDS
from aetheria_m0.store import Store
from history_window_fixture import audit, fixture
from memory_acceptance import act, memory, settled
from quick_chat_acceptance import control, held_turn, inspect, ipc, open_chat
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from m0.tests.integration import gone, ready
from m0.tests.provider import provider


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def scope_fields(scope):
    return dict(character_id=scope.character_id, conversation_id=scope.conversation_id)


def nav(pet, action):
    before = control(pet, "inspect")
    control(pet, action)
    return inspect(pet, lambda r: r["page_reads"] > before["page_reads"])


def bounds(row):
    assert row["limits"] == [2, 20, 120 * 1024, 256 * 1024]
    assert row["pages"] <= 2 and len(row["focus"]) <= 20 and row["committed_bytes"] <= 256 * 1024
    assert len(row["turns"]) <= 41 and row["source_count"] <= 40
    assert row["turn_pins"] <= 1 and row["source_pins"] <= 1
    if "page_sizes" in row:
        assert len(row["page_sizes"]) == row["pages"]
        assert all(p["rows"] <= 20 and p["bytes"] <= 120 * 1024 for p in row["page_sizes"])
        assert row["text_bytes"] <= 256 * 1024 + 8000 * 4 + len("回复　".encode())


def cash(core):
    with closing(sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True)) as db:
        return [db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
                for name in ("operations", "live_admissions", "conversation_history")]


def full_menus(pet, out, manifest):
    page = nav(pet, "older")
    bounds(page)
    assert len(page["turns"]) == page["source_count"] == 40
    control(pet, "turn", index=0)
    pinned = control(pet, "inspect")["selected_turn"]
    act(pet, "open")
    options = settled(pet)["sources"]
    assert len(options) == 41
    source = options[1]
    memory(pet, "source", index=1)
    # Read a third page while the viewport remains on the most recent record.
    # The selected turn and source leave both cached pages.
    page = nav(pet, "older")
    bounds(page)
    options = settled(pet)["sources"]
    assert page["focus"] == manifest[-60:-40] and page["selected_turn"] == pinned
    assert len(page["turns"]) == 41 and page["turn_pins"] == 1
    assert page["source_count"] == 40 and page["source_pins"] == 1 and len(options) == 42
    assert options.count(source) == 1
    save(out/"capacity.json", dict(page_sizes=page["page_sizes"], committed_bytes=page["committed_bytes"],
         turns=len(page["turns"]), sources=page["source_count"], source_menu=len(options),
         selected_turn=pinned, selected_source=source))
    memory(pet, "close")


def first_pages(pet, cases, out, endpoint, core, counts):
    first = []
    for scope, manifest in cases:
        baseline = counts["conversation_history_window"]
        control(pet, "character", id=scope.character_id)
        inspect(pet, lambda r: not r["busy"] and r["character_id"] == scope.character_id)
        control(pet, "conversation", id=scope.conversation_id)
        started = time.perf_counter()
        control(pet, "bind")
        row = inspect(pet, lambda r: r["send_enabled"] and r["scope"] == scope_fields(scope) and r["pages"] == 1)
        binding_ms = (time.perf_counter()-started)*1000
        assert counts["conversation_history_window"] == baseline + 1
        if len(manifest) == 5:
            assert row["focus"] == manifest[-2:]
            mark = control(pet, "readSelection", seq=manifest[-1], text="字节边界 4")
            assert mark["anchor"]["seq"] == manifest[-1] and mark["copied"] == "字节边界 4"
            for direction, expected in (("older", manifest[2:3]), ("older", manifest[:2]), ("newer", manifest[2:4])):
                partial = nav(pet, direction)
                bounds(partial)
                assert partial["focus"] == expected and partial["anchor"] == mark["anchor"], (direction, expected, partial["focus"], mark["anchor"], partial["anchor"])
                assert -partial["anchor_line_height"] < partial["anchor_line_y"] < partial["anchor_line_height"]
                assert partial["selected_text"] == mark["copied"]
            assert partial["displayed"] == manifest[2:] and sum(p["rows"] for p in partial["page_sizes"]) == 3
            save(out/"overlap.json", dict(before=mark["anchor"], after=partial["anchor"], displayed=partial["displayed"],
                                          page_sizes=partial["page_sizes"], text_bytes=partial["text_bytes"],
                                          first_character=partial["viewport_first"], anchor_index=partial["anchor_index"],
                                          line_y=partial["anchor_line_y"], line_height=partial["anchor_line_height"]))
            continue
        assert row["focus"] == manifest[-20:]
        if manifest:
            visible = len(manifest)-20 if len(manifest) == 93 else max(i for i in range(len(manifest)) if i % 3 != 2)
            assert f"合成 {len(manifest)}/{visible} 👩🏽‍💻 é\n第二行" in row["history"]
        else:
            assert row["history"] == ""
        bounds(row)
        first.append(dict(size=len(manifest), calls=1, elapsed_ms=row["page_ms"],
                          binding_to_display_ms=binding_ms, rows=len(row["focus"]),
                          text_bytes=row["committed_bytes"], text=row["history"]))
        if len(manifest) == 93:
            full_menus(pet, out, manifest)
        if len(manifest) == 43:
            for _ in range(2):
                row = nav(pet, "older")
                bounds(row)
            assert row["focus"] == manifest[:3] and not row["older"]
            row = nav(pet, "newer")
            assert row["focus"] == manifest[3:23]
            assert nav(pet, "latest")["focus"] == manifest[-20:]
    save(out / "first-pages.json", first)
    assert len(endpoint.requests) == 0
    scope, ids = cases[-1]
    before = cash(core)
    row = nav(pet, "older")
    assert row["focus"] == ids[-40:-20]
    selection = control(pet, "readSelection", seq=ids[-39], text="👩🏽‍💻 é\n第二行")
    assert selection["copied"] == selection["selected_text"] == "👩🏽‍💻 é\n第二行"
    for direction in ("older", "newer", "newer", "older"):
        row = nav(pet, direction)
        bounds(row)
        if direction == "older" and row["focus"] == ids[-60:-40]:
            assert row["anchor"] == selection["anchor"] and row["selected_text"] == selection["selected_text"]
    assert row["focus"] == ids[-40:-20]
    assert before == cash(core) and len(endpoint.requests) == 0
    # Both the old turn and the chosen source survive eviction.
    control(pet, "turn", index=0)
    selected = control(pet, "inspect")["selected_turn"]
    control(pet, "persona_basis")
    inspect(pet, lambda r: "本回合" in r["basis"])
    for _ in range(3):
        row = nav(pet, "older")
    assert row["selected_turn"] == selected and "本回合" in row["basis"]
    nav(pet, "latest")
    nav(pet, "older")
    act(pet, "open")
    sources = settled(pet)["sources"]
    index, = [i for i, title in enumerate(sources) if title.endswith("我的工作日是周一")]
    memory(pet, "source", index=index)
    extracted = act(pet, "extract")
    assert extracted["target"]
    memory(pet, "draft", text="保留旧来源待审草稿")
    for _ in range(3):
        nav(pet, "older")
    detail = settled(pet)
    assert detail["target"] == extracted["target"] and detail["draft"] == "保留旧来源待审草稿"
    assert any(t.endswith("我的工作日是周一") for t in detail["sources"])
    assert len(detail["sources"]) <= 42
    memory(pet, "close")
    return scope


def read_while_live(pet, endpoint, scope, core, out):
    old = control(pet, "inspect")
    baseline = old["page_reads"]
    op, gate = held_turn(pet, endpoint, "A18 旧页发送")
    try:
        active = inspect(pet, lambda r: r["cancel_enabled"] and r["operation"] == op)
        assert active["history"] == old["history"] and active["page_reads"] == baseline
        image, ack = visual(pet, op, "speaking")
        assert image["digest"] == pet.window()["image_digest"]
        assert image["command_id"] == ack["command_id"] and ack["stages"][-1] == "completed"
    finally:
        gate.set()
    after = inspect(pet, lambda r: not r["operation"] and "有新消息" in r["page_status"])
    assert after["anchor"] == old["anchor"] and after["history"] == old["history"]
    fresh = nav(pet, "latest")
    result = ipc(core, "get", operation=op, **scope_fields(scope))
    assert result["turn_state"] == "completed" and fresh["history"].count("回复　" + result["response"]) == 1
    nav(pet, "older")
    op2, gate2 = held_turn(pet, endpoint, "A18 旧页取消")
    try:
        visual(pet, op2, "speaking")
        pet.window("still", "still")
        pet.window("still", "still")
        pet.select("惊讶", False)
        marker = pet.runtime.sequence
        pet.runtime.actions.append("workshop_resume")
        visual(pet, op2, "speaking", after=marker)
        control(pet, "cancel")
        inspect(pet, lambda r: not r["operation"])
        assert ipc(core, "get", operation=op2, **scope_fields(scope))["turn_state"] == "cancelled"
    finally:
        gate2.set()
    save(out / "preflight.json", dict(anchor_before=old["anchor"], anchor_after=after["anchor"],
                                       visual=image, receipt=ack, operation=op, cancel=op2))
    return nav(pet, "latest")


def late_pages(pet, endpoint, core, cases, out):
    scope, _ = cases[-1]
    other, _ = next(case for case in cases if len(case[1]) == 7)
    fixed = nav(pet, "older")
    endpoint.responder = lambda text, archive: "独立客户端的已提交全文"
    operation = "peer-"+scope.conversation_id
    ipc(core, "submit", **scope_fields(scope), operation=operation, text="另一客户端提交")
    changed = inspect(pet, lambda r: "有新消息" in r["page_status"] and not r["operation"]
                      and ipc(core, "get", operation=operation, **scope_fields(scope))["turn_state"] == "completed")
    assert (changed["anchor"], changed["history"], changed["page_reads"]) == (fixed["anchor"], fixed["history"], fixed["page_reads"])
    latest = nav(pet, "latest")
    reply = ipc(core, "get", operation=operation, **scope_fields(scope))["response"]
    assert reply == "独立客户端的已提交全文" and latest["history"].count("回复　"+reply+"\n\n") == 1
    assert latest["history"].count("我　另一客户端提交\n\n") == 1
    fixed = nav(pet, "older")
    control(pet, "input", text="旧会话草稿")
    ipc(core, "conversation_rename_receipted", **scope._asdict(), expected_metadata_revision=1,
        request_key="a18-title", title="保持旧页", expected_permission_version=1)
    renamed = inspect(pet, lambda r: "保持旧页" in r["heading"])
    assert renamed["page_reads"] == fixed["page_reads"] and renamed["anchor"] == fixed["anchor"]
    entered, release = Event(), Event()
    original = quick_chat.QuickChat.call
    received = []

    def delayed(bridge, method, body):
        result = original(bridge, method, body)
        if method == "chat_snapshot" and body.get("read") == "older" and not entered.is_set():
            received.append(result["page"]["as_of"])
            entered.set()
            assert release.wait(10)
        return result

    for change in ("close", "bind"):
        if change == "bind":
            control(pet, "character", id=other.character_id)
            inspect(pet, lambda r: not r["busy"] and r["character_id"] == other.character_id)
            control(pet, "conversation", id=other.conversation_id)
        entered.clear()
        release.clear()
        with patch.object(quick_chat.QuickChat, "call", delayed):
            control(pet, "older")
            try:
                assert entered.wait(4)
                control(pet, "older")
                control(pet, change)
                if change == "close":
                    pet.runtime.actions.append({"chat":"open"})
            finally:
                release.set()
            target = scope if change == "close" else other
            row = inspect(pet, lambda r: r["visible"] and r["scope"] == scope_fields(target)
                          and r["pages"] == 1 and r["send_enabled"])
            assert row["draft"] == ("旧会话草稿" if change == "close" else "")
            assert len(row["focus"]) == (20 if change == "close" else 7)
    save(out/"late-pages.json", dict(retired=received, rename_anchor=renamed["anchor"], single_flight=True,
                                     peer_operation=operation, peer_anchor=changed["anchor"], peer_idle_page_reads=0))


def measure(pet, endpoint, core, out, counts, seconds, connection=None, read_search=None):
    prior = nav(pet, "older")
    window = pet.window()
    baseline = counts.copy() if counts is not None else None
    usage = cash(core)
    http = len(endpoint.requests)
    status = ipc(core, "status")
    services = pet.wait(lambda r: r["kind"] == "webkit_processes" and len(r["services"]) == 3)["services"]
    pids = dict(launcher=os.getpid(), renderer=pet.process.pid, **services,
                **{name: status[name + "_pid"] for name in ("host", "core", "dsh")})
    assert len(set(pids.values())) == len(pids)
    if connection:
        supervisor = connection.state()
        pids.update(launcher=supervisor["launcher"], bootstrap=supervisor["pid"])
    start = None
    first = pet.trace()["poll"]["reads"]
    samples = []
    with (out / "samples.jsonl").open("x") as stream:
        while True:
            row = control(pet, "inspect")
            frame = pet.window()
            trace = pet.trace()
            bounds(row)
            assert (row["visible"] and row["on_screen"] and row["on_space"] and row["unoccluded"]
                    and row["timer"] and row["window"] == prior["window"])
            assert frame["visible"] and not frame["occluded"] and frame["inside_work_area"] and frame["on_space"]
            assert frame["window_number"] == window["window_number"] and frame["renderer_pid"] == pet.process.pid
            assert row["anchor"] == prior["anchor"] and row["page_reads"] == prior["page_reads"]
            if counts is not None:
                assert counts["conversation_history_window"] == baseline["conversation_history_window"]
            assert len(endpoint.requests) == http and cash(core) == usage
            assert trace["poll"]["peak_in_flight"] == 1 and trace["dropped"] == 0
            latest_status = ipc(core, "status")
            assert all(latest_status[k + "_pid"] == pids[k] for k in ("host", "core", "dsh"))
            recent_services = next(r["services"] for r in reversed(pet.runtime.recent()) if r["kind"] == "webkit_processes")
            assert recent_services == services
            if connection:
                supervisor = connection.state()
                assert supervisor["launcher"] == pids["launcher"] and supervisor["pid"] == pids["bootstrap"]
                subprocess.run([out/"visible-windows", str(frame["window_number"]),str(row["window"])],check=True)
            assert trace["poll"]["reads"] > (samples[-1]["poll"]["reads"] if samples else first-1)
            raw = subprocess.check_output(["ps", "-o", "pid=,pcpu=,rss=", "-p", ",".join(map(str,pids.values()))],text=True)
            processes = {int(pid): [float(cpu),int(rss)] for pid,cpu,rss in (line.split() for line in raw.splitlines())}
            checked = time.monotonic()
            if start is None:
                start = checked
            elapsed = checked - start
            sample = dict(utc=datetime.now(timezone.utc).isoformat(), elapsed=elapsed, pids=pids,
                          resources={k:processes[v] for k,v in pids.items()}, poll=trace["poll"], chat=row["window"],
                          pet=frame["window_number"], anchor=row["anchor"], reads=row["page_reads"],
                          pages=row["pages"], page_sizes=row["page_sizes"], text_bytes=row["text_bytes"],
                          turns=len(row["turns"]), sources=row["source_count"],
                          turn_pins=row["turn_pins"], source_pins=row["source_pins"],
                          committed_bytes=row["committed_bytes"], cached_images=trace["cached_images"],
                          expression_images=trace["expression_images"])
            if read_search:
                sample["search"] = read_search()
            samples.append(sample)
            print(json.dumps(sample), file=stream, flush=True)
            if elapsed >= seconds:
                break
            time.sleep(min(30, seconds-elapsed))
    assert samples[-1]["poll"]["reads"] > first
    save(out / "measurement-sealed.json", dict(first=samples[0], last=samples[-1], samples=len(samples),
        sha256=hashlib.sha256((out / "samples.jsonl").read_bytes()).hexdigest(), idle_history_reads=0))
    return set(pids.values()) - {os.getpid()}


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir()
    core = out / "core"
    core.mkdir()
    with closing(Store(core / "core.sqlite")) as store:
        cases = fixture(store, (0, 7, 43, 63, 93, 1000, 5, 10000))
        save(out / "core-pages.json", [audit(store, scope, manifest) for scope, manifest in cases])
    args = parser().parse_args(["--state", str(out), "--start-host", "dsh", "--core-state", str(core)])
    (out / "window.plist").write_bytes(plistlib.dumps({"top":True, "placement":{"width":186,"x":.02,"y":.02}}))
    counts = Counter()
    request = quick_chat.request

    async def counted(path, method, **fields):
        counts[method] += 1
        return await request(path, method, **fields)

    cleanup = set()
    with ExitStack() as stack:
        endpoint = stack.enter_context(provider())
        args.probe, args.node, args.dsh, args.provider_port = True, shutil.which("node"), opts.dsh, endpoint.server_port
        synthetic_art(stack)
        stack.enter_context(patch.object(quick_chat, "request", counted))
        binary = build(args, out / "build")
        with owned_host(args) as host:
            asyncio.run(ready(core))
            with session(args, binary, Catalog(out / "assets"), out / "native.jsonl") as pet:
                open_chat(pet)
                scope = first_pages(pet, cases, out, endpoint, core, counts)
                read_while_live(pet, endpoint, scope, core, out)
                if not opts.seconds:
                    late_pages(pet, endpoint, core, cases, out)
                if opts.seconds:
                    cleanup = measure(pet, endpoint, core, out, counts, opts.seconds)
                pet.quit()
            ipc(core, "stop")
            assert host.wait(timeout=15) == 0
    for pid in cleanup:
        asyncio.run(gone(pid))
    rows = (json.loads(line) for line in (out / "native.jsonl").read_text().splitlines())
    shutdown, = [r for r in rows if r["kind"] == "workshop_shutdown"]
    assert shutdown["timer_count"] == 0
    save(out / "summary.json", dict(provenance(), status="passed", seconds=opts.seconds,
         timers=shutdown["timer_count"], reaped=sorted(cleanup), calls=counts, loopback_http=len(endpoint.requests)))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--seconds", type=int, choices=(0, FULL_RESIDENCY_SECONDS, 1800), default=0)
    run(cli.parse_args())
