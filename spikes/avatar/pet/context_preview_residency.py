"""Measure the visible A6 preview using the native receipt and A5 resource probes."""

import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import plistlib
import shutil
from statistics import median
import tempfile
import time
from unittest.mock import patch

from evidence import FULL_RESIDENCY_SECONDS
from context_preview_acceptance import basis, save, user_turn
from memory_acceptance import act, choose, control, inspect, ipc, open_chat, seed, settled, review
from quick_chat import QuickChat
from quick_chat_acceptance import send_from_field
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import Recording
from m0.tests.integration import gone, ready
from m0.tests.provider import provider


def visible(window):
    return window["visible"] and window["on_space"] and not window["occluded"]


def audit(out):
    raw = [json.loads(line) for line in (out / "native.jsonl").read_text().splitlines()]
    start, *samples, end = map(json.loads, (out / "resources.jsonl").read_text().splitlines())
    assert start["kind"] == "start" and end["kind"] == "measurement_end" and end["elapsed_s"] >= FULL_RESIDENCY_SECONDS

    def ms(row):
        return datetime.fromisoformat(row["utc"]).timestamp() * 1000

    pid = start["renderer_pid"]
    assert {r["pid"] for r in raw if r.get("pid")} == {pid}
    during = [r for r in raw if ms(start) - 1 <= r["wall_ms"] <= ms(end) + 1]
    windows = [r for r in during if r["kind"] == "window"]
    win = start["window_number"]
    assert all(visible(w) and w["renderer_pid"] == pid and w["window_number"] == win for w in windows)
    inspections = [w for w in windows if w["event"] == "inspect"]
    traces = [r for r in during if r["kind"] == "workshop_trace"]
    links = []
    for sample, w, t in zip(samples, inspections, traces, strict=True):
        lag = ms(sample) - w["wall_ms"]
        assert 0 <= lag < 5000 and t["seq"] < w["seq"] and sample["kind"] == "sample"
        assert sample["window_number"] == win and sample["processes"]["renderer"]["pid"] == pid
        assert sample["visible"] and sample["poll"] == t["snapshot"]["poll"] and not sample["dropped"]
        links.append(
            dict(sample_utc=sample["utc"], window_seq=w["seq"], trace_seq=t["seq"], lag_ms=round(lag, 3))
        )
    reads = [s["poll"]["reads"] for s in samples]
    assert reads[0] > 0 and all(a < b for a, b in zip(reads, reads[1:]))
    assert all(s["follow_timer"] and s["pet_panels"] == 1 for s in samples)
    assert sum(r["kind"] == "process_started" for r in raw) == 1
    (shutdown,) = [r for r in raw if r["kind"] == "workshop_shutdown"]
    assert (
        shutdown["timer_count"] == 0
        and not shutdown["snapshot"]["active_timers"]
        and not shutdown["snapshot"]["dropped"]
    )
    assert raw[-1]["kind"] == "process_ended" and raw[-1]["returncode"] == 0
    pids = {p["pid"] for s in samples for p in s["processes"].values()}
    pids.update(p for r in raw if r["kind"] == "webkit_processes" for p in r["services"].values())
    for pid_to_check in pids:
        asyncio.run(gone(pid_to_check))
    save(out / "window-links.json", links)
    resources = {}
    for role in set.union(*(set(s["processes"]) for s in samples)):
        group = [s["processes"][role] for s in samples if role in s["processes"]]
        if role != "dsh":
            assert len(group) == len(samples)
        assert len({row["pid"] for row in group}) == 1
        resources[role] = {
            k: {"median": round(median(row[k] for row in group), 3), "peak": max(row[k] for row in group)}
            for k in ("cpu_pct", "rss_mib")
        }
    return dict(
        start=start["utc"],
        end=end["utc"],
        elapsed_s=end["elapsed_s"],
        renderer_pid=pid,
        window_number=win,
        samples=len(samples),
        visible_window_records=len(windows),
        reads=[reads[0], reads[-1]],
        min_read_step=min(b - a for a, b in zip(reads, reads[1:])),
        max_lag_ms=max(l["lag_ms"] for l in links),
        **({k: end[k] for k in ("memory_requests", "basis_reads", "memory_peak", "memory_in_flight",
                                 "basis_read_delta", "memory_request_delta")} if "memory_requests" in end else {}),
        chat_timer_samples=len(samples),
        follow_timer_samples=len(samples),
        animation_timer_peak=max(int(s["active_timers"]) for s in samples),
        poll_peak=max(s["poll"]["peak_in_flight"] for s in samples),
        resources=resources,
        trace_dropped=0,
        exit_timers=0,
        renderer_exit=0,
        remaining_owned_pids=[],
    )


