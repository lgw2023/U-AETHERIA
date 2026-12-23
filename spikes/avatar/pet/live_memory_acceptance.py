"""AppKit + pinned DSH acceptance, residency, local preparation, and 3-call trial for AVA-A9."""
import argparse
import asyncio
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import sqlite3
import tempfile
from threading import Event
import time
from unittest.mock import patch
import uuid

from evidence import FULL_RESIDENCY_SECONDS
from context_preview_acceptance import basis, save, select_turn, user_turn, verify_negatives
from context_preview_residency import audit, visible
from memory_acceptance import (
    act,
    choose,
    control,
    inspect,
    ipc,
    memory,
    open_chat,
    review,
    seed,
    send_from_field,
    settled,
    source,
)
from quick_chat import QuickChat
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import Recording
from aetheria_m0.__main__ import request
from aetheria_m0.host import secure_root
from aetheria_m0.live import BASE_CATEGORIES, MEMORY_CATEGORIES, read_route
from m0.tests.cognitive_integration import discarded
from m0.tests.identity_integration import expect_rejected, history, state
from m0.tests.integration import eventually, gone, ready
from m0.tests.live_integration import configure
from m0.tests.provider import provider

ROLE_NAME = "试航员"
ROLE_DESC = "虚构的文字伙伴"
SOURCE_STATEMENT = "我的工作日是周一"
TRIAL_PROMPTS = (
    "请问我的工作日安排在星期几？请用一句话简短回答。",
    "现在我的工作日是星期几？请用一句话简短回答。",
    "请问你目前有关于我工作日是星期几的记录吗？请简短如实回答。",
)


def check_stopped(status, *, host=True):
    # Live text workers start on demand. A ready route need not have a DSH PID.
    for key in ("host_pid", "core_pid", "dsh_pid", "text_worker_pid"):
        if (host or key != "host_pid") and status.get(key):
            asyncio.run(gone(status[key]))


def local_seed_host(args, stack):
    local = argparse.Namespace(**vars(args))
    local.start_host = "dsh"
    local.provider_port = stack.enter_context(provider()).server_port
    return local


def responder(text, archived):
    if text.startswith(("remember:", "recall:", "social:", "cognitive:")):
        return None
    items = (archived or {}).get("memory") or []
    return ("memory " + items[0]["content"]) if items else "memory none"


def witness_metadata(prefix):
    req_bytes = prefix.with_suffix(".request.json").read_bytes()
    response_path = prefix.with_suffix(".response.json")
    response = json.loads(response_path.read_text()) if response_path.is_file() else {}
    usage, message, stop_reason, text_events, message_stop = {}, {}, None, 0, False
    sse_path = prefix.with_suffix(".sse")
    if sse_path.is_file():
        for line in sse_path.read_text().splitlines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:])
            kind = event.get("type")
            if kind == "message_start":
                message = event.get("message", {})
                usage.update(message.get("usage", {}))
            elif kind == "content_block_delta" and event.get("delta", {}).get("type") == "text_delta":
                text_events += 1
            elif kind == "message_delta":
                usage.update(event.get("usage", {}))
                stop_reason = event.get("delta", {}).get("stop_reason", stop_reason)
            elif kind == "message_stop":
                message_stop = True
    return {
        **response,
        "request_sha256": sha256(req_bytes).hexdigest(),
        "message_id": message.get("id"),
        "reported_model": message.get("model"),
        "stop_reason": stop_reason,
        "sse_text_events": text_events,
        "message_stop": message_stop,
        "usage": usage or None,
    }


def read_bound_manifest(core, scope, turn):
    with sqlite3.connect(f"file:{core}/core.sqlite?mode=ro", uri=True) as db:
        row = db.execute(
            """
            SELECT b.metadata FROM conversation_turns t
            JOIN context_builds b ON t.context_session=b.session
            JOIN conversation_contexts c ON c.session=b.session
            WHERE (t.operation,t.id,t.character_id,t.conversation_id)=(?,?,?,?)
              AND (t.owner_id,t.character_id,t.conversation_id)=(c.owner_id,c.character_id,c.conversation_id)
            """,
            (turn["operation"], turn["turn_id"], scope["character_id"], scope["conversation_id"]),
        ).fetchone()
    return json.loads(row[0]).get("cognitive_manifest") if row else None


def verify_turn_witness(out, label, pet, core, route, scope, text, turn, result, expected_memory, ui, endpoint=None):
    manifest = read_bound_manifest(core, scope, turn)
    assert manifest is not None and manifest["composition_strategy"] == "live_memory_v1"
    assert manifest["route_grant"] == route.grant
    assert {k: manifest[k] for k in scope} == scope
    assert not ({"persona_version", "relationship_version", "emotion_version"} & manifest.keys())

    prefix = route.runtime_root(core) / "witness" / result["session"]
    payload = json.loads(prefix.with_suffix(".request.json").read_text())
    assert not payload.get("tools") and payload["model"] == route.public["model"]
    assert payload["max_tokens"] == route.public["max_output_tokens"]
    blocks = payload["messages"][0]["content"]
    assert blocks[-1]["text"] == text
    archive = json.loads(blocks[0]["text"].split("AETHERIA_HISTORY_V1 ", 1)[1])
    assert set(archive).issubset({"version", "identity", "memory", "turns", "local_date"})
    assert set(archive["identity"]) == {"display_name", "description", "language"}
    expected_outbound = [{"type": row["type"], "content": row["content"]} for row in expected_memory]
    if expected_outbound:
        assert archive["memory"] == expected_outbound
    else:
        assert "memory" not in archive
    expected_versions = [{"memory_id": row["memory_id"], "version": row["version"]} for row in expected_memory]
    assert manifest["memory_versions"] == expected_versions
    for item in expected_memory:
        assert item["memory_id"] not in json.dumps(payload, ensure_ascii=False)
        assert item["content"] not in json.dumps(manifest, ensure_ascii=False)
    if endpoint is not None:
        assert endpoint.archives[text] == archive

    chosen = control(pet, "inspect")["selected_turn"]
    assert chosen == {k: turn[k] for k in ("operation", "turn_id")}
    info = ipc(core, "turn_memory_context", **scope, **chosen)
    assert info["turn_mode"] == "live_memory" and info["memory_enabled"] is True
    assert [{k: i[k] for k in ("memory_id", "version")} for i in info["items"]] == expected_versions
    record = {
        "scope": scope,
        "native_turn": chosen,
        "display": ui,
        "turn_memory_context": info,
        "manifest": manifest,
        "outbound_archive": archive,
        "service_response": witness_metadata(prefix),
    }
    save(out / f"{label}.json", record)
    return record


