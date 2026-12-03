"""Compare local extraction/observation gates on the same fixed synthetic statements."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from aetheria_m0 import assisted_claim, role_observation
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.memory_relevance_fixture import FACTS, config, FIXTURE_KEY
from m0.tests.provider import provider
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source

# These are reviewed-as-input fact/observation types, not model outputs.
NATURAL = [
    ("preference.drink", "喝东西我一般点桂花乌龙茶。"),
    ("preference.drink", "工作日里，我更爱喝冰滴咖啡。"),
    ("preference.drink", "下雨的时候我才喝姜茶。"),
    ("preference.food", "点面时我爱加一份青菜。"),
    ("preference.food", "我吃意面时喜欢清淡口味。"),
    ("interest.reading", "我逛书店会先看散文那一排。"),
    ("interest.reading", "我想读带地图的航海小说。"),
    ("preference.communication", "我看回复时总是先找结论。"),
    ("preference.communication", "回复太长时，我倾向于先看摘要。"),
    ("schedule.workday", "我把周三到周五排成工作日。"),
    ("schedule.routine", "我睡前会去阳台给花浇水。"),
    ("schedule.routine", "我每周三整理书桌。"),
]
OBSERVED = [
    ("observation.expression_style.summary", "我注意到你先概括了重点。"),
    ("observation.expression_style.explanation", "你刚才用一个例子解释了做法。"),
    ("observation.interaction_preference.ask", "你刚才并没有先问我，而是直接给出了建议。"),
    ("observation.interaction_preference.respond", "刚才你复述了我的话。"),
]
NEGATIVE = ["同事喜欢喝咖啡。", "如果我喜欢吃意面就好了。", "我喜欢读什么？",
            "我的账号要换了。", "我希望你以后先问我的意见。", "下午好。"]


def exercise(root, endpoint):
    route = configure(root, endpoint, categories=MEMORY_CATEGORIES)
    cases = [(t,s) for _,t,s in FACTS] + NATURAL + OBSERVED + [(None,s) for s in NEGATIVE]
    rows = []
    with closing(Store(root/"core.sqlite")) as store, patch.dict(os.environ, {route["credential_ref"]:FIXTURE_KEY}):
        core = Core(config(root), store)
        core.runtime_state = "ready"
        _, scope = new_conversation(store)
        def call(method, **args):
            return core.continuous.command(scope, "cognition_"+method, {**scope._asdict(), **args}, valid_id)
        call("mode", mode="local", revision=call("status")["revision"])
        call("authorize", days=1, maximum=1, review=call("review", days=1, maximum=1)["review"])
        for topic, text in cases:
            event = source(store, scope, new_id(), text)
            item = store.db.execute("SELECT kind,topic,grant_id FROM cognition_opportunities WHERE source_event_id=?",
                                    (event,)).fetchone()
            try:
                assisted_claim.selection(text, 0, len(text))
                selectable = True
            except Rejected:
                selectable = False
            a26_topics = []
            for observation in role_observation.TOPICS:
                try:
                    role_observation.selection(text, 0, len(text), observation)
                except Rejected:
                    continue
                a26_topics.append(observation)
            rows.append(dict(text=text, label=topic, a25_selection=selectable,
                             a25_extractive_value=bool(selectable and assisted_claim.editable(topic,text.rstrip("。"))),
                             a27_discovery=item["topic"] if item else None,
                             a27_attached_grant=bool(item and item["grant_id"]),
                             a26_observation_topics=a26_topics))
            if item:
                call("ignore", source_event_id=event)
        assert not endpoint.requests and not endpoint.discovery_requests
    return rows


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, provider() as endpoint:
        print(json.dumps(exercise(Path(tmp),endpoint), ensure_ascii=False, indent=2))
