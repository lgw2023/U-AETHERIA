"""Real macOS DSH, private IPC and restart validation with synthetic evidence."""
import argparse
import asyncio
from contextlib import closing, suppress
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.history import TOKEN_BUDGET, encode
from aetheria_m0.identity import now_ms
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.store import Store, VERSION
from aetheria_m0.wire import ProtocolError
from m0.tests.context_integration import count_effects
from m0.tests.identity_integration import expect_rejected, history, seeing_delta, send, state
from m0.tests.integration import check, eventually, gone, host, ready
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source
from m0.tests.test_social import JOINT, SHARING


def seed(path):
    with patch("aetheria_m0.store.VERSION", 5), patch("aetheria_m0.memory.RULES_VERSION", "zh-fixture-2"):
        with closing(Store(path)) as store:
            card, scope = new_conversation(store)
            character = card["character_id"]
            store.persona.control(character, "v5-persona", {
                "action":"edit", "expected_persona_version":1, "field_id":"interest",
                "value":{"value":"园艺", "scene":"户外"},
            })
            event = source(store, scope, "v5-op", "我喜欢咖啡")
            cid = store.memory.extract(character, event)["candidate_id"]
            memory = store.memory.review(character, cid, "v5-memory", {"action":"accept","expected_version":1})
            return card, {"character_id":character,"conversation_id":scope.conversation_id}, event, memory["memory_id"]


async def approved_memory(root, scope, label, text, count=1):
    character = {"character_id":scope["character_id"]}
    for i in range(count):
        op = f"{label}-{i}"
        await send(root, scope, op, text)
        await state(root, scope, op, "completed")
        event = next(row["source_event_id"] for row in await history(root, scope)
                     if row["operation"]==op and row["kind"]=="user")
        extracted = await request(root, "memory_extract", **character, source_event_id=event, allow=True)
    item = await request(root, "memory_review", **character, target_id=extracted["candidate_id"],
                         request_key=f"memory-{label}", change={"action":"accept","expected_version":1})
    return item["memory_id"]


