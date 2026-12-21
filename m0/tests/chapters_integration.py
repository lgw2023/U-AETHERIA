"""Exercise serial Flash consolidation, the chat wire, and async source-only repair."""
import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import patch

from aetheria_m0 import chapters, care
from aetheria_m0.memory import digest
from aetheria_m0.identity import now_ms
from m0.tests import batch_memory_integration as batch
from m0.tests.model_gateway_integration import cognition, submit, completed
from m0.tests.test_memory import scopes_card


async def scenario(s, realtime):
    d = s.core.continuous
    clock = now_ms() + 1000
    d.clock = s.core.store.cognition_clock = s.core.store.cognitive.clock = lambda: clock
    policy = dict(limit=60, categories={k: dict(auto=False, chat=True) for k in ("preference", "plan", "people")})
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    preview = cognition(s, "evolution_review", **policy)
    assert preview["chapter_instruction"] == chapters.INSTRUCTION
    grant = cognition(s, "evolution_authorize", **policy, review=preview["review"])
    assert grant["batch"]["chapters"] == chapters.SCHEMA
    assert preview["chapter_thinking"] == "disabled" and preview["chapter_after"] is None
    active = d.grant(d.current())
    from hashlib import sha256
    assert sha256(chapters.legacy.M5_INSTRUCTION.encode()).hexdigest() == "506d34dfd2b3679f693a791badec0b0760751e5a2cc9856eb45db4cf1deda5e0"
    for text in (chapters.legacy.BASE_INSTRUCTION, chapters.legacy.M5_INSTRUCTION):
        old = digest([chapters.legacy.SCHEMA, text, active["binding_hash"], chapters.ledger.MODEL])
        with s.db:
            care.write(s.db, s.scope, "chapters", approval=old, after=17)
        assert not chapters.consent(s.db, s.scope, active["binding_hash"])
        assert chapters.reviewed_cut(s.db, s.scope, "other-binding") is None
        assert cognition(s, "evolution_review", **policy)["chapter_after"] == 17
    for changed in (text+"!", ""):
        with s.db:
            care.write(s.db, s.scope, "chapters", approval=digest(
                [chapters.legacy.SCHEMA, changed, active["binding_hash"], chapters.ledger.MODEL]), after=17)
        assert cognition(s, "evolution_review", **policy)["chapter_after"] is None
    with s.db:
        care.write(s.db, s.scope, "chapters", approval=old, after=0)
    assert not chapters.consent(s.db, s.scope, active["binding_hash"])
    renewal = cognition(s, "evolution_review", **policy)
    assert renewal["chapter_after"] == 0
    cognition(s, "evolution_authorize", **policy, review=renewal["review"])
    assert chapters.consent(s.db, s.scope, active["binding_hash"])["after"] == 0
    originals = []

    def respond(text, archive):
        if archive is not None:
            return "先留几秒空白。"
        data = json.loads(text)
        if isinstance(data, list):
            return json.dumps(dict(schema=batch.SCHEMA, items=[]))
        if data["mode"] == "chapters":
            originals.append(data["originals"])
            points = [dict(id=r["id"], layer="fact", quote=r["owner"]) for r in data["originals"]]
            return json.dumps(dict(schema=chapters.SCHEMA, evidence=[p["id"] for p in points], groups=[
                dict(kind="chapter", topic="潮声短片" if len(originals) >= 3 else "潮声", points=points, interpretation=None)], proposals=[], signals=[]))
        return json.dumps(dict(schema="companionship_v1", mood="joy", positive=True, summary="不能回喂",
                               corrections=dict(expression_style=False, interaction_preference=False), proposal=None))

    async def tick(expected):
        before = d.batches.task
        d.tick()
        assert d.batches.task is not before, expected
        await asyncio.wait_for(d.batches.task, 10)
        actual = s.db.execute("SELECT state FROM memory_batches ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        assert actual == expected, (actual, expected)

    def switch():
        scope = scopes_card(s.core.store, s.scope.character_id)
        cognition(s, "switch", next_conversation_id=scope.conversation_id)
        s.scope = scope

    s.endpoint.responder = respond
    first = s.scope
    for i in range(3):
        with patch("aetheria_m0.identity.time") as simulated:
            simulated.time_ns.return_value = clock * 1_000_000
            await completed(s, await submit(s, f"潮声第{i}版配乐已经做完。"))
        clock += 46000
        await tick("done")
        await tick("reflected")
        if i:
            await tick("consolidated")
            posted = s.endpoint.requests[-1]
            assert posted["thinking"] == {"type": "disabled"} and "output_config" not in posted
            assert posted["model"] == chapters.ledger.MODEL
        clock += 2 * chapters.WEEK
        switch()
    query = "潮声怎么收尾的？"
    await completed(s, await submit(s, query))
    actual = s.endpoint.archives[query]["companionship"]["archive"]
    assert len(actual[0]["points"]) == 3 and "不能回喂" not in str(originals)
    from aetheria_m0 import evolution_ledger
    with s.db:
        s.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?", (first.conversation_id,))
        evolution_ledger.retire_invalid(s.db, clock)
    data = json.loads(chapters.latest(s.db, s.scope[:2])["reason"])
    assert len(data["groups"][0]["points"]) == 2 and "第0版" not in str(data)
    assert [sum(r["fresh"] for r in batch) for batch in originals] == [2, 1]
    print("Flash gate, incremental originals, cross-month SDK archive and local repair OK")


if __name__ == "__main__":
    with patch.object(batch, "scenario", scenario):
        asyncio.run(batch.main(Path(sys.argv[1])))