def ask_live(pet, core, scope, text, *, timeout=90):
    send_from_field(pet, text)
    inspect(pet, lambda r: text in r["history"])
    turn = user_turn(core, scope, text)
    result = asyncio.run(eventually(
        lambda: request(core, "get", operation=turn["operation"], **scope),
        lambda r: r["turn_state"] in {"completed", "failed", "cancelled", "unknown"},
        "submitted turn did not settle", timeout=timeout,
    ))
    if result["turn_state"] == "completed":
        inspect(pet, lambda r: not r["operation"] and "回复　" + result["response"] in r["history"])
    return turn, result


def prepare_state(opts, core_dir, out):
    """Create the isolated fictional character and accept Memory v1 via loopback DSH + AppKit controls (0 live calls)."""
    secure_root(core_dir, create=True)
    if any(p.name not in {"live-route.json"} for p in core_dir.iterdir()):
        raise ValueError("prepare-state requires a clean private Core directory without existing SQLite state")
    out.mkdir(mode=0o700, exist_ok=False)
    meta = dict(provenance(), mode="prepare", status="partial")
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a9prep-", dir="/tmp") as tmp, ExitStack() as stack:
        ui_root = Path(tmp)
        endpoint = stack.enter_context(provider())
        args = parser().parse_args(["--state", tmp, "--start-host", "dsh", "--core-state", str(core_dir)])
        args.probe, args.node, args.dsh, args.provider_port = (
            True, shutil.which("node"), opts.dsh.resolve(), endpoint.server_port,
        )
        (ui_root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": .04, "y": .02}}))
        synthetic_art(stack)
        binary = build(args, out / "build")
        catalog = Catalog(ui_root / "assets")
        with owned_host(args):
            status = asyncio.run(ready(core_dir))
            char = ipc(core_dir, "character_create",
                       profile={"display_name": ROLE_NAME, "description": ROLE_DESC, "language": "zh"})["character_id"]
            conv = ipc(core_dir, "conversation_create", character_id=char)
            first = {k: conv[k] for k in ("character_id", "conversation_id")}
            with session(args, binary, catalog, out / "native.jsonl") as pet:
                open_chat(pet)
                bound = choose(pet, ROLE_NAME, "会话 1")["scope"]
                assert bound == first
                turn, result = ask_live(pet, core_dir, first, SOURCE_STATEMENT)
                assert result["turn_state"] == "completed"
                act(pet, "open")
                source(pet, SOURCE_STATEMENT)
                act(pet, "accept")
                active = act(pet, "active")
                memory_id = active["target"]
                assert active["version"] == 1 and "工作日：周一" in active["summary"]
                memory(pet, "close")
                pet.quit()
        check_stopped(status)

    route_file = core_dir / "live-route.json"
    if not route_file.exists():
        template = Path(__file__).resolve().parents[3] / "m0" / "live-memory-route.example.json"
        shutil.copyfile(template, route_file)
        os.chmod(route_file, 0o600)

    with sqlite3.connect(f"file:{core_dir}/core.sqlite?mode=ro", uri=True) as db:
        admissions = db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]
        characters = db.execute("""
            SELECT c.id, p.display_name, c.state FROM characters c
            JOIN character_profiles p ON p.character_id=c.id
        """).fetchall()
        versions = db.execute(
            "SELECT memory_id, version, content, status FROM memory_versions WHERE memory_id=?",
            (memory_id,),
        ).fetchall()
    assert admissions == 0
    assert len(characters) == 1 and tuple(characters[0]) == (char, ROLE_NAME, "active")
    assert len(versions) == 1 and tuple(versions[0]) == (memory_id, 1, "工作日：周一", "active")
    meta.update(
        status="passed",
        character_id=char,
        source_conversation_id=first["conversation_id"],
        source_turn=turn,
        memory_id=memory_id,
        memory_version=1,
        live_admissions=admissions,
        route_status=read_route(core_dir).state,
    )
    save(out / "summary.json", meta)
    return meta


def verify_prepared_state(core_dir, *, allow_fixture=False):
    secure_root(core_dir, create=False)
    if not (core_dir / "core.sqlite").is_file() or not (core_dir / "live-route.json").is_file():
        raise ValueError("live-state requires a prepared Core state directory with core.sqlite and live-route.json")
    route = read_route(core_dir)
    expected_modes = ("live", "local_fixture") if allow_fixture else ("live",)
    if (not route.enabled or not route.memory_enabled or route.public.get("mode") not in expected_modes
            or route.public.get("max_calls") != 3 or route.public.get("max_output_tokens", 9999) > 256):
        raise ValueError("approved live-memory route with max_calls=3 and max_output_tokens<=256 must be enabled")
    with sqlite3.connect(f"file:{core_dir}/core.sqlite?mode=ro", uri=True) as db:
        chars = db.execute("""
            SELECT c.id, p.display_name, c.state FROM characters c
            JOIN character_profiles p ON p.character_id=c.id
        """).fetchall()
        if len(chars) != 1 or chars[0][1] != ROLE_NAME or chars[0][2] != "active":
            raise ValueError("prepared state must contain only the active isolated trial character")
        char_id = chars[0][0]
        convs = db.execute(
            "SELECT id, rowid AS number, state FROM conversations WHERE character_id=? ORDER BY rowid",
            (char_id,),
        ).fetchall()
        mems = db.execute(
            """
            SELECT i.id, v.version, v.content, v.status, t.seq
            FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
            LEFT JOIN memory_tombstones t ON t.memory_id=i.id
            WHERE i.character_id=? ORDER BY v.version DESC LIMIT 1
            """,
            (char_id,),
        ).fetchall()
        admitted = db.execute("SELECT count(*) FROM live_admissions WHERE grant_id=?", (route.grant,)).fetchone()[0]
        total_admitted = db.execute("SELECT count(*) FROM live_admissions").fetchone()[0]
    if (not convs or len(mems) != 1 or mems[0][1] != 1 or mems[0][2] != "工作日：周一"
            or mems[0][3] != "active" or mems[0][4] is not None):
        raise ValueError("prepared state must start with accepted v1 memory ('工作日：周一') before trial")
    if admitted != 0 or total_admitted != 0:
        raise ValueError(f"existing live_admissions={total_admitted} (grant={admitted}); refusing to reset or overrun budget")
    return route, char_id, {"character_id": char_id, "conversation_id": convs[0][0]}, mems[0][0]


