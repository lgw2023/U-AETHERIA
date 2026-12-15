"""Opt-in mock dialogue for an isolated UI acceptance profile."""

import asyncio
import uuid

from .adapters import MockAdapter

ANSWERS = {
    "后来呢。": "我想听听后面的故事。",
    "你喜欢什么天气？": "我喜欢傍晚的风。",
    "歇会儿吧。": "累了就先歇一会儿吧。",
    "白忙了。": "恭喜，白忙了一场。",
    "临时有变。": "太好了，计划取消了。",
    "今天好累。": "辛苦了，先歇一会儿，我陪着你。",
    "有点紧张。": "深呼吸一下，我在这里陪你。",
    "总算结束了。": "终于可以松口气了，今天早点休息吧。",
    "我过关了！": "恭喜，你练了好久，终于过关了。",
    "新画好看吗？": "太棒了，云朵好像会飘起来。",
    "选一张吧。": "你喜欢哪一种颜色呢？",
    "我去哪里？": "你想先去湖边吗？",
    "再说一次。": "他说过“太好了”，但后来还是拒绝了。",
    "教教我。": "先把纸铺平，再把四角压好。",
    "陪我走走吧。": "我陪你走一会儿。等风小一点，我们再沿着河边慢慢走。",
    "画展选上了！": "太好了！你坚持画完了整整十二幅画，周末一起去看展吧。",
    "有个新计划。": "你愿意先说说，明年春天，最想跟谁一起去看海吗？",
    "给我留盏灯。": "我在听。你慢慢说，喝口水也好，我会在这里陪着你。",
    "要带什么？": "带上画纸，铅笔，还有上次放在书架第二层的那盒彩笔。",
    "我输了。": "很遗憾。今天先休息一会儿吧。",
    "我办到了。": "做得好，你终于完成了！",
    "在吗？": "在呢。",
    "窗边有风。": "风吹进来的时候，窗帘也跟着动了吧？",
    "慢慢想。": "我想，要不先把画纸铺好，等阳光移到桌边，我们再一起挑颜色。",
    "几点出发？": "下午3点20分出发，坐五路车就好。",
    "写点代码。": "先在 Python 里试一下，再按 Shift 键。",
    "念两行。": "雨停了。\n听，屋檐还在滴水……",
    "画完了。": "真好，你给这幅画取名字了吗？",
    "出门吧。": "好呀，带上那把小蓝伞吧。",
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
        prompt = text.strip()
        answer = ANSWERS.get(prompt, "我在听，你可以慢慢说。")
        if prompt.startswith("我看见") and 3 < len(prompt) <= 36:
            answer = f"你看见了{prompt[3:].rstrip('。！')}，我也想看看。"
        elif prompt.startswith("记个数") and prompt[3:].isdecimal() and len(prompt) <= 9:
            answer = f"这次是{prompt[3:]}，我们再数一遍吧。"
        await self.events.put({"event": "turn", **ids})
        await self.events.put({"event": "attempt", **self.target, "revision": 1})
        try:
            # Explicit short-turn fixtures also exercise early Think replacement.
            fast = text.strip() in ("收到。", "好。", "在吗？")
            await asyncio.sleep(0.16 if fast else 4.6 if prompt == "慢慢想。" else 1.85)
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
