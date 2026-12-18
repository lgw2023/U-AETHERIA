"""Run AVA-A15 AppKit controls and a continuous visible residency with local DSH."""
import argparse
from collections import Counter
from contextlib import contextmanager
import os
from pathlib import Path
import time
from unittest.mock import patch

from evidence import FULL_RESIDENCY_SECONDS
from character_lifecycle_acceptance import create_source
from context_preview_acceptance import save
from context_preview_residency import audit, visible
from live_persona_acceptance import native
from persona_review_acceptance import chat_turn
from quick_chat import QuickChat
from quick_chat_acceptance import control, inspect, ipc
from workshop_acceptance import provenance
from workshop_residency import Recording
from m0.tests.provider import provider


def manage(pet, action="inspect", **fields):
    row = control(pet, "conversation_manager", conversation_manager=action, **fields)["conversation_manager"]
    deadline = time.monotonic() + 12
    while row["busy"] or row["history_busy"]:
        assert time.monotonic() < deadline, row
        row = control(pet, "conversation_manager", conversation_manager="inspect")["conversation_manager"]
    return row


@contextmanager
def measure_traffic():
    counts = Counter()
    original = QuickChat.conversation

    async def counted(chat, method, item):
        counts[method] += 1
        counts["in_flight"] += 1
        counts["peak"] = max(counts["peak"], counts["in_flight"])
        try:
            return await original(chat, method, item)
        finally:
            counts["in_flight"] -= 1

    with patch.object(QuickChat, "conversation", counted):
        yield counts


def start(pet, core, card=None):
    card = card or create_source(pet, core)
    assert not control(pet, "inspect")["scope"]
    opened = manage(pet, "open")
    assert opened["visible"] and opened["can_create"] and not opened["list"], opened
    assert manage(pet, "open")["window"] == opened["window"]
    row = manage(pet, "create", double=True)
    assert row["selected"]["version"] == row["selected"]["metadata_revision"] == 1, row
    assert row["calls"] == opened["calls"] + 2
    assert not control(pet, "inspect")["scope"]
    scope = dict(character_id=card["character_id"], conversation_id=row["selected"]["conversation_id"])
    assert [r["conversation_id"] for r in ipc(core, "conversation_list", character_id=scope["character_id"])["items"]] == [
        scope["conversation_id"]]
    return card, scope


def resident(opts, pet, endpoint, counts):
    out, core = opts.output, opts.core
    _, scope = start(pet, core)
    manage(pet, "bind")
    assert inspect(pet, lambda r: r["send_enabled"])["scope"] == scope
    first = pet.window("restore", "restored")
    assert visible(first) and first["native_portrait"]
    chat_turn(pet, endpoint, scope, "本机会话常驻赋图", out)
    opened = manage(pet, "history")
    assert opened["visible"] and opened["history_open"] and "本机会话常驻赋图" in opened["history"], opened
    window = pet.window("restore", "restored")
    assert visible(window) and window["window_number"] == first["window_number"]
    baseline = counts.copy()
    provider_calls = len(endpoint.requests)
    links = []
    with (out / "resources.jsonl").open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = time.monotonic()
        rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"],
                management_window=opened["window"], snapshot=opened["as_of"])
        while True:
            rec.sample(pet, core)
            w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
            current = manage(pet)
            assert visible(w) and w["window_number"] == window["window_number"], w
            assert current["visible"] and current["window"] == opened["window"] and current["history_open"]
            assert current["as_of"] == opened["as_of"] and current["calls"] == opened["calls"]
            assert current["history_calls"] == opened["history_calls"] and counts == baseline
            assert len(endpoint.requests) == provider_calls
            links.append(dict(wall_ms=w["wall_ms"], window_seq=w["seq"], renderer_pid=pet.process.pid,
                              window_number=w["window_number"], management_window=current["window"],
                              snapshot=current["as_of"], requests=dict(counts)))
            remaining = rec.started + opts.seconds - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(30, remaining))
        rec.log("measurement_end", elapsed_s=time.monotonic() - rec.started)
    save(out / "management-samples.json", links)
    return dict(management_peak=counts["peak"], idle_management_requests=0, idle_history_requests=0,
                idle_provider_requests=0, provider_requests=provider_calls)


def run(opts):
    os.umask(0o077)
    opts.output.mkdir()
    opts.core.mkdir()
    renderer = opts.output / "renderer"
    renderer.mkdir()
    source = provenance()
    save(opts.output / "summary.json", dict(source, status="started"))
    with provider() as endpoint, measure_traffic() as counts:
        endpoint.responder = lambda text, archive: "本机合成回复"
        with native(opts, opts.core, opts.output, synthetic=True, endpoint=endpoint, renderer_state=renderer) as pet:
            result = resident(opts, pet, endpoint, counts)
        if opts.seconds >= FULL_RESIDENCY_SECONDS:
            result.update(audit(opts.output))
        assert not endpoint.discovery_requests
    save(opts.output / "summary.json", dict(source, **result, external_requests=0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["resident"], default="resident")
    parser.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    for name in ("output", "core", "dsh"):
        parser.add_argument("--" + name, type=Path, required=True)
    run(parser.parse_args())
