import json
import unittest

from aetheria_m0.evolution_projection import scene_hint
from aetheria_m0.reply_status import ordinary_reply, summary


class ReplyStatus(unittest.TestCase):
    def test_answered_music(self):
        owner = "又在通勤。配乐需要一开始就铺满吗？"
        record = dict(schema="reply_status_v1", addressed=True, topic="配乐需要一开始就铺满吗")
        text = summary(owner, "joy", json.dumps(record))
        self.assertIn("栖光已回应", text)
        self.assertNotIn("未回应", summary(owner, "joy"))
        for patch in (dict(topic="栖光明天要去看电影"), dict(addressed=1), dict(plan=True)):
            with self.assertRaises(ValueError):
                summary(owner, "joy", json.dumps(dict(record, **patch)))

    def test_response_to_feeling_keeps_open_event(self):
        owner = "影展明天放榜。我好紧张。"
        raw = json.dumps(dict(schema="reply_status_v1", addressed=True, topic="我好紧张"))
        text = summary(owner, "warm", raw, excerpt="影展明天放榜")
        self.assertIn("影展明天放榜", text)
        self.assertIn("栖光已回应", text)
        self.assertNotIn("已入围", summary(owner, "warm", raw, excerpt="已入围"))
        with self.assertRaises(ValueError):
            summary(owner, "warm", raw.replace("true", "1"), excerpt="影展明天放榜")

    def test_multiline_privacy(self):
        self.assertTrue(ordinary_reply("我在听。\n\n配乐可以稍后再进。"))
        for text in ("\n", "好呀。\r\n我的银行卡密码是123456。", "好呀。\n<face:happy>", "a\x00"):
            self.assertFalse(ordinary_reply(text))

    def test_scene(self):
        for scene in ("吐槽工作时", "吐槽工作"):
            self.assertEqual(scene_hint(scene, "少追问"), "吐槽工作时，少追问")
