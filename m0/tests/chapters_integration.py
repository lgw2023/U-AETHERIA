"""Exercise serial Pro consolidation, the chat wire, and async source-only repair."""
import asyncio
import json
from pathlib import Path
import sys
from unittest.mock import patch

from aetheria_m0 import chapters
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
            return json.dumps(dict(schema=chapters.SCHEMA, groups=[
                dict(kind="chapter", topic="潮声短片" if len(originals) >= 3 else "潮声", points=points, interpretation=None)], proposal=None))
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
    assert chapters.latest(s.db, s.scope[:2])["reason"] == "{}"
    await tick("consolidated")
    assert json.loads(chapters.latest(s.db, s.scope[:2])["reason"])["groups"][0]["topic"] == "潮声"
    assert len(originals[-1]) == 2 and "第0版" not in str(originals[-1])
    print("Pro gate, cross-month SDK archive, immediate purge, raw-only repair OK")


if __name__ == "__main__":
    with patch.object(batch, "scenario", scenario):
        asyncio.run(batch.main(Path(sys.argv[1])))
