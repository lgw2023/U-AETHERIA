"""AVA-A12, native controls, private witnesses and opt-in finite trial."""
import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack, contextmanager, nullcontext
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4

from evidence import FULL_RESIDENCY_SECONDS
from aetheria_m0.live import PERSONA_CATEGORIES, read_route
from context_preview_acceptance import save, select_turn, user_turn
from context_preview_residency import audit, visible
from memory_acceptance import act, choose, control, inspect, ipc, memory, open_chat
from persona_review_acceptance import OBSERVATION, action, item, new_conversation, probe, chat_turn
from quick_chat import QuickChat
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art
from workshop_residency import Recording
from m0.tests.integration import gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider

ROLE = "星笺试航员"
MANUAL = dict(value="记下日期", scene="写观察记录时")
UPDATED = dict(value="先写天气", scene="写观察记录时")
PROMPTS = ("写观察记录时，你会怎么开始？", "写今天的观察记录，你会先做什么？", "请简短说明你现在写观察记录的习惯。")
PUBLIC = dict(version=1, service="DeepSeek 官方 API", endpoint="https://api.deepseek.com/anthropic",
              provider="deepseek-official", model="deepseek-flash", credential_ref="AETHERIA_DIALOGUE_KEY",
              data_categories=PERSONA_CATEGORIES, max_calls=3, max_output_tokens=256)


def persona_basis(pet, turn, expected):
    select_turn(pet, turn)
    control(pet, "persona_basis")
    return inspect(pet, lambda r: expected in r["basis"])["basis"]


def edit(pet, pair):
    action(pet, "open")
    action(pet, "pane", index=0)
    item(pet, "习惯")
    action(pet, "fill", **pair)
    saved = action(pet, "save")
    assert saved["value"] == pair["value"]
    probe(pet, "close")


@contextmanager
def native(opts, core, out, *, synthetic=False, endpoint=None, categories=None, renderer_state=None, host_credentials=None):
    directory = nullcontext(str(renderer_state)) if renderer_state else tempfile.TemporaryDirectory(prefix="a12-ui-", dir="/tmp")
    with directory as tmp, ExitStack() as stack:
        root = Path(tmp)
        placement = {"width": 186, "x": .88 if opts.mode == "resident" else .04, "y": .02}
        (root/"window.plist").write_bytes(plistlib.dumps({"top": True, "placement": placement}))
        synthetic_art(stack)
        args = parser().parse_args(["--state", tmp, "--core-state", str(core), "--start-host", "dsh" if synthetic else "live"])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        if synthetic:
            args.provider_port = endpoint.server_port
        elif categories is not None:
            cfg = configure(core, endpoint, calls=24, categories=categories, model="deepseek-flash")
            stack.enter_context(patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}))
        credentials = {}
        if host_credentials is not None:
            stack.enter_context(patch.dict(os.environ))
            credentials.update(host_credentials)
            for ref in credentials:
                os.environ.pop(ref, None)
        elif not synthetic:
            ref = read_route(core).public["credential_ref"]
            stack.enter_context(patch.dict(os.environ))
            credentials[ref] = os.environ.pop(ref)
        binary = build(args, out/"build")
        with patch.dict(os.environ, credentials):
            stack.enter_context(owned_host(args))
        status = ipc(core, "status") if host_credentials is not None else asyncio.run(ready(core))
        with session(args, binary, Catalog(root/"assets"), out/"native.jsonl") as pet:
            open_chat(pet)
            yield pet
            status = ipc(core, "status")
            pet.quit()
    for key in ("dsh_pid", "core_pid", "host_pid"):
        if status.get(key):
            asyncio.run(gone(status[key]))


def prepare_fields(pet, endpoint, scope):
    edit(pet, MANUAL)
    for _ in range(2):
        chat_turn(pet, endpoint, scope, OBSERVATION)
    row = act(pet, "open")
    indices = [i for i, text in enumerate(row["sources"]) if text.endswith("　" + OBSERVATION)]
    assert len(indices) == 2
    for index in indices:
        memory(pet, "source", index=index)
        act(pet, "extract")
    assert "已接受" in act(pet, "accept")["notice"]
    memory(pet, "close")
    action(pet, "open")
    action(pet, "pane", index=1)
    assert action(pet, "item", index=1)["detail"].count("来源 ") == 2
    candidate = action(pet, "evaluate")["selected"]
    assert len(candidate["evidence_refs"]) == 2
    assert action(pet, "accept")["version"] == 3
    probe(pet, "close")
    return candidate


