"""Inject jumps inside completion and on both sides of a committed turn."""
import asyncio
from pathlib import Path
import sys
from unittest.mock import patch

import json

from aetheria_m0.cognition import discover
from aetheria_m0.identity import new_id, now_ms
from m0.tests import batch_memory_integration as batch
from m0.tests.test_memory import source


async def scenario(s, realtime):
    batch.enable(s)
    driver = s.core.continuous
    base = now_ms()
    cut = driver.current()["after_seq"]
    events = []
    for days in (4, 18, 23, 65, 90, 3):
        clock = base + days * 86400000
        driver.clock = s.core.store.cognition_clock = lambda: clock
        driver.clock_changed()
        def jump(store, operation, get_clock):
            driver.clock_changed()
            discover(store, operation, get_clock)

        with patch("aetheria_m0.cognition.discover", jump):
            events.append(source(s.core.store, s.scope, new_id(), f"我第{days}天的早餐喜欢喝乌龙茶。"))
        driver.clock_changed()
        assert driver.current()["after_seq"] == cut
    rows = list(s.db.execute("""SELECT n.source_event_id FROM memory_inbox n
        JOIN experience_sources x USING(source_event_id) WHERE n.state='pending' ORDER BY x.history_seq"""))
    assert [r[0] for r in rows] == events
    clock = base + 120 * 86400000
    s.endpoint.responder = lambda *_: json.dumps(dict(schema=batch.SCHEMA, items=[]))
    for _ in range(2):
        driver.tick()
        await asyncio.wait_for(driver.batches.task, 15)
    assert s.db.execute("SELECT count(*) FROM memory_inbox WHERE state='done'").fetchone()[0] == len(events)
    print("Immediate jumps, same-transaction interruption and rewind", len(rows), "/", len(events))


if __name__ == "__main__":
    with patch.object(batch, "scenario", scenario):
        asyncio.run(batch.main(Path(sys.argv[1])))
