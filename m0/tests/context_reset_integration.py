"""A20 real DSH, isolated six-mode matrix and durable receive-side evidence."""
import argparse
import asyncio
from contextlib import AsyncExitStack, closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
from types import SimpleNamespace

from aetheria_m0.__main__ import request
from aetheria_m0.conversation import RESET, RESET_PREVIEW, CONVERSATION_WRITES
from aetheria_m0.live import BASE_CATEGORIES, COMBINED_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.identity_integration import seeing_delta, send, state
from m0.tests.integration import host, ready
from m0.tests.live_integration import configure, host as live_host
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source, scopes_card

MODES = {"ordinary": None, "preview": None, "dialogue": BASE_CATEGORIES, "memory": MEMORY_CATEGORIES,
         "persona": PERSONA_CATEGORIES, "combined": COMBINED_CATEGORIES}
# Keep the generation markers searchable. Every positive wire assertion asks
# explicitly for the Owner's schedule, including the first turn after reset.
GENERATION_MARKERS = ("旧聊天限定珊瑚 我的工作日", "再问工作日", "新代工作日", "本代工作日")
TEXTS = (GENERATION_MARKERS[0], *(marker + "，我哪几天上班？" for marker in GENERATION_MARKERS[1:]))
MEMORY = "我的工作日是周一"
PERSONA = "先写天气"


def seed(store):
    _, sibling = new_conversation(store, "上下文验收")
    role = sibling.character_id
    event = source(store, sibling, "independent-source", MEMORY)
    candidate = store.memory.extract(role, event)["candidate_id"]
    store.memory.review(role, candidate, "approve", {"action": "accept", "expected_version": 1})
    store.persona.control(role, "role-field", {"action": "edit", "field_id": "habit",
                          "value": {"value": PERSONA, "scene": "观察时"}, "expected_persona_version": 1})
    return scopes_card(store, role), sibling


def confirmation(preview, key):
    return {k: preview[k] for k in CONVERSATION_WRITES[RESET] - {"request_key"}} | {"request_key": key}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


async def reset(root, scope, key):
    preview = await request(root, RESET_PREVIEW, **scope._asdict())
    body = confirmation(preview, key)
    return body, await request(root, RESET, **body)


