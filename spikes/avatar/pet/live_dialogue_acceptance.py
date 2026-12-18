"""Two AppKit turns through the selected route, with an optional loopback-only residency."""
import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import plistlib
import shutil
import tempfile
import time
from unittest.mock import patch
import uuid

from evidence import FULL_RESIDENCY_SECONDS
from context_preview_acceptance import basis, save, user_turn
from context_preview_residency import audit, visible
from quick_chat_acceptance import choose, control, inspect, ipc, open_chat, send_from_field
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import Recording
from aetheria_m0.live import read_route
from aetheria_m0.__main__ import request
from m0.tests.integration import eventually, gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider


def response_metadata(prefix):
    response = json.loads(prefix.with_suffix(".response.json").read_text())
    usage, message = {}, {}
    for line in prefix.with_suffix(".sse").read_text().splitlines():
        if line.startswith("data:"):
            event = json.loads(line[5:])
            if event.get("type") == "message_start":
                message = event.get("message", {})
                usage.update(message.get("usage", {}))
            if event.get("type") == "message_delta":
                usage.update(event.get("usage", {}))
    return {**response, "message_id": message.get("id"), "reported_model": message.get("model"), "usage": usage or None}


def measure(pet, core, out, opts, prefix_stats):
    window = pet.window("restore", "restored")
    assert visible(window)
    baseline = dict(prefix_stats)
    assert baseline["reads"] and baseline["peak_utf16"] and baseline["peak_in_flight"] == 1
    samples = []
    with (out / "resources.jsonl").open("x") as stream:
        rec = Recording(opts, stream)
        rec.started = time.monotonic()
        rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"])
        while True:
            rec.sample(pet, core)
            sample = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
            assert visible(sample) and sample["window_number"] == window["window_number"]
            chat = control(pet, "inspect")
            assert chat["timer"] and chat["visible"] and "本机合成服务" in chat["mode"]
            assert prefix_stats == baseline
            samples.append(dict(window_seq=sample["seq"], renderer_pid=pet.process.pid,
                                window_number=window["window_number"], **prefix_stats))
            remaining = rec.started + FULL_RESIDENCY_SECONDS - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(30, remaining))
        rec.log("measurement_end", elapsed_s=time.monotonic() - rec.started)
    save(out / "prefix-samples.json", samples)