def prepare(opts, core, out, endpoint):
    core.mkdir(mode=0o700)
    with native(opts, core, out, synthetic=True, endpoint=endpoint) as pet:
        char = ipc(core, "character_create", profile=dict(display_name=ROLE, description="虚构的观察记录伙伴", language="zh"))["character_id"]
        ipc(core, "conversation_create", character_id=char)
        control(pet, "retry")
        inspect(pet, lambda r: not r["busy"] and r["character"] == ROLE)
        scope = choose(pet, ROLE)["scope"]
        candidate = prepare_fields(pet, endpoint, scope)
        assert len(endpoint.requests) == 2
    with sqlite3.connect(core/"core.sqlite") as db:
        assert db.execute("SELECT count(*) FROM live_admissions").fetchone()[0] == 0
    cfg = {**PUBLIC, "enabled": False, "approved_scope": ""}
    save(core/"live-route.json", cfg)
    save(out/"prepared.json", dict(character=char, manual=MANUAL, growth=candidate["after"], local_requests=2,
                                   grant=read_route(core).grant, external_requests=0))


def residency(opts, core, out, endpoint):
    calls = Counter()
    traffic = {"active": 0, "peak": 0}
    original = QuickChat.memory_call

    def count(chat, method, args):
        calls[method] += 1
        if method != "turn_persona_context":
            return original(chat, method, args)
        traffic["active"] += 1
        traffic["peak"] = max(traffic["peak"], traffic["active"])
        try:
            return original(chat, method, args)
        finally:
            traffic["active"] -= 1

    with patch.object(QuickChat, "memory_call", count), native(opts, core, out, endpoint=endpoint,
                                                               categories=PERSONA_CATEGORIES) as pet:
        choose(pet, ROLE)
        scope = new_conversation(pet)
        pet.window("restore", "restored")
        chat_turn(pet, endpoint, scope, PROMPTS[0], out)
        turn = user_turn(core, scope, PROMPTS[0])
        ui = persona_basis(pet, turn, MANUAL["value"])
        assert "人工接受成长" in ui and "当时人格 v3" in ui
        baseline = calls.copy()
        assert baseline["turn_persona_context"] == 1 and traffic == {"active": 0, "peak": 1}
        w = pet.window()
        assert visible(w)
        with (out/"resources.jsonl").open("x") as stream:
            rec = Recording(opts, stream)
            rec.started = time.monotonic()
            rec.log("start", renderer_pid=pet.process.pid, window_number=w["window_number"])
            while True:
                rec.sample(pet, core)
                chat = control(pet, "inspect")
                assert chat["basis"] == ui and chat["timer"] and calls == baseline, (chat["basis"], dict(calls))
                remaining = rec.started + opts.seconds - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(remaining, 30))
            rec.log("measurement_end", elapsed_s=time.monotonic()-rec.started,
                    persona_basis_reads=baseline["turn_persona_context"], idle_basis_reads=0, basis_traffic=traffic)
    result = audit(out) if opts.seconds >= FULL_RESIDENCY_SECONDS else {}
    samples = [r for r in map(json.loads, (out/"resources.jsonl").read_text().splitlines()) if r["kind"] == "sample"]
    cache = {(r["cached_images"], r["expression_images"]) for r in samples}
    assert len(cache) == 1
    return dict(**result, persona_basis_reads=1, idle_basis_reads=0, basis_traffic=traffic, cache=cache.pop())


def run(opts):
    os.umask(0o077)
    out, core = opts.output.resolve(), opts.core.resolve()
    out.mkdir(mode=0o700)
    build_info = provenance()
    with provider() as endpoint:
        endpoint.key = "synthetic-m0" if opts.mode == "prepare" else uuid4().hex
        endpoint.responder = lambda text, archive: "合成回执 已完成"
        if opts.mode == "prepare":
            prepare(opts, core, out, endpoint)
            result = {"external_requests": 0}
        elif opts.mode == "resident":
            result = residency(opts, core, out, endpoint)

    save(out/"summary.json", dict(build_info, status="passed", mode=opts.mode, **result))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode", required=True, choices=("prepare", "resident"))
    cli.add_argument("--core", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    run(cli.parse_args())
