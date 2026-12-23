"""End-to-end opt-in, switch, actual HTTP history, and revocation using a loopback recipient."""
import asyncio
from pathlib import Path
import sys
from unittest.mock import patch

from m0.tests import batch_memory_integration as batch
from m0.tests.model_gateway_integration import cognition, submit, completed
from m0.tests.test_memory import scopes_card


async def scenario(s, realtime):
    options = dict(limit=600, categories={k: dict(auto=False, chat=True) for k in ("preference", "plan", "people")})
    s.endpoint.responder = lambda *_: "我建议叫晨间灯塔。"
    legacy = "想个方案名吧。"
    await completed(s, await submit(s, legacy))
    cognition(s, "mode", mode="local", revision=cognition(s, "status")["revision"])
    preview = cognition(s, "continuity_review", **options)
    assert preview["continuity"] == "owner_history_v1"
    cognition(s, "continuity_authorize", **options, review=preview["review"])
    plan = cognition(s, "dialogue_review")
    assert plan["purpose"] == "paired_history_v2"
    cognition(s, "dialogue_authorize", review=plan["review"])
    s.endpoint.responder = lambda *_: "好呀。"
    first = "那本书的名字是晨间灯塔，封面还没想好。"
    secret = "我的银行卡密码是123456。"
    ordinary = "我有点焦虑，咖啡馆地址是星谷路九号。"
    for text in (ordinary, first, secret):
        await completed(s, await submit(s, text))
    original = s.scope
    target = scopes_card(s.core.store, original.character_id)
    cognition(s, "switch", next_conversation_id=target.conversation_id)
    s.scope = target
    ask = "那本书的名字是什么来着？焦虑时说的咖啡馆地址呢？"
    await completed(s, await submit(s, ask))
    sent = s.endpoint.archives[ask]
    assert not sent.get("turns") and first in str(sent.get("episodes")) and secret not in str(sent), sent
    assert ordinary in str(sent["episodes"]), sent
    assert legacy in str(sent["episodes"]) and "我建议叫晨间灯塔。" in str(sent["episodes"]), sent
    for n in range(2, 6):
        prompt = f"第{n}回合，接着聊聊吧。"
        await completed(s, await submit(s, prompt))
        sent = s.endpoint.archives[prompt]
        assert sent["turns"] and legacy in str(sent["episodes"]), sent
    cognition(s, "mode", mode="closed", revision=cognition(s, "status")["revision"])
    follow = "能接着说吗？"
    await completed(s, await submit(s, follow))
    after = s.endpoint.archives[follow]
    assert "episodes" not in after and first not in str(after) and "好呀" not in str(after), after
    print("isolated provider verified episode projection, sensitive omission and transitive revocation")


if __name__ == "__main__":
    with patch.object(batch, "scenario", scenario):
        asyncio.run(batch.main(Path(sys.argv[1])))
