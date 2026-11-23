"""Real DSH context rebuild against a local synthetic Provider."""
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
from m0.tests.integration import check, eventually, first_delta, gone, host, ready, state, submit
from m0.tests.provider import provider
from m0.tests.test_history import create_v1

MARKERS = ("cedar-{{m01}}", "river-<&>-m01")


async def remember(root, markers):
    for index, marker in enumerate(markers):
        op = f"remember-{index + 1}"
        await submit(root, op, "remember:" + marker)
        row = await state(root, op, "completed")
        check(row["response"] == "confirmed:" + marker, "seed message was not committed")


async def recall(root, endpoint, label, markers):
    op, prompt = "recall-" + label, "recall:" + label
    await submit(root, op, prompt)
    row = await state(root, op, "completed")
    check(row["response"] == "recall: " + ",".join(markers), "new DSH did not reference prior answers")
    archive = endpoint.archives[prompt]
    check(archive is not None, "Provider missed the role-labelled archive")
    orders = [turn["seq"] for turn in archive["turns"]]
    check(orders == sorted(set(orders)), "archive order or duplicate")
    for marker in markers:
        matches = [entry for turn in archive["turns"] for entry in turn["entries"]
                   if entry.get("text") in {"remember:" + marker, "confirmed:" + marker}]
        check([entry["role"] for entry in matches] == ["user", "assistant"], "lost or duplicated dialogue")
    return archive


def count_effects(root):
    path = root / "runtime" / "effects.txt"
    return sorted(path.read_text().splitlines()) if path.exists() else []


async def restart_dialogue(root, config):
    with provider() as endpoint:
        cancel_gate = endpoint.hold("hold-cancel")
        core_gate = endpoint.hold("hold-core")
        async with host(root, endpoint, config) as (proc, first):
            await remember(root, MARKERS)
            await submit(root, "cancelled", "hold-cancel")
            await first_delta(root, "cancelled")
            check((await request(root, "cancel", operation="cancelled"))["accepted"], "cancel failed")
            cancelled = await state(root, "cancelled", "cancelled")
            check(cancelled["response"] is None, "interrupted text committed")
            cancel_gate.set()

            await submit(root, "failed", "fail-request")
            check((await state(root, "failed", "failed"))["response"] is None, "failure invented a reply")
            await submit(root, "batch", "tool-batch:batch-a,batch-b")

            async def batch_status():
                return await request(root, "get", operation="batch")

            batch = await eventually(batch_status, lambda row: row["turn_state"] == "completed"
                                     and row["effect_state"] == "succeeded", "batch tool receipts missing")
            check([call["call_id"] for call in batch["tools"]] == ["batch-a", "batch-b"], "batch identities")
            check(count_effects(root) == ["batch-a", "batch-b"], "batch side effect count")

            current = first
            hashes = []
            for _ in range(3):
                os.kill(current["dsh_pid"], signal.SIGKILL)
                current = await ready(root, lambda row: row["dsh_pid"] != current["dsh_pid"])
                hashes.append(current["context"]["hash"])
            check(len(set(hashes)) == 1, "same history rebuilt to different hashes")
            archive = await recall(root, endpoint, "dsh", MARKERS)
            check(archive["as_of_seq"] == current["context"]["as_of_seq"], "incorrect rebuild cutoff")
            check(sha256(encode(archive)).hexdigest() == hashes[0], "Provider archive differs from Core hash")
            cancelled_history = next(turn for turn in archive["turns"] if turn["state"] == "cancelled")
            check(cancelled_history["entries"] == [{"role": "user", "text": "hold-cancel"}], "cancelled history")
            failed_history = next(turn for turn in archive["turns"] if turn["state"] == "failed")
            check(failed_history["entries"] == [{"role": "user", "text": "fail-request"}], "failed history")

            # A synthetic provider asks for an old call during an unrelated turn.
            await submit(root, "replay-review", "replay-review")
            replay = await eventually(lambda: request(root, "get", operation="replay-review"),
                                      lambda row: row["turn_state"] == "completed" and row["tools"]
                                      and row["tools"][0]["result_state"] == "failed", "old call not rejected")
            check(replay["effect_state"] == "unknown" and count_effects(root) == ["batch-a", "batch-b"],
                  "old tool received permission in a different turn")

            await submit(root, "cut-core", "hold-core")
            await first_delta(root, "cut-core")
            os.kill(current["core_pid"], signal.SIGKILL)
            current = await ready(root, lambda row: row["core_pid"] != current["core_pid"])
            core_gate.set()
            old = await state(root, "cut-core", "unknown")
            check((await submit(root, "cut-core", "hold-core")) == old, "duplicate operation changed")
            archive = await recall(root, endpoint, "core", MARKERS)
            check(any(turn["state"] == "unknown" and not turn["entries"] for turn in archive["turns"]),
                  "Unknown missing or non-evidence text injected")
            check(endpoint.requested["hold-core"] == 1, "old Core turn replayed")
            proc.kill()
            await proc.wait()
            await gone(current["core_pid"])
            await gone(current["dsh_pid"])

        async with host(root, endpoint, config):
            await recall(root, endpoint, "host", MARKERS)
            check((await submit(root, "batch", "tool-batch:batch-a,batch-b")) == batch,
                  "duplicate batch changed its durable state")
            check(endpoint.requested["tool-batch:batch-a,batch-b"] == 1, "duplicate batch replayed")
        check(count_effects(root) == ["batch-a", "batch-b"], "historical calls replayed after Host restart")

    with sqlite3.connect(f"file:{root / 'core.sqlite'}?mode=ro", uri=True) as db:
        user_order = [row[0] for row in db.execute(
            "SELECT operation FROM conversation_history WHERE kind='user' ORDER BY seq"
        )]
        check(user_order == ["remember-1", "remember-2", "cancelled", "failed", "batch", "recall-dsh",
                             "replay-review", "cut-core", "recall-core", "recall-host"], "Core user ledger order")
        check(db.execute("SELECT count(*) FROM context_builds WHERE json_extract(metadata,'$.hash')=?",
                         (hashes[0],)).fetchone()[0] == 3, "context metadata persistence")
    return {"dsh": True, "core": True, "host": True, "cancelled": True, "failed": True, "unknown": True,
            "markers": len(MARKERS), "matching_context_hashes": hashes, "multi_call_effect_count": 2,
            "historical_tool_replayed": False, "stable_user_entries": len(user_order)}


