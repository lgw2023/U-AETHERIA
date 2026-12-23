"""Host/DSH discovery through the native exact-version controls."""
import argparse
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from evidence import FULL_RESIDENCY_SECONDS
from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.identity import new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from context_preview_acceptance import ask
from continuous_acceptance import back, choose, manager
from history_window_acceptance import save
from live_persona_acceptance import native
from mac_guidance_acceptance import resident
from memory_acceptance import act, memory, settled
from quick_chat_acceptance import choose as create_chat, ipc
from local_app_acceptance import until
from m0.tests.identity_integration import state
from m0.tests.integration import gone
from m0.tests.provider import provider

CASES = (
    ("下雨天我才喝热豆浆。", "下雨的时候我才喝姜茶。", "preference.drink", "我喜欢喝什么？", ["下雨的时候", "才"]),
    ("我最近想读带插图的历史小说。", "我想读带地图的航海小说。", "interest.reading", "我想读什么小说？", ["想读", "带地图的"]),
    ("点粥时我爱加一把芝麻。", "点粥时我爱加一把花生碎。", "preference.food", "我爱吃什么？", ["点粥时", "一把"]),
    ("我睡觉前会去阳台给花浇水。", "我晚上会去阳台给花浇水。", "schedule.routine", "我晚上的作息是什么？", ["晚上", "去阳台"]),
)


def exercise(opts, index, local_text, text, topic, question, qualifiers):
    out = opts.output / topic
    out.mkdir()
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp, provider() as endpoint:
        core = Path(tmp)
        with closing(Store(core/"core.sqlite")) as store:
            store.identity.create({"display_name": "合成验收角色"})
        def reply(content, archive):
            if archive is not None:
                return "合成回复"
            assert content == text
            return json.dumps(dict(kind="fact", topic=topic, quote=text, value=text[:-1],
                                   qualifiers=qualifiers), ensure_ascii=False)
        endpoint.responder = reply
        with native(opts, core, out, endpoint=endpoint, categories=MEMORY_CATEGORIES) as pet, closing(
                sqlite3.connect(core/"core.sqlite")) as db:
            scope = create_chat(pet, "合成验收角色")["scope"]
            binding = {**scope, "owner_id": ipc(core, "owner")["owner_id"]}
            manager(pet)
            choose(pet, "local", "本机来源登记：已开启")
            back(pet)
            ask(pet, core, scope, local_text)
            local = ipc(core, "cognition_status", **binding)
            assert len(local["items"]) == len(endpoint.requests) == 1 and local["used"] == local["sent"] == 0
            manager(pet)
            choose(pet, "review", "授权后台提取待审记忆")
            memory(pet, "cognition_confirm")
            settled(pet, lambda r: "云端完整消息发现：仅有原后台提取授权" in r["cognition_state"])
            assert ipc(core, "cognition_status", **binding)["maximum"] == 3
            back(pet)
            ask(pet, core, scope, text)
            completed = until(lambda: ipc(core, "cognition_status", **binding), lambda r: r["pending"] == 1, 45)
            assert completed["used"] == completed["sent"] == 1
            post = endpoint.requests[-1]
            assert len(endpoint.requests) == 3 and post == dict(model="deepseek-flash", stream=True,
                system=INSTRUCTION, max_tokens=128, messages=[dict(role="user", content=[dict(type="text", text=text)])])
            candidate = completed["items"][0]["candidate_id"]
            other = {**scope, "conversation_id": ipc(core, "conversation_create", character_id=scope["character_id"])["conversation_id"]}

            def witness(operation, mid=None):
                archive = endpoint.archives[question]
                refs = json.loads(db.execute("""SELECT b.metadata FROM context_builds b JOIN conversation_turns t
                        ON t.context_session=b.session WHERE t.operation=?""", (operation,)).fetchone()[0]
                        )["cognitive_manifest"]["included_refs"].get("memory", [])
                expected = [dict(type="fact", content=text[:-1])] if mid else []
                assert archive.get("memory", []) == expected
                assert [(r["memory_id"],r["version"]) for r in refs] == ([(mid, 1)] if mid else [])
                if mid:
                    assert refs[0]["recall_receipt"]
                return dict(operation=operation, wire=endpoint.requests[-1], refs=refs)

            def unapproved():
                op = new_id()
                ipc(core, "submit", **other, operation=op, text=question)
                asyncio.run(state(core, other, op, "completed"))
                return witness(op)

            assert not db.execute("SELECT 1 FROM memory_versions WHERE status='active'").fetchone()
            before = unapproved()
            row = act(pet, "open")
            assert row["target"] == candidate and text in row["evidence"]
            accepted = act(pet, "accept")
            assert accepted["can_view"] and accepted["can_review"]
            mid, = db.execute("SELECT memory_id FROM memory_candidates WHERE id=?", (candidate,)).fetchone()
            viewed = act(pet, "view_accepted")
            assert (viewed["target"], viewed["version"]) == (mid, 1)
            saved = unapproved()
            assert act(pet, "review_accepted")["use_preview"]
            assert "已允许" in act(pet, "recall")["notice"]
            memory(pet, "close")
            fresh = create_chat(pet, "合成验收角色")["scope"]
            turn, _ = ask(pet, core, fresh, question)
            allowed = witness(turn["operation"], mid)
            assert len(endpoint.requests) == 6 and not endpoint.discovery_requests
            result = dict(source=text, candidate=candidate, memory_id=mid, extraction=post,
                          before=before, accepted=saved, allowed=allowed,
                          ordinary_http=5, extraction_http=1, real_provider_http=0)
            pids = set()
            if opts.seconds and index == len(CASES)-1:
                act(pet, "open")
                pids = resident(opts, pet, core, endpoint, result)
            save(out/"bodies.json", endpoint.requests)
        for pid in pids:
            asyncio.run(gone(pid))
        events = [json.loads(line) for line in (out/"native.jsonl").read_text().splitlines()]
        result["exit_timers"] = next(r["timer_count"] for r in reversed(events) if r["kind"] == "workshop_shutdown")
        assert result["exit_timers"] == 0 and not (core/"host.sock").exists()
        save(out/"result.json", result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    opts = cli.parse_args()
    os.umask(0o077)
    opts.output.mkdir()
    opts.mode = "resident" if opts.seconds else "functional"
    for index, case in enumerate(CASES):
        exercise(opts, index, *case)
