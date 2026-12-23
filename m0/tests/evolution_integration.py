"""Isolated Core, unmodified SDK, loopback provider. Exercise the actual authorization and projection."""
import asyncio
import json
from pathlib import Path
import sys
from threading import Event
from unittest.mock import patch

from aetheria_m0.evolution_contract import SCHEMA, MODEL
from aetheria_m0.identity import now_ms
from m0.tests import batch_memory_integration as batch
from m0.tests.model_gateway_integration import cognition, submit, completed
from m0.tests.test_memory import scopes_card


async def scenario(s, realtime):
    driver = s.core.continuous
    clock = now_ms() + 100
    driver.clock = s.core.store.cognition_clock = lambda: clock
    options = dict(limit=60, categories={k: dict(auto=False, chat=True) for k in ("preference", "plan", "people")})
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    preview = cognition(s, "evolution_review", **options)
    assert preview["evolution"] == SCHEMA and preview["evolution_model"] == MODEL
    result = cognition(s, "evolution_authorize", **options, review=preview["review"])
    assert result["batch"]["evolution"] == SCHEMA
    s.delivery("presence", available=True, cognition_idle=False)

    async def say(text, background=None):
        nonlocal clock
        clock += 10000
        s.endpoint.responder = lambda t, archive: "好呀。" if archive is not None or not background else background()
        await completed(s, await submit(s, text))
        return s.endpoint.archives[text]

    async def process(answer, handoff=False):
        sent, release = Event(), Event()

        def provider(*_):
            sent.set()
            if handoff:
                release.wait(8)
            return json.dumps(answer, ensure_ascii=False)

        s.endpoint.responder = provider
        last = driver.batches.task
        driver.tick()
        task = driver.batches.task
        assert task and task is not last, list(map(dict, s.db.execute("SELECT * FROM memory_inbox")))
        if handoff:
            try:
                assert await asyncio.to_thread(sent.wait, 5)
                switch()
                driver.evolution.invalidate()
            finally:
                release.set()
        await asyncio.wait_for(task, 12)
        row = s.db.execute("SELECT * FROM memory_batches ORDER BY rowid DESC LIMIT 1").fetchone()
        assert row["state"] in ("done", "reflected"), dict(row)
        return row["model"]

    def switch():
        target = scopes_card(s.core.store, s.scope.character_id)
        cognition(s, "switch", next_conversation_id=target.conversation_id)
        s.scope = target

    answer = dict(schema=SCHEMA, mood="joy", summary="讨论了上班路上的阅读节奏。", positive=True,
                  corrections=dict(expression_style=False, interaction_preference=False), proposal=None)
    secret = "我的银行卡密码是123456。"
    await say(secret)
    for i in range(2):
        await say(f"第{i+1}次坐地铁，路上请简短点说。")
        clock += 46000
        await process(dict(schema=batch.SCHEMA, items=[]))
        if i:
            answer["proposal"] = dict(field="expression_style", value="brief", scene="通勤", support=[1, 2],
                                      contrary=[], check="两次通勤均一致", until="离开通勤场景",
                                      subject="interaction", anchor="")
        assert await process(answer, handoff=True) == MODEL
        assert secret not in str(s.endpoint.requests[-1])
        switch()
    sent, release = Event(), Event()

    def delayed(*_):
        sent.set()
        release.wait(8)
        return json.dumps(dict(answer, corrections=dict(expression_style=True, interaction_preference=False)))

    actual = await say("今天又在通勤。", delayed)
    assert "精简" in str(actual.get("companionship")), actual
    assert len(actual["companionship"]["recent"]) == 2
    assert not actual.get("persona") and not actual.get("relationship")
    print("Flash receipt, source filters, independent sessions and SDK guidance OK", flush=True)
    try:
        assert await asyncio.to_thread(sent.wait, 5)
        task = driver.evolution.task
        revision = cognition(s, "status")["revision"]
        await s.core.command(dict(method="cognition_revoke", revision=revision, **s.scope._asdict()))
        await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
        assert task.cancelled()
    finally:
        release.set()
    assert not s.core.store.persona.get(s.scope.character_id)["fields"]
    after = await say("还能接着说吗？")
    assert "companionship" not in after and "好呀" not in str(after)
    print("in-flight cancellation, late write and transitive revocation OK")


if __name__ == "__main__":
    with patch.object(batch, "scenario", scenario):
        asyncio.run(batch.main(Path(sys.argv[1])))