async def exercise(root, endpoint, config, card, scope, original_event, old_memory):
    character = {"character_id":card["character_id"]}
    actor = {"subject_actor_id":card["actor_id"]}

    async def local(method, **data):
        return await request(root, method, **character, **data)

    async def review(domain, op, action, expected, candidate):
        return await local(domain+"_review", request_key=op, change={
            "action":action,"expected_version":expected,"candidate_id":candidate,
        })

    async def memory(label, text, n=1):
        return await approved_memory(root, scope, label, text, n)

    async def relation(mid, subject, dimension, version):
        return await local("relationship_evaluate", allow=True, memory_id=mid, memory_version=1,
                           subject_actor_id=subject, dimension=dimension, expected_version=version,
                           permission_version=1)

    async def capture(chat, marker):
        prompt = f"recall:{marker}"
        await send(root, chat, marker, prompt)
        await state(root, chat, marker, "completed")
        archive = endpoint.archives[prompt]
        check(len(encode(archive)) <= TOKEN_BUDGET, "test Context crossed 8192-byte budget")
        return archive.get("social", {})

    async with host(root, endpoint, config, social=True, emotion_windows=True) as (proc, initial):
        check(initial["schema"]==VERSION, "schema 6 migration missing")
        check((await local("persona_get"))["version"]==2, "v5 persona changed")
        check(any(row["source_event_id"]==original_event for row in await history(root, scope)), "v5 Experience changed")
        check((await local("memory_search"))["items"][0]["id"]==old_memory, "v5 Memory changed")
        owner = (await request(root, "owner"))["actor_id"]
        external = (await local("memory_external_create", label="同事"))["subject_actor_id"]
        peer = await request(root, "character_copy", **character)
        peer_scope = {"character_id":peer["character_id"]}
        peer_scope["conversation_id"] = (await request(root, "conversation_create", **peer_scope))["conversation_id"]
        item = await memory("shared", JOINT, 2)
        trust = (await relation(item, owner, "trust", 0))["candidate_id"]
        pending = (await relation(item, owner, "familiarity", 0))["candidate_id"]
        await review("relationship", "approve-trust", "accept", 0, trust)
        check((await local("relationship_inspect", candidate_id=pending))["status"]=="stale", "stale review remained usable")
        ext_item = await memory("external", f"我记录对象[{external}]和你一起核对了拼图步骤", 2)
        ext_candidate = (await relation(ext_item, external, "familiarity", 0))["candidate_id"]
        await review("relationship", "approve-external", "accept", 0, ext_candidate)
        share = await memory("sharing", SHARING, 2)
        close = (await relation(share, owner, "intimacy", 1))["candidate_id"]
        await review("relationship", "approve-sharing", "accept", 1, close)
        await expect_rejected(root, "invalid_request", "relationship_review", **character, request_key="bad",
                              change={"action":"grant_consent","expected_version":2,"candidate_id":close})
        await expect_rejected(root, "invalid_request", "proactive_submit", **character)
        await send(root, scope, "tool-policy", "replay-review")
        denied = await state(root, scope, "tool-policy", "completed")
        check(denied["tools"] and denied["effect_state"] != "succeeded" and not count_effects(root),
              "tool ran without explicit approval")
        check(not await capture(peer_scope, "same-name-peer"), "actor's social states leaked to same-name peer")
        recent = await memory("walk", "我们完成了散步")
        emotion = await local("emotion_evaluate", **actor, allow=True, memory_id=recent, memory_version=1,
                              permission_version=1, expected_version=0, policy="window_hold", ttl_ms=20_000)
        eid = emotion["candidate_id"]
        await review("emotion", "approve-emotion", "accept", 0, eid)

        async def ledger():
            return {"owner":await local("relationship_get", subject_actor_id=owner),
                    "external":await local("relationship_get", subject_actor_id=external),
                    "stale":await local("relationship_inspect", candidate_id=pending),
                    "rel_audit":await local("relationship_audit"),
                    "emotion":await local("emotion_get", **actor),
                    "emo_audit":await local("emotion_audit")}

        before = await ledger()
        first = await capture(scope, "before-restart")
        check(set(first["relationship"]["state"])=={"trust","intimacy"} and external not in str(first),
              "incorrect relationship scope at Provider")
        check(first["emotion"]["state"]=="settled" and first["emotion"]["subject_actor_id"]==actor["subject_actor_id"],
              "active character emotion not sent")
        current = await request(root, "status")
        for process_field in ("dsh_pid","core_pid"):
            pid = current[process_field]
            os.kill(pid, signal.SIGKILL)
            current = await ready(root, lambda row: row[process_field]!=pid)
            check(await ledger()==before, f"{process_field} restart changed state")
        proc.kill()
        await proc.wait()
        await gone(current["core_pid"])
        await gone(current["dsh_pid"])

    async with host(root, endpoint, config, social=False, emotion_windows=True):
        check(await ledger()==before, "Host restart changed state")
        check(not await capture(scope, "projection-disabled"), "normal Context used social state")
        await local("memory_review", target_id=item, request_key="forget-joint",
                    change={"action":"forget","expected_version":1})
        revoked = await local("relationship_inspect", candidate_id=trust)
        check("forgotten" in revoked["invalidations"] and not revoked["evidence_refs"], "trust retained forgotten evidence")
        check((await local("relationship_inspect", candidate_id=pending))["status"]=="invalid", "candidate did not invalidate")
    # Host stays stopped through the absolute expiry. No task runner is involved.
    expiry = before["emotion"]["valid_until"]
    check(now_ms()<expiry, "fixture exhausted its window before stopping Host")
    requests = sum(endpoint.requested.values())
    await asyncio.sleep(max(0, (expiry-now_ms())/1000)+0.05)
    async with host(root, endpoint, config, social=True, emotion_windows=True):
        check(sum(endpoint.requested.values())==requests, "restart replayed an expired behavior")
        emotion = await local("emotion_get", **actor)
        check((emotion["state"],emotion["validity"],emotion["version"])==("unknown","expired",1), "expired state reused")
        final = await capture(scope, "after-offline-expiry")
        check("emotion" not in final and set(final["relationship"]["state"])=={"intimacy"}, "stale Social projection")
        check(not count_effects(root), "unauthorized effect occurred")
        check((await local("persona_get"))["version"]==2, "emotion changed Persona")
    return {"schema":VERSION, "restarts":["dsh","core","host"], "ledgers_preserved":True,
            "owner_external_and_same_name_isolation":True, "tool_privilege_escalation":False,
            "core_has_social_consent_or_proactive_writes":False, "projection_default_off":True,
            "forgotten_relationship_absent":True, "expired_during_host_stop":True,
            "expired_emotion_in_context":False, "expired_behavior_replayed":False,
            "prior_persona_memory_and_experience_intact":True}


