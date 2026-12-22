"""Side-specific disclosure checks. All examples are synthetic."""
import json
import unittest
from unittest.mock import patch

from aetheria_m0 import continuity, growth_metrics, local_disclosure, reply_status, turn_privacy


ORDINARY = (
    "今天给家里打电话", "挂完电话", "今晚给家里打了个电话，心里舒服多了。",
    "雨刚停，拍下了路灯在水中的倒影。",
    "是云本身，还是水面把云框住的那一下？",
    "我喜欢那幅逆光的剪影，天空刚好暗了一点。",
    "明天下午才公布入围名单，今晚先歇会儿。",
    "明天早上坐高铁去杭州，先去西湖边走走。",
    "下了车穿过广场，沿着河走到桥头就好。",
    "这趟车上人不多，窗边还能看见雪山。",
    "又要改第三版了，今天这会开得实在太久。",
    "辛苦了，刚做好的方案被推翻，换我也得缓缓。",
    "那就坐一小会儿，茶还热着呢。",
    "不想说话也行。\n今晚这颗心悬着，我陪你待一会儿。",
    "没关系，等你想聊的时候再说。",
    "星河美术馆的地址是南柯路七号，展厅在二楼。",
    "公开场馆在春风路 108 号，周一闭馆。",
    "咖啡馆就在公园西门，门口有一排长椅。",
)
SECRETS = local_disclosure._PRIVATE + (
    "电话 138-0000-0000", "电话是幺三八零零零零零零零零", "联系电话", "我的联系方式",
    "api_key=synthetic", "我的口令是虚构的", "门禁密码是四三二", "备用钥匙在花盆下",
    "病历号是三九", "我的卡号是四二三", "我的薪资三万", "我家进门用的卡在花盆下",
)


class ExchangePrivacy(unittest.TestCase):
    def test_ordinary_and_prose(self):
        for text in ORDINARY + local_disclosure._PUBLIC:
            with self.subTest(text=text):
                self.assertTrue(continuity.allowed_pair(dict(content="坐一会儿吧", reply=text)))
                self.assertTrue(reply_status.ordinary_reply(text))
                self.assertTrue(continuity.allowed_pair(dict(content=text, reply="好呀")))
        with patch.object(local_disclosure, "disclosure", side_effect=lambda _, assistant: not assistant):
            self.assertTrue(turn_privacy.sensitive_turn(ORDINARY[1]))
            self.assertFalse(turn_privacy.sensitive_turn(ORDINARY[1], assistant=True))
            self.assertFalse(continuity.allowed_pair(dict(content=ORDINARY[1], reply="好呀")))

    def test_bidirectional_veto_including_mixed_messages(self):
        for secret in SECRETS:
            for text in (secret, "拍完就回去。" + secret, secret + "。明天见。"):
                for owner, reply in ((text, "知道了"), ("喝杯茶", text)):
                    with self.subTest(owner=owner, reply=reply):
                        self.assertFalse(continuity.allowed_pair(dict(content=owner, reply=reply)))
                self.assertFalse(reply_status.ordinary_reply(text), text)

    def test_only_owner_discovery_can_use_a_corroborated_iso_day(self):
        from datetime import datetime
        clock = int(datetime(2026, 12, 21, 14).timestamp()*1000)
        text = "我又把青瓷馆领茶壶的安排从下周四挪到下周六，下午四点去。"
        reply = "好，记下了。青瓷馆取茶壶挪到下周六，也就是 2027-01-02，下午四点去，比原来三点晚了一小时。"
        self.assertIsNone(turn_privacy.exchange(text, reply, discovery_at=clock))
        self.assertEqual(turn_privacy.exchange(text, reply), "assistant")
        self.assertFalse(continuity.allowed_pair(dict(content=text, reply=reply)))
        for other in ("收到", text.replace("下周六", "本周六")):
            self.assertEqual(turn_privacy.exchange(other, reply, discovery_at=clock), "assistant")
        for bad in (reply.replace("下周六", "周六"), reply.replace("2027-01-02", "2027-02-01"),
                    reply.replace("2027-01-02", "20270102"), reply + "1", reply + " 别记。"):
            self.assertEqual(turn_privacy.exchange(text, bad, discovery_at=clock), "assistant")
        for secret in SECRETS:
            self.assertEqual(turn_privacy.exchange(text, reply + secret, discovery_at=clock), "assistant")
            self.assertEqual(turn_privacy.exchange(text + secret, reply, discovery_at=clock), "user")

    def test_metadata_only_and_owner_precedence(self):
        with patch.object(growth_metrics, "emit") as emit:
            for owner, reply in (("只看这一条，明天休息。", "收到"), (SECRETS[0], SECRETS[1]),
                                 ("说说看", SECRETS[2]), ("聊聊吧", ORDINARY[1])):
                turn_privacy.exchange(owner, reply, observe=True)
        rows = [c.kwargs for c in emit.call_args_list]
        self.assertEqual([r["side"] for r in rows], ["user", "user", "assistant"])
        self.assertEqual([r["reason"] for r in rows], ["current_only", "sensitive", "sensitive"])
        self.assertEqual(sum(r["user_isolated"] for r in rows), 2)
        self.assertEqual(sum(r["assistant_isolated"] for r in rows), 1)
        for text in (*SECRETS, *ORDINARY):
            self.assertNotIn(text, json.dumps(rows, ensure_ascii=False))