async def exercise(root, dsh, mode, endpoint):
    root.mkdir()
    with closing(Store(root/"core.sqlite")) as store:
        scope, sibling = seed(store)
    a, b = scope._asdict(), sibling._asdict()
    categories = MODES[mode]
    endpoint.responder = lambda text, _: "回信 " + text
    async with AsyncExitStack() as stack:
        if categories:
            route = configure(root, endpoint, calls=16, categories=categories)
            stack.enter_context(live_host(root, dsh, {**os.environ, route["credential_ref"]: endpoint.key}))
            await ready(root)
        else:
            config = SimpleNamespace(node=shutil.which("node"), dsh=dsh)
            await stack.enter_async_context(host(root, endpoint, config, cognitive=mode == "preview"))
        matrix = []
        for i, text in enumerate(TEXTS):
            if i == 2:
                original = await request(root, "conversation_history_window", **a)
                cash = len(endpoint.requests)
                body, result = await reset(root, scope, "first")
                assert result["current"]["context_generation"] == 2
                assert await request(root, RESET, **body) == result
                assert await request(root, "conversation_history_window", **a) == original
                assert not (await request(root, "conversation_context_window", **a))["items"]
                assert len(endpoint.requests) == cash
            op = "sample-" + str(i)
            await ready(root)
            await send(root, a, op, text)
            done = await state(root, a, op, "completed")
            with closing(sqlite3.connect(root/"core.sqlite")) as db:
                gen, metadata = db.execute("""
                    SELECT q.context_generation,b.metadata FROM conversation_turns q
                    JOIN context_builds b ON b.session=q.context_session WHERE q.operation=?
                """, (op,)).fetchone()
            metadata = json.loads(metadata)
            assert gen == metadata["context_generation"] == 1 + i // 2
            archive = endpoint.archives[text]
            entries = [t["entries"] for t in archive["turns"]]
            expected = [[{"role": "user", "text": TEXTS[i-1]}, {"role": "assistant", "text": "回信 "+TEXTS[i-1]}]] if i%2 else []
            assert entries == expected, (mode, i, entries)
            manifest = metadata.get("cognitive_manifest")
            if manifest:
                assert manifest["context_generation"] == gen
                assert len(manifest["included_refs"].get("conversation", [])) == len(expected)
            if categories:
                witness, = root.glob("live-runtime/*/witness/" + done["session"] + ".request.json")
                assert json.loads(witness.read_bytes()) == endpoint.requests[-1]
            encoded = json.dumps(archive, ensure_ascii=False)
            assert ("周一" in encoded) == (mode in ("preview", "memory", "combined")), (mode, i, archive)
            assert (PERSONA in encoded) == (mode in ("preview", "persona", "combined"))
            matrix.append(dict(operation=op, turn=done["turn_id"], accepted=gen, metadata=metadata,
                               received=endpoint.requests[-1], archive=archive))
        if mode == "combined":
            # A keeps its attempt while B loses only its own queued turn.
            active = "持有前缀 工作日"
            gate = endpoint.hold(active)
            await ready(root)
            try:
                await send(root, a, "active", active)
                await seeing_delta(root, a, "active")
                old = await request(root, "get", **a, operation="active")
                await send(root, b, "queued-b", "B旧排队")
                await reset(root, sibling, "reset-b")
                assert (await request(root, "get", **b, operation="queued-b"))["turn_state"] == "cancelled"
                still = await request(root, "get", **a, operation="active")
                assert still == old
                target = dict(operation="active", turn_id=old["turn_id"])
                assert (await request(root, "stream_prefix", **a, **target))["attempt"] == old["attempt"]
            finally:
                gate.set()
            completed = await state(root, a, "active", "completed")
            assert completed["response"] == "回信 " + active and completed["attempt"] == old["attempt"]
            for before in (True, False):
                op = "reset-held-" + str(before)
                gate = endpoint.hold(op, before_text=before)
                try:
                    await ready(root)
                    await send(root, a, op, op)
                    await asyncio.to_thread(wait_received, endpoint, op)
                    if not before:
                        await seeing_delta(root, a, op)
                    old = await request(root, "get", **a, operation=op)
                    target = dict(operation=op, turn_id=old["turn_id"])
                    await reset(root, scope, op)
                    assert (await request(root, "stream_prefix", **a, **target))["prefix"] is None
                finally:
                    gate.set()
                done = await state(root, a, op, "cancelled")
                assert done["response"] is None
                assert endpoint.requested[op] == 1
            recovered = await request(root, RESET, **body)
            assert recovered["receipt"]["context_generation"] == 2 and recovered["current"]["context_generation"] == 4
            assert not endpoint.requested["B旧排队"]
        save(root/"matrix.json", matrix)
        with closing(sqlite3.connect(root/"core.sqlite")) as db:
            admissions = db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]
        save(root/"summary.json", dict(mode=mode, http=len(endpoint.requests), admissions=admissions,
                                       expected_generations=[1,1,2,2], external=0))
        print("PASS", mode, "loopback", len(endpoint.requests), "admissions", admissions, flush=True)


def wait_received(endpoint, text):
    import time
    end = time.monotonic() + 15
    while not endpoint.requested[text]:
        if time.monotonic() >= end:
            raise TimeoutError(text)
        time.sleep(.02)


async def main(opts):
    os.umask(0o077)
    opts.output.mkdir()
    for mode in opts.modes:
        with provider() as endpoint:
            await exercise(opts.output/mode, opts.dsh.resolve(), mode, endpoint)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=list(MODES))
    asyncio.run(main(parser.parse_args()))
