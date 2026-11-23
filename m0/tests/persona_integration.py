"""macOS Host/Core/pinned DSH regression with synthetic Persona inputs and evidence."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
from unittest.mock import patch

from aetheria_m0.__main__ import request
from aetheria_m0.history import encode
from aetheria_m0.memory import digest
from aetheria_m0.store import Store, VERSION
from m0.tests.identity_integration import expect_rejected, history, seeing_delta, send, state
from m0.tests.integration import check, gone, host, ready
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation


def seed(path):
    with patch("aetheria_m0.store.VERSION", 4), patch("aetheria_m0.memory.RULES_VERSION", "zh-fixture-1"):
        store = Store(path)
        try:
            card, scope = new_conversation(store)
            store.submit("v4-history", "我喜欢咖啡", scope=scope)
            event = store.db.execute("SELECT source_event_id FROM experience_sources").fetchone()[0]
            candidate = store.memory.extract(scope.character_id, event)["candidate_id"]
            memory = store.memory.review(scope.character_id, candidate, "v4-approved", {
                "action": "accept", "expected_version": 1,
            })
        finally:
            store.close()
    return card, {"character_id": scope.character_id, "conversation_id": scope.conversation_id}, memory["memory_id"]


async def exercise(root, endpoint, config, card, scope, existing_memory):
    character = {"character_id": scope["character_id"]}

    async def persona(method, **data):
        return await request(root, "persona_" + method, **character, **data)

    async def memory(method, **data):
        return await request(root, "memory_" + method, **character, **data)

    async def control(action, version, key, **fields):
        return await persona("control", request_key=key,
                             change={"action": action, "expected_persona_version": version, **fields})

    async def candidate(seed_name, text, count, version, other):
        refs = []
        for i in range(count):
            op = f"{seed_name}-{i}"
            chat = scope if i % 2 == 0 else other
            await send(root, chat, op, text)
            await state(root, chat, op, "completed")
            event = next(row["source_event_id"] for row in await history(root, chat)
                         if row["operation"] == op and row["kind"] == "user")
            refs.append(event)
            extracted = await memory("extract", source_event_id=event, allow=True)
        reviewed = await memory("review", target_id=extracted["candidate_id"], request_key="memory-" + seed_name,
                                change={"action": "accept", "expected_version": 1})
        args = {"memory_id": reviewed["memory_id"], "memory_version": 1,
                "expected_persona_version": version, "permission_version": 1}
        await expect_rejected(root, "evidence_unavailable", "persona_evaluate", **character, **args)
        proposal = await persona("evaluate", allow=True, **args)
        check(await persona("evaluate", allow=True, **args) == proposal, "same evidence changed candidate")
        detail = await persona("inspect", candidate_id=proposal["candidate_id"])
        check({row["source_event_id"] for row in detail["evidence_refs"]} == set(refs), "evidence changed")
        check(detail["subject_actor_id"] == card["actor_id"], "wrong subject")
        return reviewed["memory_id"], proposal["candidate_id"]

    async def capture(chat, label):
        op, prompt = "op-" + label, "recall:" + label
        await send(root, chat, op, prompt)
        await state(root, chat, op, "completed")
        status = await request(root, "status")
        archive = endpoint.archives[prompt]
        check(status["context"]["persona_version"] == archive["persona"]["version"], "wrong context version")
        check(status["context"]["persona_hash"] == digest(archive["persona"]), "wrong Persona fingerprint")
        check(len(encode(archive)) <= 8192, "fixture exceeded Context estimate")
        return archive, status["context"]["persona_hash"]

    async with host(root, endpoint, config, persona=True) as (process, initial):
        check(initial["schema"] == VERSION, "v4 was not migrated")
        await state(root, scope, "v4-history", "completed")
        check((await memory("search"))["items"][0]["id"] == existing_memory, "v4 memory did not survive")
        check((await persona("get"))["fields"] == {}, "migration rewrote Persona")
        second = {**character, "conversation_id": (await request(root, "conversation_create", **character))["conversation_id"]}
        peer = await request(root, "character_copy", **character)
        peer_scope = {"character_id": peer["character_id"]}
        peer_scope["conversation_id"] = (await request(root, "conversation_create", **peer_scope))["conversation_id"]

        habit, proposed = await candidate("habit", "我们完成了散步", 2, 1, second)
        change = {"candidate_id": proposed, "expected_candidate_version": 1}
        await expect_rejected(root, "invalid_request", "persona_control", **character, request_key="auto",
                              change={"action":"auto", "expected_persona_version":1, **change})
        applied = await control("accept", 1, "accept-habit", **change)
        check(await control("accept", 1, "accept-habit", **change) == applied, "review replay changed state")
        _, pending = await candidate("pending", "我观察到你主动了解园艺", 2, 2, second)
        archive_a, hash_a = await capture(scope, "growth-first")
        archive_b, hash_b = await capture(second, "growth-second")
        check(archive_a["persona"] == archive_b["persona"] and hash_a == hash_b, "Conversation isolated Persona")
        check(archive_a["persona"]["fields"]["habit"]["value"] == "愿意陪伴散步", "approved field not at Provider")
        peer_context, _ = await capture(peer_scope, "growth-peer")
        check(peer["display_name"] == card["display_name"] and peer_context["persona"]["fields"] == {}, "peer leak")

        async def ledger():
            return {
                "head": await persona("get"),
                "pending": await persona("inspect", candidate_id=pending),
                "versions": await persona("versions"),
                "audit": await persona("audit"),
            }

        before = await ledger()
        current = await request(root, "status")
        old = current["dsh_pid"]
        os.kill(old, signal.SIGKILL)
        current = await ready(root, lambda row: row["dsh_pid"] != old)
        check(await ledger() == before, "DSH restart changed Persona")
        old = current["core_pid"]
        os.kill(old, signal.SIGKILL)
        current = await ready(root, lambda row: row["core_pid"] != old)
        check(await ledger() == before, "Core restart changed Persona")
        process.kill()
        await process.wait()
        await gone(current["core_pid"])
        await gone(current["dsh_pid"])

    async with host(root, endpoint, config, persona=True):
        check(await ledger() == before, "Host restart changed Persona")
        archived, hash_restarted = await capture(scope, "growth-restarted")
        check(archived["persona"] == archive_a["persona"] and hash_restarted == hash_a, "rebuild changed Persona")
        hold = endpoint.hold("recall:growth-in-flight")
        try:
            await send(root, scope, "revoked-turn", "recall:growth-in-flight")
            await seeing_delta(root, scope, "revoked-turn")
            await memory("review", target_id=habit, request_key="forget-habit",
                         change={"action":"forget", "expected_version":1})
            failed = await state(root, scope, "revoked-turn", "failed")
            check(failed["response"] is None, "old Context reply was committed")
            events = await request(root, "events", operation="revoked-turn", after=0, **scope)
            check(not events["deltas"], "revoked deltas stayed in stream")
        finally:
            hold.set()
        invalid = await persona("inspect", candidate_id=proposed)
        check(invalid["evidence_state"] == "invalid" and invalid["after"] is None, "forgotten data remained visible")
        result = await control("rollback", 2, "rollback-habit", target_version=2)
        check(result["version"] == 3, "rollback overwrote parent")
        rolled = await persona("get")
        check(rolled["parent_version"] == 2 and rolled["restored_from"] == 2 and not rolled["evidence_refs"],
              "rollback restored forgotten references")
        after, _ = await capture(scope, "growth-after-forget")
        check(after["persona"]["fields"] == {} and "愿意陪伴散步" not in str(after) and "我们完成了散步" not in str(after),
              "forgotten field or source reached Provider")
        old_response_turn = next(turn for turn in after["turns"]
                                 if any(e["text"] == "recall:growth-restarted" for e in turn["entries"] if "text" in e))
        check(all(e["role"] != "assistant" for e in old_response_turn["entries"]), "old derived reply reused")
        _, revoked = await candidate("revocable", "我观察到你先给短结论再解释", 2, 3, second)
        await control("accept", 3, "accept-revocable", candidate_id=revoked, expected_candidate_version=1)
        archived = await request(root, "character_archive", **character, expected_version=card["version"])
        restored = await request(root, "character_restore", **character, expected_version=archived["version"])
        check(restored["permission_version"] > 1, "permission revision did not advance")
        await control("rollback", 4, "rollback-revoked", target_version=4)
        final, _ = await capture(scope, "growth-after-revoke")
        check(final["persona"] == {"version":5, "fields":{}}, "old grants restored")
        return {"schema": VERSION, "same_named_character_isolated": True, "cross_conversation_persona": True,
                "restarts": ["dsh", "core", "host"], "reconstructed_matching_persona_hash": hash_a == hash_restarted,
                "persona_versions": [item["version"] for item in (await persona("versions"))["items"]],
                "revoked_turn": failed["turn_state"], "late_reply_omitted": True, "old_derived_reply_omitted": True,
                "old_grant_rollback_blocked": True, "forgotten_rollback_blocked": True,
                "committed_and_pending_durable": True, "valid_evidence_per_proposal": 2}


async def main(config):
    check(os.uname().sysname == "Darwin", "This evidence command targets macOS")
    with tempfile.TemporaryDirectory(prefix="am12-") as tmp, provider() as endpoint:
        root = Path(tmp)
        path = root / "core.sqlite"
        card, scope, memory = seed(path)
        inode = path.stat().st_ino
        report = await exercise(root, endpoint, config, card, scope, memory)
        with sqlite3.connect(path) as db:
            check(not db.execute("PRAGMA foreign_key_check").fetchall(), "foreign key violation")
        check(path.stat().st_ino == inode, "database replaced")
        report["migration"] = {"from":4, "to":VERSION, "same_file":True, "existing_memory_preserved":True}
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    asyncio.run(main(parser.parse_args()))
