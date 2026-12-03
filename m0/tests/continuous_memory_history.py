"""Check shared A25/A27 source, candidate and version authority across real SDK requests."""
import argparse
import asyncio
import json
import os
from pathlib import Path

from aetheria_m0.assisted_claim import INSTRUCTION
from aetheria_m0.core import valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from m0.tests.proactive_generation_races import scenario
from m0.tests.test_memory import source


async def exercise(dsh, case):
    async with scenario(dsh, MEMORY_CATEGORIES) as s:
        core, scope = s.core, s.scope
        old = "我喜欢喝绿茶。"
        new = "我喜欢喝红茶。" if case == "conflict" else old
        def call(driver, method, **params):
            return driver.command(scope, method, {**scope._asdict(), **params}, valid_id)
        def bg(method, **params):
            return call(core.continuous, "cognition_" + method, **params)
        def manually_review(target, action, **params):
            return core.store.memory.review(scope.character_id, target, new_id(),
                                            dict(action=action, expected_version=1, **params))
        def result(text, _):
            return json.dumps(dict(kind="fact", topic="preference.drink", quote=text,
                                   value=text.rstrip("。"), qualifiers=[]), ensure_ascii=False)
        s.endpoint.responder = result
        sid = source(core.store, scope, new_id(), old)
        sel = dict(source_event_id=sid, renderer_pid=os.getpid(), start=0, end=len(old), request_key=new_id())
        driver = core.assisted
        review = call(driver, "assisted_preview", **sel)
        call(driver, "assisted_authorize", review=review["review"], max_calls=1)
        preview = call(driver, "assisted_preview", **sel)
        call(driver, "assisted_confirm", **sel, preview=preview["preview"])
        await driver.task
        first = call(driver, "assisted_receipt", request_key=sel["request_key"])
        assert first["status"] == "candidate", first
        cid = first["candidate_id"]
        if case == "rejected":
            manually_review(cid, "reject")
        elif case in ("accepted", "conflict", "forgotten"):
            mid = manually_review(cid, "accept")["memory_id"]
            if case == "forgotten":
                manually_review(mid, "forget")
        bg("mode", mode="local", revision=bg("status")["revision"])
        grant = bg("review", days=1, maximum=1)
        bg("authorize", days=1, maximum=1, review=grant["review"])
        source(core.store, scope, new_id(), new)
        s.pulse()
        core.continuous.tick()
        if core.continuous.task:
            await core.continuous.task
        summary = bg("status")
        item, = summary["items"]
        if case == "forgotten":
            assert item["status"] == "source_ineligible" and summary["used"] == summary["pending"] == 0, summary
        else:
            assert item["status"] == "candidate" and summary["sent"] == summary["used"] == 1
            if case == "conflict":
                assert item["candidate_id"] != cid and summary["pending"] == 1
                details = core.store.memory.inspect(scope.character_id, item["candidate_id"])
                assert details["current_content"] == old[:-1] and details["content"] == new[:-1]
                assert details["conflicts"] == [dict(kind="different_value", memory_id=mid, version=1)]
                try:
                    manually_review(item["candidate_id"], "accept")
                except Rejected as exc:
                    assert str(exc) == "memory_conflict"
                else:
                    raise AssertionError("implicit update")
                updated = manually_review(item["candidate_id"], "update")
                assert updated["memory_id"] == mid and updated["memory_version"] == 2
            else:
                assert item["candidate_id"] == cid and item["review_status"] == case, item
                assert summary["pending"] == (case == "pending")
        assert len(s.endpoint.requests) == 1 + summary["sent"] and not s.endpoint.discovery_requests
        for payload, text in zip(s.endpoint.requests, (old, new)):
            assert payload["system"] == INSTRUCTION
            assert payload["messages"] == [dict(role="user",content=[dict(type="text",text=text)])]
        return dict(case=case, manual_http=1, auto_http=summary["sent"], auto_admissions=summary["used"],
                    pending_before_owner_update=summary["pending"], opportunity=item["status"], review=item["review_status"])


async def main(args):
    with args.output.open("x") as log:
        for case in ("pending", "accepted", "rejected", "conflict", "forgotten"):
            print(json.dumps(await exercise(args.dsh, case)), file=log, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsh", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    asyncio.run(main(parser.parse_args()))