def run(opts):
    os.umask(0o077)
    out = opts.output
    out.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial")
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a6r-", dir="/tmp") as tmp, ExitStack() as stack:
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
        calls = Counter()
        original = QuickChat.memory_call

        def count(bridge, method, item):
            calls[method] += 1
            return original(bridge, method, item)

        stack.enter_context(patch.object(QuickChat, "memory_call", count))
        binary = build(args, out / "build")
        core = args.core_state
        with owned_host(args):
            asyncio.run(ready(core))
            char = ipc(core, "character_create", profile={"display_name": "常驻角色"})["character_id"]
            conv = ipc(core, "conversation_create", character_id=char)
            scope = {k: conv[k] for k in ("character_id", "conversation_id")}
            sid = seed(core, scope, "我的工作日是周一")
            cid = ipc(core, "memory_extract", character_id=char, source_event_id=sid, allow=True)[
                "candidate_id"
            ]
            review(core, char, cid, "accept")
            with session(args, binary, Catalog(root / "assets"), out / "native.jsonl") as pet:
                open_chat(pet)
                scope = choose(pet, "常驻角色")["scope"]
                before = pet.window("restore", "restored")
                initial = pet.trace()
                save(out / "preflight.json", dict(window=before, poll=initial["poll"]))
                assert visible(before), "owned pet is occluded or off Space"
                text = "cognitive:resident 我的工作日是哪天？"
                gate = endpoint.hold(text)
                try:
                    send_from_field(pet, text)
                    op = inspect(pet, lambda r: r["cancel_enabled"])["operation"]
                    v, ack = visual(pet, op, "speaking")
                    after = pet.window()
                    trace = pet.trace()
                    save(
                        out / "preflight.json",
                        dict(
                            before=before,
                            after=after,
                            poll_before=initial["poll"],
                            poll_after=trace["poll"],
                            visual=v,
                            ack=ack,
                        ),
                    )
                    assert visible(after) and after["image_digest"] == v["digest"] != before["image_digest"]
                    assert trace["poll"]["reads"] > initial["poll"]["reads"]
                finally:
                    gate.set()
                inspect(pet, lambda r: "回复　preview 工作日：周一" in r["history"] and not r["operation"])
                turn = user_turn(core, scope, text)
                assert "工作日：周一" in basis(pet, turn, "事实 · v1")
                act(pet, "open")
                detail = act(pet, "active")
                assert sid in detail["evidence"] and detail["version"] == 1
                window = pet.window("restore", "restored")
                assert visible(window) and window["window_number"] == before["window_number"]
                baseline = calls.copy()
                assert baseline["turn_memory_context"] == 1
                with (out / "resources.jsonl").open("x") as stream:
                    rec = Recording(opts, stream)
                    rec.started = time.monotonic()
                    rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"])
                    while True:
                        rec.sample(pet, core)
                        # Recording.sample just requested this exact native inspection.
                        w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
                        assert visible(w) and w["window_number"] == window["window_number"]
                        row = settled(pet)
                        assert (
                            row["window"] == detail["window"]
                            and row["calls"] == detail["calls"]
                            and row["in_flight"] == 0
                        )
                        assert row["peak"] == 1 and sid in row["evidence"] and calls == baseline
                        chat = control(pet, "inspect")
                        assert chat["visible"] and chat["timer"] and "本机认知预览" in chat["mode"]
                        remaining = rec.started + FULL_RESIDENCY_SECONDS - time.monotonic()
                        if remaining <= 0:
                            break
                        time.sleep(min(30, remaining))
                    rec.log(
                        "measurement_end",
                        elapsed_s=time.monotonic() - rec.started,
                        basis_read_delta=0, memory_request_delta=0,
                        memory_requests=row["calls"],
                        basis_reads=calls["turn_memory_context"],
                        memory_peak=row["peak"],
                        memory_in_flight=row["in_flight"],
                    )
                pet.quit()
    meta.update(audit(out), status="passed")
    save(out / "summary.json", meta)
    print(out / "summary.json", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    run(cli.parse_args())
