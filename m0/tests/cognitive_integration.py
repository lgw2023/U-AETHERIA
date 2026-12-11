"""macOS real DSH validation of the opt-in composition and cold revocation."""
import argparse
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
from types import SimpleNamespace
from uuid import uuid4

from aetheria_m0.__main__ import request
from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.history import encode
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.wire import ProtocolError
from m0.tests.identity_integration import create, history, seeing_delta, send, state
from m0.tests.integration import check, eventually, gone, host, ready
from m0.tests.provider import provider
from m0.tests.social_integration import approved_memory, review_fault_environment
from m0.tests.test_social import JOINT, SHARING


async def conversation(root, card):
    character = {"character_id":card["character_id"]}
    return {**character, "conversation_id":(await request(root, "conversation_create", **character))["conversation_id"]}


async def preview(root, endpoint, scope, op, question="咖啡"):
    text = f"cognitive:{op} {question}"
    await send(root, scope, op, text)
    result = await state(root, scope, op, "completed")
    archive = endpoint.archives[text]
    check(len(encode(archive)) + 512 <= 8192, "preview exceeds byte budget")
    check(endpoint.requested[text]==1 and text in endpoint.history[text], "current input was not an independent message")
    return archive, result


async def discarded(root, scope, operation, reason):
    result = await state(root, scope, operation, "failed")
    rows = [row for row in await history(root, scope) if row["operation"]==operation]
    check(result["response"] is None and all(row["kind"]!="assistant" for row in rows), "stale reply was stored")
    check(not (await request(root, "events", operation=operation, after=0, **scope))["deltas"], "stale delta visible")
    prefix = await request(root, "stream_prefix", operation=operation, turn_id=result["turn_id"], **scope)
    check(prefix["prefix"] is None and prefix["attempt"] is None, "revoked prefix visible")
    terminal = [row for row in rows if row["kind"]=="terminal"]
    check(reason in terminal[-1]["content"], "wrong authority for failure")
    return [row["state"] for row in terminal]


async def read_text_terminal(root, turn):
    marker = root / "live-runtime" / turn["route"]["grant"] / "witness" / f'proof-{turn["session"]}.json'

    async def persisted():
        return json.loads(marker.read_bytes())["outcome"] if marker.is_file() else {}

    return await eventually(persisted, lambda row: row.get("state") == "known",
                            "Worker did not persist the live terminal")


async def cold_forget(root, endpoint, config, scope, forget, *, expected_reply="preview 喜欢：红茶",
                      invalidation="memory_forgotten"):
    operation, text = "cold-cognitive", "cognitive:cold-cognitive 红茶"
    hold = endpoint.hold(text)
    await send(root, scope, operation, text)
    await seeing_delta(root, scope, operation)
    old = await request(root, "get", operation=operation, **scope)
    pid = (await request(root, "status"))["core_pid"]
    review = asyncio.create_task(forget())
    killed = False
    try:
        async def stopped():
            return subprocess.check_output(["/bin/ps", "-o", "state=", "-p", str(pid)]).strip()

        await eventually(stopped, lambda row: row.startswith(b"T"), "Core did not stop after forgetting")
        hold.set()
        if (old.get("route") or {}).get("grant"):
            original = await read_text_terminal(root, old)
        else:
            runtime = SimpleNamespace(node=config.node.resolve(), dsh=config.dsh.resolve(), state=root,
                                      fixture_faults=False, provider_port=endpoint.server_port, live=getattr(config, "live", None))
            target = [{"messageId":old["message"], "turn":old["turn"], "terminal":True}]
            async with DSHAdapter.open(runtime, "m0-"+uuid4().hex) as witness:
                async def read_native():
                    rows = [row async for row in witness.reconcile_session(old["session"], target)]
                    return rows[0] if rows else {}
    
                original = await eventually(read_native, lambda row: row.get("state")=="known",
                                            "DSH never persisted the stale terminal")
        check(original["kind"]=="completed" and [m["text"] for m in original["messages"]]==[expected_reply],
              "native proof did not contain the dispatched reply")
        os.kill(pid, signal.SIGKILL)
        killed = True
        await ready(root, lambda row: row["core_pid"]!=pid)
        terminal = await discarded(root, scope, operation, invalidation)
        check(terminal==["unknown","failed"] and endpoint.requested[text]==1, "wrong cold outcome or automatic replay")
        return terminal
    finally:
        hold.set()
        if not killed:
            with suppress(ProcessLookupError):
                os.kill(pid, signal.SIGCONT)
        with suppress(EOFError, OSError, ProtocolError):
            await review


