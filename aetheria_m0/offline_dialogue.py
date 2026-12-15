"""Opt-in mock dialogue for an isolated UI acceptance profile."""

import asyncio
import uuid

from .adapters import MockAdapter

ANSWERS = {
    "收到。": "好的。",
    "好。": "好的。",
    "你好，栖光。": "你好，今天过得怎么样？",
    "今天把那件事做完了。": "原来是这样，我明白了。",
    "这条只要文字。": "好的。",
    "这条音频不可用。": "嗯，我想一想。",
}


class OfflineDialogue(MockAdapter):
    async def generate(self, message, text):
        ids = {"sessionId": self.session, "messageId": message, "turn": self.number}
        self.target = {**ids, "attemptId": message}
        self.prefix = ""
        answer = ANSWERS.get(text.strip(), "我在听，你可以慢慢说。")
        await self.events.put({"event": "turn", **ids})
        await self.events.put({"event": "attempt", **self.target, "revision": 1})
        try:
            # Explicit short-turn fixtures also exercise early Think replacement.
            fast = text.strip() in ("收到。", "好。")
            await asyncio.sleep(0.16 if fast else 1.85)
            self.prefix = answer[:2]
            await self.events.put({"event": "delta", **self.target, "revision": 2, "text": self.prefix})
            await asyncio.sleep(0.09 if fast else 0.85)
            terminal = dict(kind="completed", cause=None,
                            messages=[dict(messageId=uuid.uuid4().hex, text=answer)])
            if text.strip() == "测试失败。":
                terminal = dict(kind="failed", cause="fixture", messages=[])
        except asyncio.CancelledError:
            terminal = dict(kind="aborted", cause="user", messages=[])
        await self.events.put({"event": "terminal", **ids, **terminal})
        self.target = None

    async def read_prefix(self, target):
        if self.target and self.target == target:
            return {"text": self.prefix, "cursor": len(self.prefix)}
        return None