def run(opts):
    os.umask(0o077)
    out = opts.output.resolve()
    out.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial", turns=[])
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a7ui-", dir="/tmp") as tmp, ExitStack() as stack:
        root = Path(tmp)
        prefix_stats = dict(reads=0, in_flight=0, peak_in_flight=0, peak_utf16=0)
        if opts.residency:
            async def counted_request(state, method, **fields):
                if method != "stream_prefix":
                    return await request(state, method, **fields)
                prefix_stats["reads"] += 1
                prefix_stats["in_flight"] += 1
                prefix_stats["peak_in_flight"] = max(prefix_stats["peak_in_flight"], prefix_stats["in_flight"])
                try:
                    result = await request(state, method, **fields)
                    size = (result["prefix"] or {}).get("cursor", 0)
                    prefix_stats["peak_utf16"] = max(prefix_stats["peak_utf16"], size)
                    return result
                finally:
                    prefix_stats["in_flight"] -= 1
            stack.enter_context(patch("quick_chat.request", counted_request))
        core = opts.live_state.resolve() if opts.live_state else root / "core"
        endpoint = None
        if opts.live_state:
            if opts.residency or set(p.name for p in core.iterdir()) != {"live-route.json"}:
                raise ValueError("real trial requires a fresh dedicated state with only live-route.json")
        else:
            core.mkdir(mode=0o700)
            endpoint = stack.enter_context(provider())
            endpoint.key = uuid.uuid4().hex
            config = configure(core, endpoint, calls=2)
            stack.enter_context(patch.dict(os.environ, {config["credential_ref"]: endpoint.key}))
        route = read_route(core)
        if not route.enabled or route.public["max_calls"] < 2 or route.public["mode"] != ("local_fixture" if endpoint else "live"):
            raise ValueError("the selected route and a two-call allowance must be explicitly enabled")
        if not __debug__:
            raise ValueError("acceptance requires assertions")
        args = parser().parse_args(["--state", tmp, "--start-host", "live", "--core-state", str(core)])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": .04, "y": .02}}))
        synthetic_art(stack)
        # Only the owned Host and its descendants need the selected credential.
        stack.enter_context(patch.dict(os.environ))
        ref = route.public["credential_ref"]
        credential = os.environ.pop(ref)
        binary = build(args, out / "build")
        with ExitStack() as host:
            with patch.dict(os.environ, {ref: credential}):
                host.enter_context(owned_host(args))
            status = asyncio.run(ready(core))
            ipc(core, "character_create", profile={"display_name": "试航员", "description": "虚构的文字伙伴"})
            catalog = Catalog(root / "assets")
            with session(args, binary, catalog, out / "native.jsonl") as pet:
                open_chat(pet)
                scope = choose(pet, "试航员")["scope"]
                assert not ipc(core, "conversation_history", **scope)["items"]
                before = pet.window("restore", "restored")
                initial = pet.trace()
                assert visible(before)
                texts = (["remember:violet", "recall:color"] if endpoint else
                         ["本次虚构试航的代号是紫贝壳。请用五句话写一段约一百四十字的航行日记，写出代号与三处虚构景物。",
                          "沿用上轮的试航代号和一处景物，写五句约一百四十字的虚构返航日记。要写出代号。"])
                for index, text in enumerate(texts):
                    gate = endpoint.hold(text) if endpoint and index == 0 else None
                    try:
                        send_from_field(pet, text)
                        if endpoint and index == 0:
                            row = inspect(pet, lambda r: bool(r["operation"]) and "回复　" in r["history"])
                            v, ack = visual(pet, row["operation"], "speaking")
                            after = pet.window()
                            trace = pet.trace()
                            assert visible(after) and after["image_digest"] == v["digest"] != before["image_digest"]
                            assert trace["poll"]["reads"] > initial["poll"]["reads"]
                            assert ack["conversation_id"] == scope["conversation_id"]
                            save(out / "preflight.json", dict(before=before, after=after, visual=v, ack=ack,
                                                             stream=row, poll=trace["poll"]))
                    finally:
                        if gate:
                            gate.set()
                    inspect(pet, lambda r: text in r["history"])
                    turn = user_turn(core, scope, text)
                    result = asyncio.run(eventually(
                        lambda: request(core, "get", operation=turn["operation"], **scope),
                        lambda r: r["turn_state"] in {"completed", "failed", "cancelled", "unknown"},
                        "submitted turn did not settle", timeout=90))
                    assert result["turn_state"] == "completed", (turn["operation"], result["turn_state"])
                    native = inspect(pet, lambda r: not r["operation"] and "回复　" + result["response"] in r["history"])
                    assert "已完成文字回合" in native["mode"] and route.public["model"] in native["mode"]
                    assert result["route"] == route.snapshot()
                    if not endpoint or index == 0:
                        rendered = pet.wait(lambda r: r["kind"] == "chat_stream_rendered" and
                                            r["operation"] == turn["operation"])
                        ack = pet.wait(lambda r: r["kind"] == "workshop_ack" and r["operation"] == turn["operation"]
                                       and r["turn_id"] == turn["turn_id"] and r["conversation_id"] == scope["conversation_id"]
                                       and "visual_committed" in r["stages"])
                        assigned = pet.wait(lambda r: r["kind"] == "workshop_visual" and r["command_id"] == ack["command_id"]
                                            and r["stages"] == ack["stages"])
                        final_length = len(result["response"].encode("utf-16-le")) // 2
                        assert 0 < rendered["utf16_length"] <= final_length
                        if not endpoint:
                            assert rendered["utf16_length"] < final_length
                        save(out / f"native-turn-{index + 1}.json",
                             dict(stream=rendered, visual=assigned, ack=ack, final=native))
                    assert route.public["endpoint"] in basis(pet, turn, route.public["model"])
                    prefix = route.runtime_root(core) / "witness" / result["session"]
                    payload = json.loads(prefix.with_suffix(".request.json").read_text())
                    blocks = payload["messages"][0]["content"]
                    assert blocks[-1]["text"] == text
                    archive = json.loads(blocks[0]["text"].split("AETHERIA_HISTORY_V1 ", 1)[1])
                    assert set(archive) == {"version", "identity", "turns"} and len(archive["turns"]) == index
                    if index:
                        assert archive["turns"][0]["entries"] == previous
                        assert ("violet" if endpoint else "紫贝壳") in result["response"]
                    if endpoint:
                        assert endpoint.requests[index] == payload
                    previous = [{"role": "user", "text": text}, {"role": "assistant", "text": result["response"]}]
                    meta["turns"].append(dict(**turn, route=result["route"], session=result["session"],
                                              service_response=response_metadata(prefix)))
                    save(out / "summary.json", meta)
                if opts.residency:
                    measure(pet, core, out, opts, prefix_stats)
                if endpoint:
                    assert len(endpoint.requests) == 2 and endpoint.discovery_requests == 0
                pet.quit()
            if endpoint and not opts.residency:
                with session(args, binary, catalog, out / "reopened.jsonl") as reopened:
                    open_chat(reopened)
                    row = inspect(reopened, lambda r: result["response"] in r["history"])
                    assert row["scope"] == scope and route.public["model"] in basis(reopened, turn, "本回合接收方")
                    assert len(endpoint.requests) == 2 and endpoint.discovery_requests == 0
                    reopened.quit()
            if endpoint:
                shutil.copytree(route.runtime_root(core) / "witness", out / "witness")
        if endpoint:
            # Copy only after orderly shutdown has closed the SQLite writer.
            shutil.copyfile(core / "core.sqlite", out / "core.sqlite")
        for key in ("host_pid", "core_pid", "dsh_pid"):
            asyncio.run(gone(status[key]))
    if opts.residency:
        meta.update(audit(out))
    save(out / "summary.json", {**meta, "status": "passed"})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--residency", action="store_true")
    mode.add_argument("--live-state", type=Path)
    run(cli.parse_args())