async def exercise(root, endpoint, config):
    env = review_fault_environment(root.parent/"fault", "memory_review", "cold-forget")
    async with host(root, endpoint, config, cognitive=True, emotion_windows=True, env=env) as (process, initial):
        _, primary = await create(root, "青色标记")
        _, peer = await create(root, "另一个同名角色")
        secondary = await conversation(root, primary)
        char = {"character_id":primary["character_id"]}
        owner = (await request(root, "owner"))["actor_id"]
        actor = (await request(root, "character_get", **char))["actor_id"]

        async def local(method, **args):
            return await request(root, method, **char, **args)

        async def relation(memory, dimension, version, *, subject=owner, scope_id=VISIBILITY):
            candidate = await local("relationship_evaluate", allow=True, subject_actor_id=subject, scope_id=scope_id,
                                    dimension=dimension, memory_id=memory, memory_version=1, permission_version=1,
                                    expected_version=version)
            await local("relationship_review", request_key="review-"+candidate["candidate_id"],
                        change={"action":"accept","candidate_id":candidate["candidate_id"],"expected_version":version})

        coffee = await approved_memory(root, primary, "coffee", "我喜欢咖啡")
        joint = await approved_memory(root, primary, "joint", JOINT, 2)
        share = await approved_memory(root, primary, "sharing", SHARING, 2)
        walking = await approved_memory(root, primary, "walking", "我们完成了散步")
        external = (await local("memory_external_create", label="同事"))["subject_actor_id"]
        external_memory = await approved_memory(root, primary, "external", f"我记录对象[{external}]和你一起核对了拼图步骤", 2)
        await relation(joint, "trust", 0)
        await relation(share, "intimacy", 1)
        await relation(joint, "familiarity", 0, scope_id=primary["conversation_id"])
        await relation(external_memory, "familiarity", 0, subject=external)
        await local("persona_control", request_key="teach-style", change={"action":"edit","expected_persona_version":1,
                    "field_id":"interest","value":{"value":"园艺","scene":"户外"}})
        proposal = await local("emotion_evaluate", allow=True, subject_actor_id=actor, memory_id=walking,
                               memory_version=1, permission_version=1, expected_version=0,
                               policy="window_hold", ttl_ms=600_000)
        await local("emotion_review", request_key="approve-window", change={
            "action":"accept","expected_version":0,"candidate_id":proposal["candidate_id"],
        })
        for scope, marker in ((primary, "only-primary"), (secondary, "only-secondary"), (peer, "only-peer")):
            await send(root, scope, marker, "remember:"+marker)
            await state(root, scope, marker, "completed")

        async def verify(scope, name, marker):
            archive, result = await preview(root, endpoint, scope, name)
            check(result["response"]=="preview 喜欢：咖啡", "Provider did not use approved Memory")
            check(set(archive["social"]["relationship"]["state"])=={"trust","intimacy"}, "relationship scope leaked")
            check(archive["social"]["emotion"]["subject_actor_id"]==actor, "wrong emotion actor")
            check(archive["persona"]["fields"]["interest"]["value"]=="园艺", "role Persona missing")
            check(archive["identity"]["character_id"]==primary["character_id"], "identity switched")
            check([m["type"] for m in archive["memory"]]==["fact"], "non-Fact matched")
            check(external not in str(archive["social"]), "external actor relationship leaked")
            for other in ("only-primary","only-secondary","only-peer"):
                check((other in str(archive["turns"]))==(other==marker), "conversation history leaked")
            manifest = (await request(root, "status"))["context"]["cognitive_manifest"]
            check({"identity","policy","conversation","memory","persona","relationship","emotion"} <= set(
                manifest["included_blocks"]), "incomplete manifest")
            check("喜欢：咖啡" not in str(manifest) and "only-primary" not in str(manifest), "manifest leaked content")
            return manifest

        first = await verify(primary, "read-primary", "only-primary")
        await verify(secondary, "read-secondary", "only-secondary")
        archive, result = await preview(root, endpoint, peer, "read-peer")
        check(result["response"]=="preview none" and "persona" not in archive and "social" not in archive,
              "same-name peer received foreign cognition")
        current = await request(root, "status")
        for field in ("dsh_pid","core_pid"):
            pid = current[field]
            os.kill(pid, signal.SIGKILL)
            await ready(root, lambda row: row[field]!=pid)
            await verify(secondary, "restart-"+field, "only-secondary")
            current = await request(root, "status")
        process.kill()
        await process.wait()
        await gone(current["core_pid"])
        await gone(current["dsh_pid"])

    async with host(root, endpoint, config, cognitive=True, emotion_windows=True, env=env):
        await verify(primary, "restart-host", "only-primary")
        await local("memory_review", target_id=coffee, request_key="correct-coffee", change={
            "action":"correct","expected_version":1,"content":"喜欢：红茶",
        })
        corrected, result = await preview(root, endpoint, primary, "corrected-memory", "咖啡或红茶")
        check(result["response"]=="preview 喜欢：红茶" and "我喜欢咖啡" not in str(corrected["turns"]),
              "corrected source fact reappeared")

        held = endpoint.hold("cognitive:correct-trust 红茶")
        try:
            await send(root, primary, "correct-trust", "cognitive:correct-trust 红茶")
            await seeing_delta(root, primary, "correct-trust")
            check("trust" in endpoint.archives["cognitive:correct-trust 红茶"]["social"]["relationship"]["state"],
                  "held Context did not contain trust")
            await local("relationship_review", request_key="correct-trust", change={
                "action":"correct","expected_version":2,"scope_id":VISIBILITY,"subject_actor_id":owner,"dimension":"trust",
            })
        finally:
            held.set()
        await discarded(root, primary, "correct-trust", "relationship_corrected")
        rebuilt, _ = await preview(root, endpoint, secondary, "corrected-relation", "红茶")
        check(set(rebuilt["social"]["relationship"]["state"])=={"intimacy"}, "unrelated dimension was changed")
        scoped = await local("relationship_get", subject_actor_id=owner, scope_id=primary["conversation_id"])
        check(set(scoped["state"])=={"familiarity"}, "conversation-level assessment was changed")

        workday = await approved_memory(root, primary, "workday", "我的工作日是周日")
        held = endpoint.hold("cognitive:forget-live 周日")
        try:
            await send(root, primary, "forget-live", "cognitive:forget-live 周日")
            await seeing_delta(root, primary, "forget-live")
            check(endpoint.archives["cognitive:forget-live 周日"]["memory"][0]["memory_id"]==workday,
                  "held Context did not contain the workday fact")
            await local("memory_review", target_id=workday, request_key="forget-workday", change={
                "action":"forget","expected_version":1,
            })
        finally:
            held.set()
        await discarded(root, primary, "forget-live", "memory_forgotten")

        async def forget():
            return await local("memory_review", target_id=coffee, request_key="cold-forget", change={
                "action":"forget","expected_version":2,
            })

        cold = await cold_forget(root, endpoint, config, primary, forget)
        retired, after = await preview(root, endpoint, secondary, "after-forget", "红茶")
        check(after["response"]=="preview none" and "memory" not in retired, "forgotten memory was disclosed")
        check(any(row["content"]=="我喜欢咖啡" for row in await history(root, primary)), "authority history was removed")

    async with host(root, endpoint, config, cognitive=True):
        off, _ = await preview(root, endpoint, primary, "no-emotion-policy")
        check("emotion" not in off.get("social", {}), "emotion used an unconfigured policy")
    async with host(root, endpoint, config):
        default, _ = await preview(root, endpoint, primary, "normal-mode")
        check(not {"persona","social","memory","policy"} & default.keys(), "normal Host disclosed extra cognition")
    return {"schema":initial["schema"], "restarts":["dsh","core","host"],
            "manifest_blocks":sorted(first["included_blocks"]), "same_name_and_conversation_isolation":True,
            "current_user_input_independent":True, "relationship_correction_live":"failed",
            "memory_correction_rebuilt":True, "memory_forget_live":"failed", "forget_cold_core":cold,
            "native_cold_witness":"completed",
            "history_retained":True,"default_mode_extra_blocks":False,"unconfigured_emotion_included":False}


async def main(config):
    check(os.uname().sysname=="Darwin", "This evidence command targets macOS")
    with tempfile.TemporaryDirectory(prefix="am14-", dir="/tmp") as scratch, provider() as endpoint:
        report = await exercise(Path(scratch)/"state", endpoint, config)
        print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    asyncio.run(main(parser.parse_args()))