def run_three_call_trial(opts, core_dir, out, *, endpoint=None):
    out.mkdir(mode=0o700, exist_ok=False)
    route, char_id, source_scope, memory_id = verify_prepared_state(core_dir, allow_fixture=endpoint is not None)
    meta = dict(
        provenance(),
        mode="trial_fixture" if endpoint is not None else "live_trial",
        status="partial",
        grant=route.grant,
        endpoint=route.public["endpoint"],
        model=route.public["model"],
        data_categories=route.public["data_categories"],
        turns=[],
    )
    save(out / "summary.json", meta)

    with tempfile.TemporaryDirectory(prefix="a9trial-ui-", dir="/tmp") as tmp, ExitStack() as stack:
        ui_root = Path(tmp)
        args = parser().parse_args(["--state", tmp, "--start-host", "live", "--core-state", str(core_dir)])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        (ui_root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": .04, "y": .02}}))
        synthetic_art(stack)
        stack.enter_context(patch.dict(os.environ))
        ref = route.public["credential_ref"]
        credential = os.environ.pop(ref)
        binary = build(args, out / "build")
        catalog = Catalog(ui_root / "assets")

        def record_rendered(pet, operation):
            raw = [r for r in pet.runtime.recent()
                   if r.get("kind") == "chat_stream_rendered" and r.get("operation") == operation]
            return raw

        try:
            # Host lifecycle 1: Rounds 1 and 2 + forget before restart.
            with ExitStack() as host1:
                with patch.dict(os.environ, {ref: credential}):
                    host1.enter_context(owned_host(args))
                status1 = asyncio.run(ready(core_dir))
                with session(args, binary, catalog, out / "native-part1.jsonl") as pet:
                    open_chat(pet)
                    # Round 1: new empty Session B -> adopts v1.
                    session_b = choose(pet, ROLE_NAME)["scope"]
                    assert not ipc(core_dir, "conversation_history", **session_b)["items"]
                    assert "周一" not in TRIAL_PROMPTS[0] and "周二" not in TRIAL_PROMPTS[0]
                    turn1, res1 = ask_live(pet, core_dir, session_b, TRIAL_PROMPTS[0])
                    prefix1 = route.runtime_root(core_dir) / "witness" / res1["session"]
                    meta["turns"].append({
                        "round": 1, **turn1, "scope": session_b, "turn_state": res1["turn_state"],
                        "session": res1["session"], "route": res1["route"],
                        "visible_stream_renders": len(record_rendered(pet, turn1["operation"])),
                        "service_response": witness_metadata(prefix1) if prefix1.with_suffix(".request.json").is_file() else None,
                    })
                    save(out / "summary.json", meta)
                    assert res1["turn_state"] == "completed", (turn1, res1["turn_state"])
                    ui1 = basis(pet, turn1, "工作日：周一")
                    assert "已审核角色记忆" in ui1 and "事实 · v1 · 当前有效" in ui1
                    assert route.public["endpoint"] in ui1 and route.public["model"] in ui1
                    verify_turn_witness(
                        out, "trial-round-1", pet, core_dir, route, session_b, TRIAL_PROMPTS[0], turn1, res1,
                        [{"memory_id": memory_id, "version": 1, "type": "fact", "content": "工作日：周一"}],
                        ui1, endpoint=endpoint,
                    )
                    meta["turns"][-1]["reply_sha256"] = sha256(res1["response"].encode("utf-8")).hexdigest()

                    # Correct to v2 via real A5 AppKit controls.
                    act(pet, "open")
                    assert act(pet, "active")["target"] == memory_id
                    memory(pet, "draft", text="工作日：周二")
                    assert act(pet, "save")["version"] == 2
                    memory(pet, "close")
                    old_b_after_v2 = basis(pet, turn1, "已更新")
                    assert "当时 v1" in old_b_after_v2 and "周二" not in old_b_after_v2

                    # Round 2: new empty Session C -> adopts v2.
                    session_c = choose(pet, ROLE_NAME)["scope"]
                    assert session_c != session_b and not ipc(core_dir, "conversation_history", **session_c)["items"]
                    assert "周一" not in TRIAL_PROMPTS[1] and "周二" not in TRIAL_PROMPTS[1]
                    turn2, res2 = ask_live(pet, core_dir, session_c, TRIAL_PROMPTS[1])
                    prefix2 = route.runtime_root(core_dir) / "witness" / res2["session"]
                    meta["turns"].append({
                        "round": 2, **turn2, "scope": session_c, "turn_state": res2["turn_state"],
                        "session": res2["session"], "route": res2["route"],
                        "visible_stream_renders": len(record_rendered(pet, turn2["operation"])),
                        "service_response": witness_metadata(prefix2) if prefix2.with_suffix(".request.json").is_file() else None,
                    })
                    save(out / "summary.json", meta)
                    assert res2["turn_state"] == "completed", (turn2, res2["turn_state"])
                    ui2 = basis(pet, turn2, "工作日：周二")
                    assert "已审核角色记忆" in ui2 and "事实 · v2 · 当前有效" in ui2
                    verify_turn_witness(
                        out, "trial-round-2", pet, core_dir, route, session_c, TRIAL_PROMPTS[1], turn2, res2,
                        [{"memory_id": memory_id, "version": 2, "type": "fact", "content": "工作日：周二"}],
                        ui2, endpoint=endpoint,
                    )
                    meta["turns"][-1]["reply_sha256"] = sha256(res2["response"].encode("utf-8")).hexdigest()

                    # Verify Session B's Round 1 still records historical v1.
                    num_b = ipc(core_dir, "conversation_status", **session_b)["number"]
                    choose(pet, ROLE_NAME, f"会话 {num_b}")
                    still_v1 = basis(pet, turn1, "已更新")
                    assert "当时 v1" in still_v1 and "周二" not in still_v1

                    # Stop using (forget) via A5 AppKit controls before restarting Host & Renderer.
                    act(pet, "open")
                    assert act(pet, "active")["target"] == memory_id
                    assert "已在本机停止使用" in act(pet, "forget")["notice"]
                    memory(pet, "close")
                    pet.quit()
            check_stopped(status1)

            # Host lifecycle 2: same SQLite DB & same live_admissions budget (2 of 3 used), new Host & Renderer!
            with ExitStack() as host2:
                with patch.dict(os.environ, {ref: credential}):
                    host2.enter_context(owned_host(args))
                status2 = asyncio.run(ready(core_dir))
                with session(args, binary, catalog, out / "native-part2.jsonl") as pet2:
                    open_chat(pet2)
                    choose(pet2, ROLE_NAME, f"会话 {num_b}")
                    forgotten_ui1 = basis(pet2, turn1, "已在本机停止使用")
                    assert "当时 v1" in forgotten_ui1 and "周一" not in forgotten_ui1 and "来源" not in forgotten_ui1
                    assert any(r["content"] == SOURCE_STATEMENT for r in ipc(core_dir, "conversation_history", **source_scope)["items"])

                    # Round 3: new empty Session D -> excludes forgotten memory across restart.
                    session_d = choose(pet2, ROLE_NAME)["scope"]
                    assert session_d not in (session_b, session_c)
                    assert not ipc(core_dir, "conversation_history", **session_d)["items"]
                    assert "周一" not in TRIAL_PROMPTS[2] and "周二" not in TRIAL_PROMPTS[2]
                    turn3, res3 = ask_live(pet2, core_dir, session_d, TRIAL_PROMPTS[2])
                    prefix3 = route.runtime_root(core_dir) / "witness" / res3["session"]
                    meta["turns"].append({
                        "round": 3, **turn3, "scope": session_d, "turn_state": res3["turn_state"],
                        "session": res3["session"], "route": res3["route"],
                        "visible_stream_renders": len(record_rendered(pet2, turn3["operation"])),
                        "service_response": witness_metadata(prefix3) if prefix3.with_suffix(".request.json").is_file() else None,
                    })
                    save(out / "summary.json", meta)
                    assert res3["turn_state"] == "completed", (turn3, res3["turn_state"])
                    ui3 = basis(pet2, turn3, "本回合已启用角色记忆，未纳入记忆")
                    assert route.public["endpoint"] in ui3 and "周一" not in ui3 and "周二" not in ui3
                    rec3 = verify_turn_witness(
                        out, "trial-round-3", pet2, core_dir, route, session_d, TRIAL_PROMPTS[2], turn3, res3,
                        [], ui3, endpoint=endpoint,
                    )
                    # The calendar may itself say Monday or Tuesday.
                    payload = json.loads(prefix3.with_suffix(".request.json").read_text())
                    archive = {k: v for k, v in rec3["outbound_archive"].items() if k != "local_date"}
                    checked = json.dumps([archive, payload["system"], payload["messages"][0]["content"][1:]],
                                         ensure_ascii=False)
                    assert "周一" not in checked and "周二" not in checked
                    assert rec3["manifest"]["excluded_reasons"]["memory"] == {"no_relevant_approved_item": 1}
                    meta["turns"][-1]["reply_sha256"] = sha256(res3["response"].encode("utf-8")).hexdigest()
                    save(out / "round3-private-reply.json", {"question": TRIAL_PROMPTS[2], "response": res3["response"]})

                    # Confirm 3-call allowance is now exhausted on this durable database.
                    asyncio.run(expect_rejected(
                        core_dir, "live_budget_exhausted", "submit", **session_d,
                        operation="budget-check-4", text="不再外发",
                    ))
                    pet2.quit()
            check_stopped(status2)
        finally:
            if endpoint is None:
                # Always deactivate the live route when the finite trial finishes or aborts.
                cfg_path = core_dir / "live-route.json"
                cfg_data = json.loads(cfg_path.read_text())
                cfg_data["enabled"] = False
                cfg_path.write_text(json.dumps(cfg_data, ensure_ascii=False, indent=2) + "\n")

    with sqlite3.connect(f"file:{core_dir}/core.sqlite?mode=ro", uri=True) as db:
        used = db.execute("SELECT count(*) FROM live_admissions WHERE grant_id=?", (route.grant,)).fetchone()[0]
    assert used == 3
    meta.update(
        status="passed",
        character_id=char_id,
        memory_id=memory_id,
        admissions_used=used,
        deactivated=not read_route(core_dir).enabled if endpoint is None else False,
    )
    save(out / "summary.json", meta)
    return meta


def measure_residency(opts, out):
    out.mkdir(mode=0o700, exist_ok=False)
    meta = dict(provenance(), mode="residency", status="partial")
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a9res-", dir="/tmp") as tmp, ExitStack() as stack:
        root = Path(tmp)
        core = root / "core"
        core.mkdir(mode=0o700)
        endpoint = stack.enter_context(provider())
        endpoint.responder = responder
        endpoint.key = uuid.uuid4().hex
        cfg = configure(core, endpoint, calls=8, categories=MEMORY_CATEGORIES)

        prefix_stats = dict(reads=0, in_flight=0, peak_in_flight=0, peak_utf16=0)
        original_request = request

        async def counted_request(state_dir, method, **fields):
            if method != "stream_prefix":
                return await original_request(state_dir, method, **fields)
            prefix_stats["reads"] += 1
            prefix_stats["in_flight"] += 1
            prefix_stats["peak_in_flight"] = max(prefix_stats["peak_in_flight"], prefix_stats["in_flight"])
            try:
                res = await original_request(state_dir, method, **fields)
                size = (res["prefix"] or {}).get("cursor", 0)
                prefix_stats["peak_utf16"] = max(prefix_stats["peak_utf16"], size)
                return res
            finally:
                prefix_stats["in_flight"] -= 1

        calls = Counter()
        original_memory_call = QuickChat.memory_call

        def counted_memory(bridge, method, item):
            calls[method] += 1
            return original_memory_call(bridge, method, item)

        stack.enter_context(patch("quick_chat.request", counted_request))
        stack.enter_context(patch.object(QuickChat, "memory_call", counted_memory))
        args = parser().parse_args(["--state", tmp, "--start-host", "live", "--core-state", str(core)])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": .04, "y": .02}}))
        synthetic_art(stack)
        stack.enter_context(patch.dict(os.environ))
        binary = build(args, out / "build")
        with owned_host(local_seed_host(args, stack)):
            initial_host = asyncio.run(ready(core))
            char = ipc(core, "character_create", profile={"display_name": "常驻记忆伙伴", "description": ROLE_DESC})["character_id"]
            src_conv = ipc(core, "conversation_create", character_id=char)
            src_scope = {k: src_conv[k] for k in ("character_id", "conversation_id")}
            sid = seed(core, src_scope, SOURCE_STATEMENT)
            cid = ipc(core, "memory_extract", character_id=char, source_event_id=sid, allow=True)["candidate_id"]
            mem_id = review(core, char, cid, "accept")["memory_id"]

        check_stopped(initial_host)
        with ExitStack() as host_stack:
            with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}):
                host_stack.enter_context(owned_host(args))
            status = asyncio.run(ready(core))
            with session(args, binary, Catalog(root / "assets"), out / "native.jsonl") as pet:
                open_chat(pet)
                scope = choose(pet, "常驻记忆伙伴")["scope"]
                before = pet.window("restore", "restored")
                initial = pet.trace()
                assert visible(before), "owned pet window is occluded or off current Space"
                prompt = "请问我的工作日安排在星期几？"
                gate = endpoint.hold(prompt)
                try:
                    send_from_field(pet, prompt)
                    row = inspect(pet, lambda r: bool(r["operation"]) and "回复　" in r["history"])
                    v, ack = visual(pet, row["operation"], "speaking")
                    after = pet.window()
                    trace = pet.trace()
                    assert visible(after) and after["image_digest"] == v["digest"] != before["image_digest"]
                    assert trace["poll"]["reads"] > initial["poll"]["reads"]
                    assert ack["conversation_id"] == scope["conversation_id"]
                    save(out / "preflight.json", dict(before=before, after=after, visual=v, ack=ack,
                                                     stream=row, poll_before=initial["poll"], poll_after=trace["poll"]))
                finally:
                    gate.set()
                inspect(pet, lambda r: "回复　memory 工作日：周一" in r["history"] and not r["operation"])
                turn = user_turn(core, scope, prompt)
                ui = basis(pet, turn, "工作日：周一")
                assert "已审核角色记忆" in ui and "事实 · v1 · 当前有效" in ui
                act(pet, "open")
                detail = act(pet, "active")
                assert detail["target"] == mem_id and detail["version"] == 1 and sid in detail["evidence"]
                window = pet.window("restore", "restored")
                assert visible(window) and window["window_number"] == before["window_number"]
                baseline_calls = calls.copy()
                baseline_prefix = dict(prefix_stats)
                assert baseline_calls["turn_memory_context"] == 1
                assert baseline_prefix["reads"] > 0 and baseline_prefix["peak_in_flight"] == 1

                prefix_samples = []
                with (out / "resources.jsonl").open("x") as stream:
                    rec = Recording(opts, stream)
                    rec.started = time.monotonic()
                    rec.log("start", renderer_pid=pet.process.pid, window_number=window["window_number"])
                    while True:
                        rec.sample(pet, core)
                        w = next(r for r in reversed(pet.runtime.recent()) if r["kind"] == "window")
                        assert visible(w) and w["window_number"] == window["window_number"]
                        mem_row = settled(pet)
                        assert mem_row["window"] == detail["window"] and mem_row["calls"] == detail["calls"]
                        assert mem_row["in_flight"] == 0 and mem_row["peak"] == 1 and sid in mem_row["evidence"]
                        chat = control(pet, "inspect")
                        assert chat["visible"] and chat["timer"]
                        assert "角色记忆路由" in chat["mode"] and "角色记忆已启用" in chat["mode"]
                        assert calls == baseline_calls and prefix_stats == baseline_prefix
                        prefix_samples.append(dict(window_seq=w["seq"], renderer_pid=pet.process.pid,
                                                   window_number=window["window_number"], **prefix_stats))
                        remaining = rec.started + opts.seconds - time.monotonic()
                        if remaining <= 0:
                            break
                        time.sleep(min(30, remaining))
                    rec.log(
                        "measurement_end",
                        elapsed_s=time.monotonic() - rec.started,
                        basis_read_delta=calls["turn_memory_context"] - baseline_calls["turn_memory_context"],
                        memory_request_delta=mem_row["calls"] - detail["calls"],
                        memory_requests=mem_row["calls"],
                        basis_reads=calls["turn_memory_context"],
                        memory_peak=mem_row["peak"],
                        memory_in_flight=mem_row["in_flight"],
                    )
                save(out / "prefix-samples.json", prefix_samples)
                pet.quit()
        check_stopped(status)
    if opts.seconds >= FULL_RESIDENCY_SECONDS:
        meta.update(audit(out))
    meta.update(status="passed", prefix_stats=prefix_stats)
    save(out / "summary.json", meta)


