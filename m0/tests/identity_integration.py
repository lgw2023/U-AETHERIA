"""Real macOS Host/Core/DSH scope, migration and durable provenance acceptance."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile

from aetheria_m0.__main__ import request
from aetheria_m0.history import encode
from aetheria_m0.store import VERSION
from aetheria_m0.wire import ProtocolError
from m0.tests.context_integration import count_effects
from m0.tests.integration import check, eventually, gone, host, ready
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import LEGACY_MARKER, create_v2


async def expect_rejected(root, reason, method, **fields):
    try:
        await request(root, method, **fields)
    except ProtocolError as exc:
        check(str(exc) == reason, f"expected {reason}, received {exc}")
    else:
        raise AssertionError(f"{method} accepted a rejected request")


async def create(root, description):
    identity = await request(root, "character_create", profile={"display_name": "同名", "description": description})
    conversation = await request(root, "conversation_create", character_id=identity["character_id"])
    return identity, {"character_id": identity["character_id"], "conversation_id": conversation["conversation_id"]}


async def send(root, scope, op, text, **fields):
    return await request(root, "submit", operation=op, text=text, **scope, **fields)


async def state(root, scope, op, expected):
    return await eventually(lambda: request(root, "get", operation=op, **scope),
                            lambda row: row["turn_state"] == expected, f"{op} did not settle as {expected}")


async def seeing_delta(root, scope, op):
    await eventually(lambda: request(root, "events", operation=op, after=0, **scope),
                     lambda row: bool(row["deltas"]), "live text delta missing")
    check((await request(root, "get", operation=op, **scope))["response"] is None,
          "transient text was committed early")


async def recall(root, endpoint, scope, label, markers, description):
    op = "recall-" + label
    prompt = "recall:" + label
    await send(root, scope, op, prompt)
    done = await state(root, scope, op, "completed")
    check(done["response"] == ("recall: " + ",".join(markers)).rstrip(), f"unexpected history in {label}")
    archive = endpoint.archives[prompt]
    identity = archive["identity"]
    check(identity["description"] == description and all(identity[key] == value for key, value in scope.items()),
          "identity projection out of scope")
    check(all(identity[key] > 0 for key in ("profile_version", "conversation_version",
                                            "permission_version", "projection_version")),
          "missing context revision")
    check(LEGACY_MARKER not in str(archive), "legacy history leaked into role prompt")
    status = await request(root, "status")
    check(status["context"]["hash"] == sha256(encode(archive)).hexdigest(), "projected payload hash mismatch")
    return archive


async def history(root, scope):
    cursor = None
    records = []
    while True:
        page = await request(root, "conversation_history", cursor=cursor, limit=3, **scope)
        check(all(page[key] == value for key, value in scope.items()), "history page changed scope")
        records.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            break
    seq = [entry["seq"] for entry in records]
    check(seq == sorted(set(seq)), "history was duplicated or reordered")
    return records


async def exercised(root, endpoint, config):
    cancel_gate = endpoint.hold("hold-m1-cancel")
    interrupt_gate = endpoint.hold("hold-m1-interrupt")
    async with host(root, endpoint, config) as (proc, initial):
        check(initial["schema"] == VERSION, "v2 was not upgraded on launch")
        owner = await request(root, "owner")
        a, first = await create(root, "alpha-card")
        b, second = await create(root, "beta-card")
        check(a["display_name"] == b["display_name"] and a["actor_id"] != b["actor_id"]
              and a["character_id"] != b["character_id"], "same names merged identities")
        for scope, marker in ((first, "alpha-one"), (second, "beta-one"),
                              (first, "alpha-two"), (second, "beta-two")):
            await send(root, scope, marker, "remember:" + marker)
            await state(root, scope, marker, "completed")
        await expect_rejected(root, "not_found", "get", operation="alpha-one", **second)
        await expect_rejected(root, "not_found", "get", operation="alpha-one")
        await expect_rejected(root, "not_found", "conversation_history",
                              character_id=b["character_id"], conversation_id=first["conversation_id"])
        await recall(root, endpoint, first, "alpha-first", ("alpha-one", "alpha-two"), "alpha-card")
        await recall(root, endpoint, second, "beta-first", ("beta-one", "beta-two"), "beta-card")

        # A second conversation for the same role has an empty history.
        extra = await request(root, "conversation_create", character_id=a["character_id"])
        isolated = {"character_id": a["character_id"], "conversation_id": extra["conversation_id"]}
        await recall(root, endpoint, isolated, "alpha-empty", (), "alpha-card")

        await send(root, first, "cancel", "hold-m1-cancel")
        await seeing_delta(root, first, "cancel")
        await expect_rejected(root, "not_found", "cancel", operation="cancel", **second)
        check((await request(root, "cancel", operation="cancel", **first))["accepted"], "target cancel rejected")
        await state(root, first, "cancel", "cancelled")
        cancel_gate.set()
        await send(root, first, "prior", "hold-m1-interrupt")
        await seeing_delta(root, first, "prior")
        await send(root, first, "interrupt", "remember:alpha-three", interrupt=True)
        await state(root, first, "prior", "cancelled")
        prior_new = await state(root, first, "interrupt", "completed")
        interrupt_gate.set()
        check(await send(root, first, "interrupt", "remember:alpha-three", interrupt=True) == prior_new,
              "duplicate interrupt changed operation")

        await send(root, first, "tool", "tool:m1-receipt")
        tool = await eventually(lambda: request(root, "get", operation="tool", **first),
                                lambda row: row["turn_state"] == "completed" and row["effect_state"] == "succeeded",
                                "verified interaction is missing")
        check(tool["call_id"] == "m1-receipt", "wrong tool correlation")

        latest = await request(root, "status")
        hashes = []
        for _ in range(2):
            previous = latest["dsh_pid"]
            check(previous is not None, "DSH missing before SIGKILL")
            os.kill(previous, signal.SIGKILL)
            latest = await ready(root, lambda row: row["dsh_pid"] != previous)
            hashes.append(latest["context"]["hash"])
        check(hashes[0] == hashes[1] and latest["context"]["scope"]["character_id"] == a["character_id"],
              "rebuilding same durable history changed scope or hash")
        archive = await recall(root, endpoint, first, "after-dsh", ("alpha-one", "alpha-two", "alpha-three"), "alpha-card")
        cancelled = [turn for turn in archive["turns"] if turn["state"] == "cancelled"]
        check([turn["entries"] for turn in cancelled] == [
            [{"role": "user", "text": "hold-m1-cancel"}], [{"role": "user", "text": "hold-m1-interrupt"}],
        ], "interrupted assistant fragments entered history")

        latest = await request(root, "status")
        previous = latest["core_pid"]
        os.kill(previous, signal.SIGKILL)
        latest = await ready(root, lambda row: row["core_pid"] != previous)
        await recall(root, endpoint, second, "after-core", ("beta-one", "beta-two"), "beta-card")
        check(await request(root, "character_get", character_id=a["character_id"]) == a, "identity changed after Core restart")
        before_host = await history(root, first)
        latest = await request(root, "status")
        proc.kill()
        await proc.wait()
        await gone(latest["core_pid"])
        await gone(latest["dsh_pid"])

    async with host(root, endpoint, config):
        restored = await request(root, "conversation_resume", **first)
        check(restored["conversation_id"] == first["conversation_id"], "resume allocated a conversation")
        check(await request(root, "owner") == owner and await history(root, first) == before_host,
              "history or source identity changed after Host restart")
        await recall(root, endpoint, first, "after-host", ("alpha-one", "alpha-two", "alpha-three"), "alpha-card")
        edited = await request(root, "character_edit", character_id=a["character_id"], expected_version=1,
                               profile={"description": "updated-alpha", "model_ref": "new-model", "outfit_ref": "new-outfit"})
        check((edited["character_id"], edited["actor_id"]) == (a["character_id"], a["actor_id"]),
              "profile edit changed stable identity")
        archive = await recall(root, endpoint, first, "after-edit", ("alpha-one", "alpha-two", "alpha-three"), "updated-alpha")
        check(archive["identity"]["profile_version"] == edited["version"], "stale identity profile in context")
        copied = await request(root, "character_copy", character_id=a["character_id"])
        check(copied["character_id"] != a["character_id"] and copied["model_ref"] is None
              and copied["outfit_ref"] is None, "copy retained identity or resource bindings")
        copied_conv = await request(root, "conversation_create", character_id=copied["character_id"])
        copy_scope = {"character_id": copied["character_id"], "conversation_id": copied_conv["conversation_id"]}
        await recall(root, endpoint, copy_scope, "copy-empty", (), "updated-alpha")

        archived = await request(root, "character_archive", character_id=a["character_id"],
                                 expected_version=edited["version"])
        await expect_rejected(root, "archived", "conversation_resume", **first)
        await expect_rejected(root, "archived", "submit", operation="archived-input", text="no dispatch", **first)
        restored = await request(root, "character_restore", character_id=a["character_id"],
                                 expected_version=archived["version"])
        check(restored["character_id"] == a["character_id"] and restored["permission_version"] > edited["permission_version"],
              "archival lost identity or permission revision")
        await recall(root, endpoint, first, "after-restore", ("alpha-one", "alpha-two", "alpha-three"), "updated-alpha")
        check(await send(root, first, "alpha-one", "remember:alpha-one") == await state(root, first, "alpha-one", "completed"),
              "operation replay created a new turn")
        check(endpoint.requested["remember:alpha-one"] == 1 and endpoint.requested["remember:alpha-three"] == 1,
              "operation replay invoked provider")
        check(count_effects(root) == ["m1-receipt"], "historical tool was replayed")
        original = await request(root, "get", operation="legacy-op")
        check(original["call_id"] == "legacy-call" and original["response"] == "confirmed:" + LEGACY_MARKER
              and "character_id" not in original, "legacy operation was lost or assigned")

    source_entries = [row for row in before_host if row["source_event_id"]]
    check(len({row["source_event_id"] for row in source_entries}) == len(source_entries), "source ID was reused")
    check(all(row["occurred_at"] <= row["received_at"] for row in source_entries), "source time ordering")
    users = [row for row in source_entries if row["kind"] == "user"]
    assistants = [row for row in source_entries if row["kind"] == "assistant"]
    check(all(row["actor_id"] == owner["actor_id"] and row["subject_actor_id"] is None for row in users)
          and all(row["actor_id"] == a["actor_id"] and row["subject_actor_id"] is None for row in assistants),
          "speech attributed a user fact or incorrect actor")
    receipt = next(row for row in source_entries if row["kind"] == "tool_result")
    check(receipt["actor_id"] not in {owner["actor_id"], a["actor_id"]} and receipt["subject_actor_id"] == a["actor_id"]
          and receipt["timestamp_source"] == "dsh_event", "tool provenance lacks execution actor or source time")
    return {"distinct_same_name_identities": True, "isolated_conversations": 3, "no_legacy_prompt": True,
            "restarts": ["dsh", "core", "host"], "matching_context_hashes": hashes, "stable_actor_and_history": True,
            "profile_version_and_permission_scope": True, "identity_copy_scope_is_empty": True,
            "archive_and_restore": True, "cancelled_turns": len(cancelled), "operation_idempotent": True,
            "source_entries_restored": len(source_entries), "verified_tool_receipts": 1, "historical_tool_replayed": False}


async def run(config):
    with tempfile.TemporaryDirectory(prefix="aeth-m10-", dir="/tmp") as folder:
        root = Path(folder)
        path = root / "core.sqlite"
        create_v2(path)
        inode = path.stat().st_ino
        with provider() as endpoint:
            result = await exercised(root, endpoint, config)
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            check(path.stat().st_ino == inode and not db.execute("PRAGMA foreign_key_check").fetchall(),
                  "database file or reference integrity changed")
            count = db.execute("SELECT count(*) FROM conversation_history WHERE operation='legacy-op'").fetchone()[0]
            check(count == 5 and not db.execute("SELECT 1 FROM conversation_turns WHERE operation='legacy-op'").fetchone(),
                  "legacy rows not preserved exactly in isolation")
        result["migration"] = {"from": 2, "to": VERSION, "same_database_file": True, "unassigned_history_rows": count}
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
