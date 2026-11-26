"""A8 native prefix probe. Use --baseline with the pre-fix renderer and Core."""
import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Event
import time
from unittest.mock import patch

from quick_chat_acceptance import choose, control, inspect, ipc, open_chat, send_from_field
from quick_chat import QuickChat
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art
from m0.tests.integration import ready
from m0.tests.provider import provider

PROMPT = "合成连续显示"
PIECES = ["起点🌊\n" * 24] + [f"{i:03}舟" for i in range(1, 126)] + ["\n终点🪸"]


def run(opts):
    os.umask(0o077)
    out = opts.output
    out.mkdir(mode=0o700)
    source = "".join(PIECES)
    with tempfile.TemporaryDirectory(prefix="a8-", dir="/tmp") as tmp, ExitStack() as stack:
        core = Path(tmp) / "core"
        args = parser().parse_args(["--state", tmp, "--core-state", str(core), "--start-host", "dsh"])
        endpoint = stack.enter_context(provider())
        gates = {i: Event() for i in (1, 25, 125, len(PIECES))}
        for gate in gates.values():
            stack.callback(gate.set)

        def generate():
            for i, piece in enumerate(PIECES):
                if i in gates and not gates[i].wait(30):
                    return
                yield piece
                time.sleep(.006)
            gates[len(PIECES)].wait(30)

        endpoint.streams[PROMPT] = generate
        args.probe, args.node, args.dsh, args.provider_port = True, shutil.which("node"), opts.dsh, endpoint.server_port
        synthetic_art(stack)
        binary = build(args, out / "build")
        stack.enter_context(owned_host(args))
        asyncio.run(ready(core))
        ipc(core, "character_create", profile={"display_name": "连续性"})
        catalog = Catalog(Path(tmp) / "assets")
        samples = []
        held = {}
        original = QuickChat.handle

        async def delay_snapshot(bridge, method, item):
            reply = await original(bridge, method, item)
            prefix = reply.get("stream", {}).get("prefix") or {}
            delay = held.pop(prefix.get("text"), None)
            if delay:
                entered, release = delay
                entered.set()
                assert release.wait(4)
            return reply

        def delay_once(text):
            entered, release = Event(), Event()
            held[text] = entered, release
            return entered, release

        stack.enter_context(patch.object(QuickChat, "handle", delay_snapshot))
        with session(args, binary, catalog, out / "native.jsonl") as pet:
            open_chat(pet)
            scope = choose(pet, "连续性")["scope"]
            control(pet, "traceStream")
            send_from_field(pet, PROMPT)
            observed = pet.wait(lambda r: r["kind"] == "chat_prefix_probe")
            operation = observed["operation"]
            assert observed["visible_text"] == PIECES[0]
            epoch = ipc(core, "events", **scope, operation=operation, after=0)["generation"]
            for start, end in ((1, 25), (25, 125)):
                control(pet, "pauseStream")
                gates[start].set()
                deadline = time.monotonic() + 6
                while True:
                    page = ipc(core, "events", **scope, operation=operation, generation=epoch, after=end-1)
                    if page["deltas"] and page["deltas"][-1]["offset"] == end:
                        break
                    assert time.monotonic() < deadline, page
                    time.sleep(.025)
                gap = ipc(core, "events", **scope, operation=operation, generation=epoch, after=start)
                assert len(gap["deltas"]) == 16 and gap["omitted"] == (start == 25)
                samples.append(dict(start=start, end=end, page=gap))
                expected = "".join(PIECES[:end])
                if not opts.baseline and end == 125:
                    entered, release = delay_once(expected)
                control(pet, "resumeStream")
                if not opts.baseline and end == 125:
                    # The source advances after the read, before AppKit receives the 616-unit snapshot.
                    try:
                        assert entered.wait(2)
                        gates[125].set()
                        deadline = time.monotonic() + 2
                        while not ipc(core, "events", **scope, operation=operation, generation=epoch, after=126)["deltas"]:
                            assert time.monotonic() < deadline
                            time.sleep(.01)
                    finally:
                        release.set()
                    pet.wait(lambda r: r["kind"] == "chat_prefix_probe" and r["visible_text"] == expected)
                    continue
                if opts.baseline and start == 25:
                    bad = pet.wait(lambda r: r["kind"] == "chat_prefix_probe" and r["visible_text"].startswith("…"))
                    assert len(bad["visible_text"]) < len("".join(PIECES[:25]))
                else:
                    inspect(pet, lambda r: r["history"].endswith("回复　" + expected))
            gates[125].set()
            if not opts.baseline:
                inspect(pet, lambda r: r["history"].endswith("回复　" + source))
                entered, release = delay_once(source)
                try:
                    assert entered.wait(2)
                    control(pet, "close")
                    pet.runtime.actions.append({"chat": "open"})
                    inspect(pet, lambda r: r["visible"])
                finally:
                    release.set()
                pet.wait(lambda r: r["kind"] == "chat_prefix_retired")
                inspect(pet, lambda r: not r["busy"])
                inspect(pet, lambda r: r["history"].endswith("回复　" + source))
            pet.quit()
        if not opts.baseline:
            with session(args, binary, catalog, out / "reopened.jsonl") as pet:
                open_chat(pet)
                inspect(pet, lambda r: r["operation"] == operation and r["history"].endswith("回复　" + source))
                gates[len(PIECES)].set()
                final = inspect(pet, lambda r: not r["operation"] and source in r["history"])
                assert final["history"].count("回复　" + source) == 1
                pet.quit()
        gates[len(PIECES)].set()
        assert len(endpoint.requests) == 1
    rows = [r for line in (out / "native.jsonl").read_text().splitlines()
            if (r := json.loads(line))["kind"] == "chat_prefix_probe"]
    previous = ""
    for row in rows:
        body = row["visible_text"]
        row["source_prefix"] = source.startswith(body)
        if not opts.baseline:
            assert row["source_prefix"] and body.startswith(previous)
            assert row["cursor"] == len(body.encode("utf-16-le")) // 2
        previous = body
    (out / "summary.json").write_text(json.dumps(dict(provenance(), baseline=opts.baseline,
        pages=samples, source=source, renders=rows, calls=1), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--baseline", action="store_true")
    run(cli.parse_args())
