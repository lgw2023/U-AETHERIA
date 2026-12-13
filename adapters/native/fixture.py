"""Only the test launcher imports main. No Host, network adapter or persistent store."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import patch
from time import monotonic_ns
from uuid import uuid4

from aetheria_m0.adapters import MockAdapter
from aetheria_m0.core import Core
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation

# Controlled latency at the mock boundary. No renderer instructions in text.
LINES = {
    "first": ("你好，栖光。", "你好，今天过得怎么样？", 0),
    "second": ("有件事想和你说。", "我在听，你可以慢慢说。", 1),
    "third": ("今天把那件事做完了。", "原来是这样，我明白了。", 3),
    "quiet": ("这条只要文字。", "好的。", None),
    "missing": ("这条音频不可用。", "嗯，我想一想。", 9),
    "failure": ("测试失败。", "", None),
    "pending": ("hold", "", None),
}


class Fixed(MockAdapter):
    async def submit(self, text):
        self.fail = text == LINES["failure"][0]
        self.answer = next(v[1] for v in LINES.values() if v[0] == text)
        return await super().submit(text)

    async def next_event(self):
        frame = await super().next_event()
        if frame["event"] == "delta":
            await asyncio.sleep(1.72 if self.answer else 0.15)
            frame["text"] = self.answer[:2] or "等"
        if frame["event"] == "terminal" and frame["kind"] == "completed":
            if self.fail:
                return {**frame, "kind": "failed", "messages": [], "cause": "fixture"}
            await asyncio.sleep(1.36)
            frame["messages"][0]["text"] = self.answer
        return frame


class Fixture:
    """Keep SQLite and the Core runtime on one dedicated test thread."""

    def __init__(self):
        self.pool = ThreadPoolExecutor(1)
        self.loop = asyncio.new_event_loop()
        self.pool.submit(self.loop.run_forever)
        self.binding = None
        self.generation = 0
        self.operation = self.last = None
        self.surface = uuid4().hex + uuid4().hex
        try:
            asyncio.run_coroutine_threadsafe(self.open(), self.loop).result(timeout=6)
        except BaseException:
            self.close()
            raise

    async def open(self):
        self.store = Store(":memory:")
        self.core = Core(
            SimpleNamespace(
                adapter="mock",
                persona_context=False,
                social_context=False,
                fixture_faults=False,
            ),
            self.store,
        )
        self.mock = patch("aetheria_m0.core.MockAdapter", Fixed)
        self.mock.start()
        self.core.start_runtime()
        await asyncio.wait_for(self.core.runtime_started.wait(), 3)
        if self.core.runtime_state != "ready":
            raise RuntimeError("mock runtime unavailable")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def receipt(self, keys):
        async def send():
            return await self.call(
                "workshop_receipt",
                **keys,
                stages=["accepted", "started", "visual_committed"],
            )

        return asyncio.run_coroutine_threadsafe(send(), self.loop).result(timeout=5)

    def step(self, action=None):
        return asyncio.run_coroutine_threadsafe(self.observe(action), self.loop).result(
            timeout=5
        )

    async def call(self, method, **kw):
        return await self.core.command(dict(self.binding, method=method, **kw))

    async def observe(self, action):
        if action in ("bind", "switch"):
            if self.binding:
                await self.call("workshop_retire")
            _, scope = new_conversation(self.store)
            self.generation += 1
            self.binding = dict(
                character_id=scope.character_id,
                conversation_id=scope.conversation_id,
                surface_id=self.surface,
                generation=self.generation,
            )
            self.operation = self.last = None
        if not self.binding:
            return None
        if action == "retire":
            result = await self.call("workshop_retire")
            self.binding = None
            return result
        if action in LINES:
            self.generation += 1
            self.binding["generation"] = self.generation
            self.operation = f"turn-{self.generation}"
            self.line = LINES[action]
            await self.call("submit", operation=self.operation, text=self.line[0])
        if action == "cancelRequest":
            result = await self.call("cancel", operation=self.operation)
            if not result["accepted"]:
                raise ValueError("Core did not cancel running turn")
        item = await self.call("workshop_state")
        if self.operation:
            if item["operation"] != self.operation:
                raise ValueError("wrong latest operation")
            keys = {
                k: item[k] for k in ("command_id", "core_epoch", "turn_id", "operation")
            }
            if not (await self.call("workshop_validate", **keys))["valid"]:
                raise ValueError("stale command")
            turn = await self.call("get", operation=self.operation)
            state = turn["turn_state"]
            if state == "completed" and turn["response"] != self.line[1]:
                raise ValueError("unexpected local reply")
        else:
            state = "bound"
        identity = (item.get("command_id"), state)
        if identity == self.last:
            return None
        self.last = identity
        return {
            **self.binding,
            **item,
            "state": state,
            "published": monotonic_ns(),
            "audio": self.line[2] if state == "completed" else None,
        }

    async def shutdown(self):
        try:
            await self.observe("retire")
        finally:
            self.core.runtime.cancel()
            await asyncio.gather(self.core.runtime, return_exceptions=True)
            self.mock.stop()
            self.store.close()

    def close(self):
        try:
            asyncio.run_coroutine_threadsafe(self.shutdown(), self.loop).result(
                timeout=6
            )
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.pool.submit(self.loop.close).result()
            self.pool.shutdown()
