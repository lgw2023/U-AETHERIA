"""Freeze synthetic A28 Store checkpoints through Core's review and purpose controls."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import new_id, now_ms
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source

FACTS = (
    ("tea", "preference.drink", "我喜欢喝红茶。"),
    ("pasta", "preference.food", "我喜欢吃意面。"),
    ("novel", "interest.reading", "我喜欢读推理小说。"),
    ("short", "preference.communication", "我喜欢简短的回答。"),
    ("shift", "schedule.workday", "我的工作日是周一到周四。"),
    ("walk", "schedule.routine", "我每晚散步。"),
)
FIXTURE_KEY = "synthetic-m0"


def config(root, dsh=None):
    return SimpleNamespace(adapter="live", state=root, node=shutil.which("node"), dsh=dsh,
                           fixture_faults=False, provider_port=None)


async def seed(root, dsh, endpoint, *, facts_only=False):
    root.mkdir(mode=0o700)
    route = configure(root, endpoint, categories=MEMORY_CATEGORIES)
    index = {"items": {}, "checkpoints": {}}
    with patch.dict(os.environ, {route["credential_ref"]: FIXTURE_KEY}), closing(Store(root/"core.sqlite")) as store:
        _, role = new_conversation(store)
        _, peer = new_conversation(store)
        chat = scopes_card(store, role.character_id)
        core = Core(config(root, dsh), store)
        core.runtime_state = "ready"
        index["scopes"] = {"owner": chat._asdict(), "peer": peer._asdict()}
        def command(driver, method, **fields):
            return driver.command(role, method, {**role._asdict(), **fields}, valid_id)

        def review(scope, target, action, version=1, **fields):
            return store.memory.review(scope.character_id, target, new_id(),
                                       dict(action=action, expected_version=version, **fields))

        def checkpoint(name):
            with closing(sqlite3.connect(root/(name+".sqlite"))) as frozen:
                store.db.backup(frozen)
            index["checkpoints"][name] = now_ms()

        def allow(name, version=1, enable=True):
            fields = dict(memory_id=index["items"][name], memory_version=version)
            receipt = command(core.assisted, "assisted_recall_review", **fields)
            command(core.assisted, "assisted_recall_set", **fields, review=receipt["review"], allow=enable)

        def local(scope, text):
            sid = source(store, scope, new_id(), text)
            return store.memory.extract(scope.character_id, sid)["candidate_id"]

        cid = local(peer, "我喜欢牛奶")
        index["items"]["milk"] = review(peer, cid, "accept")["memory_id"]
        cid = local(role, "我同事喜欢咖啡")
        subject = store.identity.confirm_external(role.character_id, "同名")["subject_actor_id"]
        review(role, cid, "edit", subject_actor_id=subject)
        index["items"]["colleague"] = review(role, cid, "accept", 2)["memory_id"]
        bg = core.continuous
        command(bg, "cognition_mode", mode="local", revision=command(bg, "cognition_status")["revision"])
        grant = command(bg, "cognition_review", days=1, maximum=1)
        command(bg, "cognition_authorize", days=1, maximum=1, review=grant["review"])
        for name, topic, text in FACTS:
            endpoint.responder = lambda *_: json.dumps(dict(kind="fact", quote=text, value=text[:-1],
                                                            topic=topic, qualifiers=[]), ensure_ascii=False)
            sid = source(store, role, new_id(), text)
            if name == "tea":
                core.proactive.delivery("proactive_presence", role, dict(surface_id="a28", available=True))
                bg.tick()
                assert bg.task, command(bg, "cognition_status")
                await bg.task
                row, = command(bg, "cognition_status")["items"]
                assert row["status"] == "candidate", row
                cid = row["candidate_id"]
                command(bg, "cognition_mode", mode="paused", revision=command(bg, "cognition_status")["revision"])
            else:
                sel = dict(source_event_id=sid, start=0, end=len(text), request_key=new_id(), renderer_pid=os.getpid())
                driver = core.assisted
                plan = command(driver, "assisted_preview", **sel)
                if not plan["authorized"]:
                    command(driver, "assisted_authorize", review=plan["review"], max_calls=8)
                    plan = command(driver, "assisted_preview", **sel)
                command(driver, "assisted_confirm", **sel, preview=plan["preview"])
                await driver.task
                receipt = command(driver, "assisted_receipt", request_key=sel["request_key"])
                assert receipt["status"] == "candidate", receipt
                cid = receipt["candidate_id"]
            if name == "tea":
                checkpoint("pending")
            index["items"][name] = review(role, cid, "accept")["memory_id"]
            if name == "tea":
                checkpoint("unapproved")
            allow(name)
            if name == "short":
                checkpoint("four")
        checkpoint("six")
        if facts_only:
            assert len(endpoint.requests) == len(FACTS) and not endpoint.discovery_requests
            return index
        preview = store.conversations.reset_preview(chat)
        store.conversations.write(RESET, dict(chat._asdict(), request_key=new_id(),
                                  **{k:v for k,v in preview.items() if k.startswith("expected_")}), store.withdraw_queued)
        checkpoint("reset")
        mid = index["items"]["tea"]
        review(role, mid, "correct", content="我现在喜欢喝绿茶")
        checkpoint("corrected_local")
        allow("tea", 2)
        checkpoint("corrected")
        allow("tea", 2, False)
        checkpoint("revoked")
        allow("tea", 2)
        review(role, mid, "forget", 2)
        checkpoint("forgotten")
        cid = local(peer, "我的工作日是周三")
        review(peer, cid, "reject")
        # Deliberately expired approved value, with a real Owner review.
        cid = local(peer, "我喜欢红茶")
        existing = store.memory.current_item(peer[:2], index["items"]["milk"])
        start = existing["valid_from"] + 1
        review(peer, cid, "update", valid_from=start, valid_until=start+1)
        checkpoint("expired")
        store.conversations.set_state(chat, "archived", store.withdraw_queued)
        checkpoint("archived")
        index["loopback_extractions"] = len(endpoint.requests)
        assert len(endpoint.requests) == len(FACTS) and not endpoint.discovery_requests
    (root/"index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dsh", required=True, type=Path)
    args = parser.parse_args()
    with provider() as endpoint:
        asyncio.run(seed(args.output, args.dsh.resolve(), endpoint))
