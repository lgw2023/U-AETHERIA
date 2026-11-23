"""Real macOS DSH, private IPC and restart validation with synthetic evidence."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
from unittest.mock import patch

from aetheria_m0.__main__ import request
from aetheria_m0.history import TOKEN_BUDGET, encode
from aetheria_m0.identity import now_ms
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.store import Store, VERSION
from m0.tests.context_integration import count_effects
from m0.tests.identity_integration import expect_rejected, history, send, state
from m0.tests.integration import check, gone, host, ready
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
        for i in range(n):
            op = f"{label}-{i}"
            await send(root, scope, op, text)
            await state(root, scope, op, "completed")
            event = next(row["source_event_id"] for row in await history(root, scope)
                         if row["operation"]==op and row["kind"]=="user")
            extracted = await local("memory_extract", source_event_id=event, allow=True)
        item = await local("memory_review", target_id=extracted["candidate_id"], request_key=f"memory-{label}",
                           change={"action":"accept","expected_version":1})
        return item["memory_id"]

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

    async with host(root, endpoint, config, social=True) as (proc, initial):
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

    async with host(root, endpoint, config, social=False):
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
    async with host(root, endpoint, config, social=True):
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
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    asyncio.run(main(parser.parse_args()))