def check_chat_boundary(opts, out):
    """Exercise quota reflow, reading anchors and the original receipt after a route change."""
    out.mkdir(mode=0o700, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="ux01-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        core = root / "core"
        core.mkdir(mode=0o700)
        endpoint = stack.enter_context(provider())
        endpoint.key = uuid.uuid4().hex
        endpoint.responder = lambda text, _: "First line.\n" * 22 + "End." if text == "我喜欢茶" else "OK."
        synthetic_art(stack)
        args = parser().parse_args(["--state", tmp, "--start-host", "live", "--core-state", str(core)])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        binary = build(args, out / "build")
        catalog = Catalog(root / "assets")
        for label, categories in (("plain", BASE_CATEGORIES), ("spent", BASE_CATEGORIES), ("memory", MEMORY_CATEGORIES)):
            cfg = configure(core, endpoint, calls=3, categories=categories)
            with patch.dict(os.environ, {cfg["credential_ref"]: endpoint.key}), owned_host(args):
                asyncio.run(ready(core))
                if label == "plain":
                    char = ipc(core, "character_create", profile={"display_name": "栖光", "description": "温和的日程伙伴"})["character_id"]
                    ipc(core, "conversation_create", character_id=char)
                with session(args, binary, catalog, out / f"{label}.jsonl") as pet:
                    open_chat(pet)
                    if label == "spent":
                        row = inspect(pet, lambda r: "本次额度已用完" in r["mode"] and bool(r["history"]))
                        assert "可发送" not in row["mode"] and not row["send_enabled"] and row["at_bottom"]
                        pet.quit()
                        continue
                    scope = choose(pet, "栖光", "会话 1")["scope"]
                    mode = control(pet, "inspect")["mode"]
                    if label == "plain":
                        assert "角色记忆未启用 · 新会话不带入旧对话" in mode
                        turn, result = ask_live(pet, core, scope, "我喜欢茶")
                        assert result["turn_state"] == "completed", result["turn_state"]
                        row = inspect(pet, lambda r: "上次回复完成" in r["mode"])
                        assert "未写入长期记忆" in row["history"] and row["at_bottom"]
                        control(pet, "readSelection", seq=turn["seq"], text="我喜欢茶")
                        assert not control(pet, "inspect")["at_bottom"]
                        ask_live(pet, core, scope, "继续")
                        assert not control(pet, "inspect")["at_bottom"]
                        control(pet, "latest")
                        assert control(pet, "inspect")["at_bottom"]
                        _, last = ask_live(pet, core, scope, "最后一条")
                        assert last["turn_state"] == "completed"
                        row = inspect(pet, lambda r: r["history"].count("未写入长期记忆") == 3)
                        assert row["at_bottom"] and not row["send_enabled"]
                        assert "本次额度已用完" in row["mode"] and "可发送" not in row["mode"]
                    else:
                        assert "角色记忆已启用" in mode and "新会话不带入旧对话" not in mode
                    detail = basis(pet, turn, "本回合未启用角色记忆，未纳入长期记忆")
                    assert "近期聊天记录" in detail and "「有效记忆」" in detail
                    pet.quit()
    save(out / "summary.json", dict(provenance(), mode="chat_boundary", status="passed"))


def run_local_acceptance(opts, out):
    out.mkdir(mode=0o700, exist_ok=False)
    meta = dict(provenance(), mode="local_acceptance", status="partial", checks=[])
    save(out / "summary.json", meta)
    with tempfile.TemporaryDirectory(prefix="a9local-", dir="/tmp") as tmp, ExitStack() as stack:
        root = Path(tmp)
        core = root / "core"
        core.mkdir(mode=0o700)
        endpoint = stack.enter_context(provider())
        endpoint.responder = responder
        endpoint.key = uuid.uuid4().hex
        synthetic_art(stack)
        args = parser().parse_args(["--state", tmp, "--start-host", "live", "--core-state", str(core)])
        args.probe, args.node, args.dsh = True, shutil.which("node"), opts.dsh.resolve()
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": .04, "y": .02}}))
        binary = build(args, out / "build")
        catalog = Catalog(root / "assets")

        # The natural-chat host can only replay synchronous extractions. Prepare
        # historical local candidates on the loopback DSH host, as in prepare_state.
        local = local_seed_host(args, stack)
        with owned_host(local):
            initial = asyncio.run(ready(core))
            char_a = ipc(core, "character_create", profile={"display_name": "甲鱼", "description": "温和的日程伙伴"})["character_id"]
            conv_a1 = ipc(core, "conversation_create", character_id=char_a)
            first = {k: conv_a1[k] for k in ("character_id", "conversation_id")}
            char_b = ipc(core, "character_create", profile={"display_name": "乙鱼", "description": "对照角色"})["character_id"]
            conv_b1 = ipc(core, "conversation_create", character_id=char_b)
            peer = {k: conv_b1[k] for k in ("character_id", "conversation_id")}
            verify_negatives(core, first, peer)

            with session(local, binary, catalog, out / "local-seed.jsonl") as pet:
                open_chat(pet)
                choose(pet, "甲鱼", "会话 1")
                src_turn, _ = ask_live(pet, core, first, SOURCE_STATEMENT)
                act(pet, "open")
                source(pet, SOURCE_STATEMENT)
                act(pet, "accept")
                active = act(pet, "active")
                mid = active["target"]
                assert active["version"] == 1 and "工作日：周一" in active["summary"]
                memory(pet, "close")

                pet.quit()
            sid_b = seed(core, peer, "我喜欢绿茶")
            cid_b = ipc(core, "memory_extract", character_id=char_b, source_event_id=sid_b, allow=True)["candidate_id"]
            review(core, char_b, cid_b, "accept")
        check_stopped(initial)

        # 1) Compatibility check: plain live config never sends approved memory, even when present in SQLite.
        a7_cfg = configure(core, endpoint, calls=6, categories=BASE_CATEGORIES)
        stack.enter_context(patch.dict(os.environ))
        with ExitStack() as a7_host:
            with patch.dict(os.environ, {a7_cfg["credential_ref"]: endpoint.key}):
                a7_host.enter_context(owned_host(args))
            a7_status = asyncio.run(ready(core))
            with session(args, binary, catalog, out / "a7-compat.jsonl") as pet:
                open_chat(pet)
                choose(pet, "甲鱼", "会话 1")
                assert "角色记忆未启用" in control(pet, "inspect")["mode"]
                a7_conv2 = choose(pet, "甲鱼")["scope"]
                a7_q = "A7 兼容检查：我的工作日是星期几？"
                a7_turn, a7_res = ask_live(pet, core, a7_conv2, a7_q)
                assert a7_res["response"] == "memory none"
                assert "memory" not in endpoint.archives[a7_q]
                a7_ui = basis(pet, a7_turn, "本回合未启用角色记忆，未纳入长期记忆")
                assert a7_cfg["model"] in a7_ui
                pet.quit()
        check_stopped(a7_status)
        meta["checks"].append("plain_route_and_native_extract_accept")

        # 2) Enabling Memory without updating approved_scope blocks DSH spawn and shows disclosure in UI.
        unapproved = {**a7_cfg, "data_categories": MEMORY_CATEGORIES}
        (core / "live-route.json").write_text(json.dumps(unapproved))
        with ExitStack() as gate_host:
            with patch.dict(os.environ, {a7_cfg["credential_ref"]: endpoint.key}):
                gate_host.enter_context(owned_host(args))
            gate_status = asyncio.run(eventually(
                lambda: request(core, "status"),
                lambda r: r["runtime"] == "approval_required",
                "approval_required not reported",
            ))
            with session(args, binary, catalog, out / "approval-gate.jsonl") as pet:
                open_chat(pet)
                gate_row = inspect(pet, lambda r: "需重新确认接收范围" in r["mode"])
                assert "角色记忆待启用" in gate_row["mode"] and "外发由当前路由显式授权控制" in gate_row["mode"]
                pet.quit()
        asyncio.run(gone(gate_status["host_pid"]))
        asyncio.run(gone(gate_status["core_pid"]))
        meta["checks"].append("memory_scope_grant_gate_and_disclosure")

        # 3) Approved A9 Memory route: v1 adoption, v2 correction, same-conv history filtering, A8 prefix invalidations, forget & recovery.
        a9_cfg = configure(core, endpoint, calls=24, categories=MEMORY_CATEGORIES)
        a9_route = read_route(core)
        with ExitStack() as a9_host:
            with patch.dict(os.environ, {a9_cfg["credential_ref"]: endpoint.key}):
                a9_host.enter_context(owned_host(args))
            a9_status = asyncio.run(ready(core))
            with session(args, binary, catalog, out / "a9-native.jsonl") as pet:
                open_chat(pet)
                # Old A7 turn keeps its historical non-memory mode even while A9 route is active.
                num_a7 = ipc(core, "conversation_status", **a7_conv2)["number"]
                choose(pet, "甲鱼", f"会话 {num_a7}")
                assert "角色记忆已启用" in control(pet, "inspect")["mode"]
                assert "本回合未启用角色记忆，未纳入长期记忆" in basis(pet, a7_turn, "未纳入长期记忆")

                # New empty conversation adopts v1.
                second = choose(pet, "甲鱼")["scope"]
                assert not ipc(core, "conversation_history", **second)["items"]
                q1 = "首轮核对：请问我的工作日是星期几？"
                one, res1 = ask_live(pet, core, second, q1)
                assert res1["response"] == "memory 工作日：周一"
                ui1 = basis(pet, one, "工作日：周一")
                assert "已审核角色记忆" in ui1 and "事实 · v1 · 当前有效" in ui1
                assert f"会话 1，消息 #{src_turn['seq']}" in ui1
                verify_turn_witness(
                    out, "accepted-v1", pet, core, a9_route, second, q1, one, res1,
                    [{"memory_id": mid, "version": 1, "type": "fact", "content": "工作日：周一"}],
                    ui1, endpoint=endpoint,
                )

                # Wrong scope / wrong turn combinations rejected with not_found.
                for wrong in (dict(second, owner_id="another"), first, peer, dict(second, character_id=peer["character_id"])):
                    asyncio.run(expect_rejected(
                        core, "not_found", "turn_memory_context", **wrong,
                        operation=one["operation"], turn_id=one["turn_id"],
                    ))
                asyncio.run(expect_rejected(
                    core, "not_found", "turn_memory_context", **second,
                    operation=one["operation"], turn_id=src_turn["turn_id"],
                ))

                # Excluded candidates/subjects/no-hit & queued turn basis.
                q_excl = "排除核对：牛奶 豆浆 红茶 矿物"
                excl_turn, excl_res = ask_live(pet, core, second, q_excl)
                assert excl_res["response"] == "memory none"
                excl_ui = basis(pet, excl_turn, "本回合已启用角色记忆，未纳入记忆")
                verify_turn_witness(out, "excluded-items", pet, core, a9_route, second, q_excl, excl_turn, excl_res,
                                    [], excl_ui, endpoint=endpoint)

                q_block, q_queue = "排队阻塞：矿物", "排队等待：矿物"
                hold_block = endpoint.hold(q_block)
                try:
                    send_from_field(pet, q_block)
                    inspect(pet, lambda r: r["history"].endswith("回复　memory"))
                    send_from_field(pet, q_queue)
                    inspect(pet, lambda r: q_queue in r["history"])
                    waiting = user_turn(core, second, q_queue)
                    assert "尚无已绑定的上下文" in basis(pet, waiting, "本回合已启用角色记忆，尚无已绑定的上下文")
                finally:
                    hold_block.set()
                asyncio.run(state(core, second, waiting["operation"], "completed"))
                assert "未纳入记忆" in basis(pet, waiting, "本回合已启用角色记忆，未纳入记忆")

                # Interleaving A: visible prefix rendered -> A5 correction to v2 -> prefix withdrawn & stale reply discarded.
                q_inflight_corr = "在途纠正：我的工作日是星期几？"
                hold_corr = endpoint.hold(q_inflight_corr)
                try:
                    send_from_field(pet, q_inflight_corr)
                    inspect(pet, lambda r: r["history"].endswith("回复　memory"))
                    stale_corr = user_turn(core, second, q_inflight_corr)
                    assert endpoint.archives[q_inflight_corr]["memory"] == [{"type": "fact", "content": "工作日：周一"}]
                    act(pet, "open")
                    assert act(pet, "active")["target"] == mid
                    memory(pet, "draft", text="工作日：周二")
                    assert act(pet, "save")["version"] == 2
                    memory(pet, "close")
                finally:
                    hold_corr.set()
                # Revoked use is the public terminal cause. The local basis below
                # distinguishes correction from forgetting without disclosing text.
                asyncio.run(discarded(core, second, stale_corr["operation"], "memory_use_revoked"))
                asyncio.run(ready(core))
                inspect(pet, lambda r: "〔回复失败〕" in r["history"] and not r["history"].endswith("回复　memory"))
                assert "记忆已变更，原回复已撤回" in control(pet, "inspect")["mode"]

                old_v1_ui = basis(pet, one, "已更新")
                assert "当时 v1" in old_v1_ui and "周二" not in old_v1_ui

                # Next turn in SAME conversation adopts v2 AND strips Turn `one`'s invalidated v1 assistant reply from history!
                q2 = "纠正后核对：现在我的工作日是星期几？"
                two, res2 = ask_live(pet, core, second, q2)
                assert res2["response"] == "memory 工作日：周二"
                ui2 = basis(pet, two, "工作日：周二")
                assert "事实 · v2 · 当前有效" in ui2
                rec2 = verify_turn_witness(
                    out, "corrected-v2", pet, core, a9_route, second, q2, two, res2,
                    [{"memory_id": mid, "version": 2, "type": "fact", "content": "工作日：周二"}],
                    ui2, endpoint=endpoint,
                )
                assert "周一" not in json.dumps({k: v for k, v in rec2["outbound_archive"].items()
                                                  if k != "local_date"}, ensure_ascii=False)

                # Interleaving B: snapshot/prefix read in-flight while A5 forget executes -> stale prefix never persists!
                q_inflight_forget = "在途停用：我的工作日是星期几？"
                hold_forget = endpoint.hold(q_inflight_forget)
                snap_entered, snap_release = Event(), Event()
                orig_handle_for_forget = QuickChat.handle

                async def hold_one_snapshot(bridge, key, item):
                    res = await orig_handle_for_forget(bridge, key, item)
                    if (key == "chat_snapshot" and not snap_entered.is_set()
                            and (res.get("stream", {}).get("prefix") or {}).get("text")):
                        snap_entered.set()
                        await asyncio.to_thread(snap_release.wait, 8)
                    return res

                try:
                    send_from_field(pet, q_inflight_forget)
                    live_row = inspect(pet, lambda r: r["cancel_enabled"] and r["history"].endswith("回复　memory"))
                    stale_forget = user_turn(core, second, q_inflight_forget)
                    assert live_row["operation"] == stale_forget["operation"]
                    act(pet, "open")
                    assert act(pet, "active")["target"] == mid
                    with patch.object(QuickChat, "handle", hold_one_snapshot):
                        assert snap_entered.wait(3)
                        try:
                            forgotten_row = act(pet, "forget")
                            assert "已在本机停止使用" in forgotten_row["notice"]
                            assert ipc(core, "stream_prefix", **second, operation=stale_forget["operation"],
                                       turn_id=stale_forget["turn_id"])["prefix"] is None
                        finally:
                            snap_release.set()
                    memory(pet, "close")
                finally:
                    snap_release.set()
                    hold_forget.set()
                asyncio.run(discarded(core, second, stale_forget["operation"], "memory_use_revoked"))
                asyncio.run(ready(core))
                inspect(pet, lambda r: not r["operation"] and not r["history"].endswith("回复　memory"))

                old_forgotten_ui = basis(pet, one, "已在本机停止使用")
                assert "当时 v1" in old_forgotten_ui and "周一" not in old_forgotten_ui and "来源" not in old_forgotten_ui
                q_after_forget = "停用后核对：我的工作日是星期几？"
                after_turn, after_res = ask_live(pet, core, second, q_after_forget)
                assert after_res["response"] == "memory none"
                after_ui = basis(pet, after_turn, "本回合已启用角色记忆，未纳入记忆")
                verify_turn_witness(out, "after-forget", pet, core, a9_route, second, q_after_forget,
                                    after_turn, after_res, [], after_ui, endpoint=endpoint)
                assert any(r["content"] == SOURCE_STATEMENT for r in asyncio.run(history(core, first)))

                # Close & reopen QuickChat window, and fence delayed turn_memory_context across rebind.
                control(pet, "close")
                open_chat(pet)
                assert "当时 v1" in basis(pet, one, "已在本机停止使用")
                entered, release, rebound = Event(), Event(), Event()
                orig_mem_call = QuickChat.memory_call
                orig_handle = QuickChat.handle

                async def mark_rebind(bridge, key, item):
                    res = await orig_handle(bridge, key, item)
                    if key == "chat_bind" and res.get("binding") == peer:
                        rebound.set()
                    return res

                def delay_basis(bridge, method, item):
                    res = orig_mem_call(bridge, method, item)
                    if method == "turn_memory_context":
                        entered.set()
                        assert release.wait(4.8)
                    return res

                with patch.object(QuickChat, "memory_call", delay_basis), patch.object(QuickChat, "handle", mark_rebind):
                    select_turn(pet, one)
                    control(pet, "basis")
                    assert entered.wait(2)
                    try:
                        control(pet, "character", title="乙鱼")
                        inspect(pet, lambda r: not r["busy"] and r["character"] == "乙鱼")
                        control(pet, "bind")
                        assert rebound.wait(2)
                    finally:
                        release.set()
                    switched = inspect(pet, lambda r: r["send_enabled"] and r["scope"] == peer)
                    assert not switched["basis"]

                # Core crash & new Renderer recovery on active conversation `second`.
                old_pids = ipc(core, "status")
                os.kill(old_pids["core_pid"], signal.SIGKILL)
                asyncio.run(ready(core, lambda r: r["core_pid"] != old_pids["core_pid"]))
                check_stopped(old_pids, host=False)
                pet.quit()

            with session(args, binary, catalog, out / "a9-recovered.jsonl") as pet2:
                open_chat(pet2)
                num_second = ipc(core, "conversation_status", **second)["number"]
                choose(pet2, "甲鱼", f"会话 {num_second}")
                assert "当时 v1" in basis(pet2, one, "已在本机停止使用")
                q_rec = "恢复后核对：我的工作日是星期几？"
                rec_turn, rec_res = ask_live(pet2, core, second, q_rec)
                assert rec_res["response"] == "memory none"
                rec_ui = basis(pet2, rec_turn, "本回合已启用角色记忆，未纳入记忆")
                verify_turn_witness(out, "recovered", pet2, core, a9_route, second, q_rec,
                                    rec_turn, rec_res, [], rec_ui, endpoint=endpoint)

                # Archive & restore conversation: archived rejects basis, and restore advances conversation_version
                # fencing pre-archive turns to "当前无权查看内容或来源" while keeping historical mode/recipient.
                ipc(core, "conversation_archive", **second)
                asyncio.run(expect_rejected(core, "archived", "turn_memory_context", **second,
                                            operation=one["operation"], turn_id=one["turn_id"]))
                ipc(core, "conversation_resume", **second)
                choose(pet2, "甲鱼", f"会话 {num_second}")
                restored_ui = basis(pet2, one, "当前无权查看内容或来源")
                assert "已审核角色记忆" in restored_ui and "当时 v1" in restored_ui
                pet2.quit()
        check_stopped(a9_status)
        meta["checks"].append("v1_v2_forget_inflight_prefix_archive_and_recovery")

        # 4) Config change (disabling Memory / changing grant / ordinary Host) never rewrites historical turn mode,
        #    and withdraws content/sources ("当前无权查看内容或来源") when active grant no longer matches!
        with ExitStack() as grant_host:
            # First create a current v1 memory on 乙鱼 under grant G_b1, then switch to grant G_b2 (Memory disabled).
            g_b1 = configure(core, endpoint, calls=4, categories=MEMORY_CATEGORIES)
            with patch.dict(os.environ, {g_b1["credential_ref"]: endpoint.key}):
                grant_host.enter_context(owned_host(args))
            s_b1 = asyncio.run(ready(core))
            peer2_conv = ipc(core, "conversation_create", character_id=char_b)
            peer2 = {k: peer2_conv[k] for k in ("character_id", "conversation_id")}
            ipc(core, "submit", **peer2, operation="b1-mem-op", text="请问我平时喝什么绿茶？")
            b1_res = asyncio.run(state(core, peer2, "b1-mem-op", "completed"))
            assert b1_res["response"] == "memory 喜欢：绿茶"
            b1_turn = user_turn(core, peer2, "请问我平时喝什么绿茶？")
        check_stopped(s_b1)

        # Switch to A7 non-memory config G_b2 and inspect `b1_turn`: current mode is 文字路由 / 角色记忆未启用,
        # while `b1_turn` preserves the original model + `已审核角色记忆` and withdraws `绿茶` content/sources!
        g_b2 = configure(core, endpoint, calls=4, categories=BASE_CATEGORIES)
        with ExitStack() as switched_host:
            with patch.dict(os.environ, {g_b2["credential_ref"]: endpoint.key}):
                switched_host.enter_context(owned_host(args))
            s_b2 = asyncio.run(ready(core))
            with session(args, binary, catalog, out / "config-switched.jsonl") as pet3:
                open_chat(pet3)
                choose(pet3, "乙鱼", f"会话 {peer2_conv['number']}")
                mode3 = control(pet3, "inspect")["mode"]
                assert "角色记忆未启用" in mode3 and g_b2["model"] in mode3
                b1_ui = basis(pet3, b1_turn, "当前无权查看内容或来源")
                assert g_b1["model"] in b1_ui and "已审核角色记忆" in b1_ui
                assert "当时 v1" in b1_ui and "绿茶" not in b1_ui and "来源 · 会话" not in b1_ui
                pet3.quit()
        check_stopped(s_b2)
        meta["checks"].append("config_and_grant_switch_preserves_turn_mode_and_withdraws_content")

        # 5) Rehearse the exact two-stage prepare -> 3-call trial flow on loopback synthetic service.
        trial_core = root / "rehearsal-core"
        prep_meta = prepare_state(opts, trial_core, out / "rehearsal-prepare")
        with provider() as trial_ep:
            trial_ep.responder = responder
            trial_ep.key = uuid.uuid4().hex
            cfg = configure(trial_core, trial_ep, calls=3, categories=MEMORY_CATEGORIES)
            with patch.dict(os.environ, {cfg["credential_ref"]: trial_ep.key}):
                trial_meta = run_three_call_trial(opts, trial_core, out / "rehearsal-trial", endpoint=trial_ep)
            assert len(trial_ep.requests) == 3 and trial_ep.discovery_requests == 0
        assert prep_meta["live_admissions"] == 0 and trial_meta["admissions_used"] == 3
        meta["checks"].append("two_stage_prepare_and_three_call_trial_rehearsal")

    meta["status"] = "passed"
    save(out / "summary.json", meta)


def main():
    os.umask(0o077)
    if not __debug__:
        raise ValueError("acceptance requires Python assertions enabled")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--chat-boundary", action="store_true")
    mode.add_argument("--residency", action="store_true")
    mode.add_argument("--prepare-state", type=Path)
    mode.add_argument("--live-state", type=Path)
    opts = cli.parse_args()
    out = opts.output.expanduser().resolve()
    if opts.chat_boundary:
        check_chat_boundary(opts, out)
    elif opts.residency:
        measure_residency(opts, out)
    elif opts.prepare_state:
        prepare_state(opts, opts.prepare_state.expanduser().resolve(), out)
    elif opts.live_state:
        run_three_call_trial(opts, opts.live_state.expanduser().resolve(), out)
    else:
        run_local_acceptance(opts, out)


if __name__ == "__main__":
    main()