def review_fault_environment(directory, method, key):
    # Freeze the genuine Core after the review commits and before it can
    # process another frame. The public IPC invocation is otherwise unchanged.
    directory.mkdir()
    (directory/"sitecustomize.py").write_text(f'''
import sys
if "_core" in sys.argv:
    import os
    import signal
    from aetheria_m0.core import Core

    command = Core.command

    async def stop_after_correction(self, request):
        result = await command(self, request)
        if request.get("method") == {method!r} and request.get("request_key") == {key!r}:
            os.kill(os.getpid(), signal.SIGSTOP)
        return result

    Core.command = stop_after_correction
''')
    return {**os.environ, "PYTHONPATH": str(directory.absolute()) + os.pathsep + str(Path.cwd())}


async def correction_exercise(root, endpoint, config):
    env = review_fault_environment(root.parent/"fault", "relationship_review", "cold-correct-trust")
    async with host(root, endpoint, config, social=True, env=env):
        owner = (await request(root, "owner"))["actor_id"]
        role = await request(root, "character_create", profile={"display_name":"同名"})
        peer = await request(root, "character_copy", character_id=role["character_id"])

        async def conversation(card):
            character = {"character_id":card["character_id"]}
            chat = await request(root, "conversation_create", **character)
            return {**character, "conversation_id":chat["conversation_id"]}

        async def accept(scope, memory, dimension, version, label, scope_id=VISIBILITY):
            character = {"character_id":scope["character_id"]}
            proposal = await request(root, "relationship_evaluate", **character, allow=True,
                                     subject_actor_id=owner, scope_id=scope_id, dimension=dimension,
                                     memory_id=memory, memory_version=1, expected_version=version, permission_version=1)
            await request(root, "relationship_review", **character, request_key=label, change={
                "action":"accept", "expected_version":version, "candidate_id":proposal["candidate_id"],
            })

        async def correct(scope, key, version):
            return await request(root, "relationship_review", character_id=scope["character_id"],
                                 request_key=key, change={"action":"correct", "expected_version":version,
                                                          "subject_actor_id":owner, "scope_id":VISIBILITY,
                                                          "dimension":"trust"})

        async def relation(scope, scope_id):
            return await request(root, "relationship_get", character_id=scope["character_id"],
                                 subject_actor_id=owner, scope_id=scope_id)

        async def assert_discarded(scope, op):
            failed = await state(root, scope, op, "failed")
            check(failed["response"] is None, "invalidated reply was committed")
            rows = [row for row in await history(root, scope) if row["operation"]==op]
            check(not any(row["kind"]=="assistant" for row in rows), "invalidated assistant history was stored")
            check(any(row["kind"]=="terminal" and row["content"]=="social_context_invalidated" for row in rows),
                  "old turn failed for a reason other than the correction")
            events = await request(root, "events", operation=op, after=0, **scope)
            check(not events["deltas"], "invalidated deltas remained visible")
            return [row["state"] for row in rows if row["kind"]=="terminal"]

        async def start_held(scope, op):
            prompt = f"social:{op}"
            await send(root, scope, op, prompt)
            await seeing_delta(root, scope, op)
            archive = endpoint.archives[prompt]
            check(archive["social"]["relationship"]["state"]["trust"]=="observed_followthrough",
                  "held response lacked the original trust label")
            return await request(root, "get", operation=op, **scope)

        chat, peer_chat = await conversation(role), await conversation(peer)
        shared = await approved_memory(root, chat, "correction-shared", JOINT, 2)
        sharing = await approved_memory(root, chat, "correction-sharing", SHARING, 2)
        peer_shared = await approved_memory(root, peer_chat, "correction-peer", JOINT, 2)
        await accept(chat, shared, "trust", 0, "trust")
        await accept(chat, shared, "familiarity", 1, "familiarity")
        await accept(chat, sharing, "intimacy", 2, "intimacy")
        await accept(chat, shared, "trust", 0, "scoped-trust", chat["conversation_id"])
        await accept(peer_chat, peer_shared, "trust", 0, "peer-trust")
        scoped_before = await relation(chat, chat["conversation_id"])
        peer_before = await relation(peer_chat, VISIBILITY)

        hold = endpoint.hold("social:late-live")
        try:
            await start_held(chat, "late-live")
            await correct(chat, "live-correct-trust", 3)
        finally:
            hold.set()
        live = await assert_discarded(chat, "late-live")
        await send(root, chat, "after-correction", "social:after-correction")
        check((await state(root, chat, "after-correction", "completed"))["response"]=="trust unknown",
              "new turn used the corrected label")
        archive = endpoint.archives["social:after-correction"]
        dimensions = set(archive["social"]["relationship"]["state"])
        check(dimensions=={"intimacy", "familiarity"}, "correction altered another dimension or retained trust")
        check(await relation(chat, chat["conversation_id"])==scoped_before, "conversation trust was corrected")
        check(await relation(peer_chat, VISIBILITY)==peer_before, "other Character trust was corrected")

        hold = endpoint.hold("social:late-cold")
        old = await start_held(peer_chat, "late-cold")
        pid = (await request(root, "status"))["core_pid"]
        review = asyncio.create_task(correct(peer_chat, "cold-correct-trust", 1))
        try:
            async def stopped():
                return subprocess.check_output(["/bin/ps", "-o", "state=", "-p", str(pid)]).strip()

            await eventually(stopped, lambda status: status.startswith(b"T"), "Core did not stop after commit")
            hold.set()
            runtime = SimpleNamespace(node=config.node.resolve(), dsh=config.dsh.resolve(), state=root,
                                      fixture_faults=False, provider_port=endpoint.server_port)
            native_target = [{"messageId":old["message"], "turn":old["turn"], "terminal":True}]
            async with DSHAdapter.open(runtime, "m0-"+uuid4().hex) as witness:
                async def read_native():
                    rows = [row async for row in witness.reconcile_session(old["session"], native_target)]
                    return rows[0] if rows else {}

                native = await eventually(read_native, lambda row: row.get("state")=="known",
                                          "DSH did not persist a native terminal while Core was stopped")
                check(native["kind"]=="completed" and
                      [message["text"] for message in native["messages"]]==["trust observed_followthrough"],
                      "native cold proof lacked the exact stale reply")
            os.kill(pid, signal.SIGKILL)
            await ready(root, lambda row: row["core_pid"]!=pid)
            cold = await assert_discarded(peer_chat, "late-cold")
            check(cold==["unknown", "failed"], "restarted Core did not reject the native completion in cold reconciliation")
            check(endpoint.requested["social:late-cold"]==1, "cold reconciliation replayed the operation")
            check(await relation(chat, chat["conversation_id"])==scoped_before,
                  "reconciliation altered the unrelated conversation scope")
        finally:
            hold.set()
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGCONT)
            with suppress(EOFError, OSError, ProtocolError):
                await review
    return {"live_terminal_history":live, "cold_terminal_history":cold, "native_cold_terminal":native["kind"],
            "native_requests":endpoint.requested["social:late-cold"], "old_assistant_and_deltas_visible":False,
            "remaining_dimensions":sorted(dimensions), "other_character_and_conversation_scope_preserved":True}


async def main(config):
    check(os.uname().sysname=="Darwin", "This evidence command targets macOS")
    with tempfile.TemporaryDirectory(prefix="am13-") as temp, provider() as endpoint:
        root = Path(temp)
        path = root/"core.sqlite"
        card, scope, event, memory = seed(path)
        inode = path.stat().st_ino
        report = await exercise(root, endpoint, config, card, scope, event, memory)
        with closing(sqlite3.connect(path)) as db:
            check(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign-key violation")
        check(path.stat().st_ino==inode, "database file was replaced")
        report["same_database_file"] = True
        report["relationship_correction"] = await correction_exercise(root/"c", endpoint, config)
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    asyncio.run(main(parser.parse_args()))