async def rebuild_after_tool_fault(root, config, point, expected):
    fault = {"point": point, "callId": "fixed-call"}
    with provider() as endpoint:
        gate = endpoint.hold("tool:fixed-call")
        async with host(root, endpoint, config, faults=True) as (_, initial):
            await remember(root, MARKERS[:1])
            await submit(root, "interrupted-tool", "tool:fixed-call", fault=fault)
            await eventually(lambda: request(root, "status"),
                             lambda row: row["checkpoint"] == {"id": "interrupted-tool", "point": point},
                             "tool crash checkpoint missing")
            os.kill(initial["dsh_pid"], signal.SIGKILL)
            await ready(root, lambda row: row["dsh_pid"] != initial["dsh_pid"])
            gate.set()
            row = await state(root, "interrupted-tool", "unknown")
            check(row["effect_state"] == expected, "wrong effect after crash")
            before = count_effects(root)
            check(before == ["fixed-call"], "unexpected side effect count")
            check((await submit(root, "interrupted-tool", "tool:fixed-call", fault=fault)) == row, "operation changed")
            archive = await recall(root, endpoint, "proof", MARKERS[:1])
            turn = next(turn for turn in archive["turns"] if turn["state"] == "unknown")
            check(turn["entries"] == [{"role": "tool", "name": "spike_effect", "status": expected}],
                  "tool fact projected as executable text or completed reply")
            check(count_effects(root) == before and endpoint.requested["tool:fixed-call"] == 1, "tool replayed")
            return {"effect_state": expected, "turn_state": row["turn_state"],
                    "effect_count": len(before), "replayed": False}


async def rebuild_migrated_v1(root, config):
    root.mkdir(mode=0o700)
    path = root / "core.sqlite"
    create_v1(path)
    marker = "legacy-m01-marker"
    with sqlite3.connect(path) as db:
        db.execute("UPDATE operations SET input=? WHERE id='previous'", ("remember:" + marker,))
        db.execute("UPDATE messages SET text=? WHERE operation='previous'", ("confirmed:" + marker,))
    inode = path.stat().st_ino
    with provider() as endpoint:
        async with host(root, endpoint, config) as (_, initial):
            check(initial["schema"] == VERSION and path.stat().st_ino == inode, "real startup changed DB identity")
            await state(root, "later", "completed")
            await recall(root, endpoint, "v1", (marker,))
            prior = await request(root, "get", operation="previous")
            check((prior["session"], prior["message"], prior["turn"], prior["attempt"],
                   prior["call_id"], prior["evidence_seq"]) ==
                  ("m0-11111111111111111111111111111111", "user-1", 1, "attempt-1", "call-old", 29), "old native identities changed")
            await state(root, "uncertain", "unknown")
        check(count_effects(root) == [], "migration replayed a tool")
    return {"schema": initial["schema"], "same_database_file": True, "legacy_context_received": True,
            "legacy_queue_resumed": True, "legacy_call_evidence_retained": True}


async def context_report(root, config):
    report = {"dialogue": await restart_dialogue(root / "dialogue", config),
              "migration": await rebuild_migrated_v1(root / "migration", config), "tool_faults": {}}
    for point, expected in (("after_effect", "unknown"), ("after_receipt", "succeeded")):
        report["tool_faults"][point] = await rebuild_after_tool_fault(root / point, config, point, expected)
    return report


async def run(config):
    with tempfile.TemporaryDirectory(prefix="aeth-m01-", dir="/tmp") as folder:
        print(json.dumps(await context_report(Path(folder), config), indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", type=Path, required=True)
    parser.add_argument("--dsh", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
