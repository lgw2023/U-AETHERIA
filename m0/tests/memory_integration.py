"""Real macOS DSH and restart coverage for scoped, human-reviewed Memory."""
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
from aetheria_m0.store import Store, VERSION
from m0.tests.identity_integration import expect_rejected, history, send, state
from m0.tests.integration import check, gone, host, ready
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import create_v2, new_conversation


def seed_v3(path):
    create_v2(path)
    with patch("aetheria_m0.store.VERSION", 3):
        store = Store(path)
        card, scope = new_conversation(store)
        store.submit("v3-preexisting", "普通旧发言", scope=scope)
        original_source = store.db.execute("SELECT source_event_id FROM experience_sources").fetchone()[0]
        store.close()
    return card, {"character_id": card["character_id"], "conversation_id": scope.conversation_id}, original_source


async def exercise(root, endpoint, config, card, scope, original_source):
    character = {"character_id": card["character_id"]}

    async def memory(method, **fields):
        return await request(root, "memory_" + method, **character, **fields)

    async def candidate(operation, text):
        await send(root, scope, operation, text)
        await state(root, scope, operation, "completed")
        source = next(row["source_event_id"] for row in await history(root, scope)
                      if row["operation"] == operation and row["kind"] == "user")
        result = await memory("extract", source_event_id=source, allow=True)
        check(await memory("extract", source_event_id=source, allow=True) == result, "source replay changed candidate")
        return result["candidate_id"], source

    async def review(target, key, action, version=1, **fields):
        return await memory("review", target_id=target, request_key=key,
                            change={"action": action, "expected_version": version, **fields})

    async with host(root, endpoint, config) as (proc, initial):
        check(initial["schema"] == VERSION, "V3 did not migrate")
        old_rows = await history(root, scope)
        check(any(row["source_event_id"] == original_source for row in old_rows), "V3 source ID changed")
        check(not (await memory("candidates"))["items"], "V3 source auto-extracted during migration")
        check(not (await memory("search"))["items"], "V3 source auto-promoted during migration")
        owner = (await request(root, "owner"))["actor_id"]
        await expect_rejected(root, "evidence_unavailable", "memory_extract", **character, source_event_id=original_source)
        await expect_rejected(root, "not_found", "memory_extract", **character, allow=True, source_event_id="legacy-op")
        accepted, coffee_source = await candidate("favorite", "我喜欢咖啡")
        pending, _ = await candidate("workday", "我的工作日是周五")
        rejected, _ = await candidate("walk", "我们完成了散步")
        evidence = (await memory("inspect", candidate_id=accepted))["evidence_refs"]
        check(evidence[0]["actor_id"] == owner and evidence[0]["source_event_id"] == coffee_source,
              "candidate lost scoped evidence")
        check(not (await memory("search"))["items"], "unreviewed candidates visible")
        result = await review(accepted, "review-favorite", "accept")
        memory_id = result["memory_id"]
        check(await review(accepted, "review-favorite", "accept") == result, "approve replay changed result")
        await review(rejected, "reject-walk", "reject")
        corrected = await review(memory_id, "correct-favorite", "correct", 1, content="喜欢：茶")
        check(corrected["version"] == 2, "correction did not create new version")

        async def snapshot():
            return {"pending": await memory("inspect", candidate_id=pending),
                    "rejected": await memory("inspect", candidate_id=rejected),
                    "active": await memory("search", query={"subject_actor_id": owner}),
                    "audit": await memory("audit")}

        committed = await snapshot()
        check(committed["pending"]["status"] == "pending" and committed["rejected"]["status"] == "rejected",
              "candidate review state missing")
        check(committed["active"]["items"][0]["content"] == "喜欢：茶", "old version still current")
        current = await request(root, "status")
        old_dsh = current["dsh_pid"]
        os.kill(old_dsh, signal.SIGKILL)
        current = await ready(root, lambda row: row["dsh_pid"] != old_dsh)
        check(await snapshot() == committed, "DSH restart changed review state")
        old_core = current["core_pid"]
        os.kill(old_core, signal.SIGKILL)
        current = await ready(root, lambda row: row["core_pid"] != old_core)
        check(await snapshot() == committed, "Core restart changed review state")
        proc.kill()
        await proc.wait()
        await gone(current["core_pid"])
        await gone(current["dsh_pid"])

    async with host(root, endpoint, config):
        check(await snapshot() == committed, "Host restart changed review state")
        projection = {"conversation_id": scope["conversation_id"], "permission_version": 1,
                      "subject_actor_id": owner}
        active = await memory("project", **projection)
        check(active["items"][0]["content"] == "喜欢：茶", "approved projection missing")
        await send(root, scope, "before-forget", "recall:m11-before")
        await state(root, scope, "before-forget", "completed")
        archive = endpoint.archives["recall:m11-before"]
        check("我喜欢咖啡" in str(archive) and "喜欢：茶" not in str(archive) and memory_id not in str(archive),
              "production context unexpectedly injected approved memory")

        result = await review(memory_id, "forget-favorite", "forget", 2)
        check(result["status"] == "suppressed_local", "wrong forget receipt")
        check(not (await memory("project", **projection))["items"] and not (await memory("search"))["items"],
              "forgotten memory remains eligible")
        await expect_rejected(root, "evidence_unavailable", "memory_extract", **character, allow=True,
                              source_event_id=coffee_source)
        await send(root, scope, "after-forget", "recall:m11-after")
        await state(root, scope, "after-forget", "completed")
        archive = endpoint.archives["recall:m11-after"]
        check("我喜欢咖啡" not in str(archive) and coffee_source not in str(archive), "forgotten source leaked into new DSH")
        check("我喜欢咖啡" in str(await history(root, scope)), "logical forget removed conversation")
        check((await memory("audit"))["items"][-1]["action"] == "forget", "missing forget audit")
    return {"real_scoped_source": True, "legacy_extraction_blocked": True,
            "source_selection_required": True, "review_states_retained": ["pending", "rejected", "accepted"],
            "kill_recovery": ["dsh", "core", "host"], "corrected_memory_version": 2,
            "idempotent_extraction_and_review": True, "history_retained": True,
            "default_memory_injection": False, "forgotten_source_in_new_context": False}


async def run(config):
    with tempfile.TemporaryDirectory(prefix="aeth-m11-", dir="/tmp") as folder:
        root = Path(folder)
        path = root / "core.sqlite"
        card, scope, source_id = seed_v3(path)
        inode = path.stat().st_ino
        with provider() as endpoint:
            result = await exercise(root, endpoint, config, card, scope, source_id)
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            check(path.stat().st_ino == inode and not db.execute("PRAGMA foreign_key_check").fetchone(),
                  "migration replaced DB or changed reference integrity")
            check(db.execute("SELECT count(*) FROM memory_invalidations WHERE reason='forgotten'").fetchone()[0] == 2,
                  "invalidation log missing")
            check(db.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0] == 1, "missing tombstone")
        result["migration"] = {"from": 3, "to": VERSION, "same_database_file": True, "source_id_preserved": True}
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
