"""Local civil time, evidence and delivery invariants without network access."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0 import care, care_contract as contract, proactive_generation


class Calendar(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 12, 21, tzinfo=timezone(timedelta(hours=8)))
        self.midnight = int(self.start.timestamp()*1000)
        self.plan = dict(day="2026-12-21", zone="+0800", time=self.midnight+900*60000,
                         remind=None, midnight=self.midnight, original="我今天15:00去天文台，14:40提醒我。")

    def phase(self, minute, opening=False):
        now = self.start+timedelta(minutes=minute)
        return contract.phase(self.plan, int(now.timestamp()*1000), now, opening)

    def test_windows(self):
        self.assertIsNone(self.phase(509, True))
        self.assertEqual(self.phase(510, True), "today")
        self.assertIsNone(self.phase(869))
        self.assertEqual(self.phase(870), "today")
        self.assertIsNone(self.phase(900))
        self.assertEqual(self.phase(900, True), "elapsed")
        self.assertIsNone(self.phase(1350, True))
        self.assertEqual(self.phase(1440+510), "followup")
        self.assertIsNone(self.phase(2880+510))

    def test_request_time_and_timezone(self):
        self.plan["remind"] = self.midnight+880*60000
        self.assertIsNone(self.phase(879))
        self.assertEqual(self.phase(880), "today")
        self.assertIsNone(self.phase(885))
        self.plan["zone"] = "+0900"
        self.assertIsNone(self.phase(880))
        self.assertIsNone(self.phase(880, True))

    def test_date_without_confirmed_hour(self):
        self.plan["time"] = None
        self.assertIsNone(self.phase(880))
        self.assertEqual(self.phase(880, True), "today")

    def test_grounded_time(self):
        row = dict(schema="care_calendar_v1", state="open", time="15:00", time_quote="15:00",
                   remind="14:40", remind_quote="14:40", topic="天文台")
        data = contract.review(json.dumps(row), self.plan)
        self.assertEqual(data["time"], self.plan["time"])
        for change in (dict(time_quote="15:01"), dict(time="16:00"), dict(remind="25:00"),
                       dict(topic="医院"), dict(extra=1), dict(state="unknown")):
            with self.assertRaises(ValueError):
                contract.review(json.dumps(dict(row, **change)), self.plan)
        for state in ("cancelled", "done", "declined", "uncertain", "moved"):
            self.assertEqual(contract.review(json.dumps(dict(row, state=state)), self.plan), dict(state=state))

    def test_invitation_requires_topic_time_and_independent_pass(self):
        for text in ("喝咖啡吗？", "天文台别忘了。"):
            self.assertIsNone(proactive_generation.care_invitation(json.dumps(dict(kind="speak", text=text)),
                dict(topic="天文台", time="15:00", phase="today")))
        self.assertFalse(contract.audited('{"schema":"care_audit_v1","pass":1}'))
        self.assertFalse(contract.audited('{"schema":"care_audit_v1","pass":false}'))

    def test_purpose_and_mention_are_extractive(self):
        row = dict(schema="care_calendar_v1", state="open", time="15:00", time_quote="15:00",
                   remind="14:40", remind_quote="14:40", topic="天文台", purpose="出门")
        plan = dict(self.plan, original=self.plan["original"]+"出门。")
        self.assertEqual(contract.review(json.dumps(row), plan)["purpose_length"], 2)
        with self.assertRaises(ValueError):
            contract.review(json.dumps(row), self.plan)
        payload = dict(topic="天文台", time="15:00", phase="today", purpose="出门")
        self.assertIsNone(proactive_generation.care_invitation(
            json.dumps(dict(kind="speak", text="15:00 天文台，留点时间给你。")), payload))
        with self.assertRaises(ValueError):
            contract.mentioned('{"schema":"care_mention_v1","quote":"天文台"}', dict(owner="早", assistant="嗨"))

    def test_requested_departure_keeps_the_event_clock(self):
        data = dict(phase="today", time="09:30", topic="做陶杯", purpose="出门",
                    requested="09:00", venue="陶艺馆")
        self.assertEqual(contract.required_verbatim(data), ["09:30", "做陶杯", "陶艺馆", "出门"])
        for clock in ("", "09:00", "09:30"):
            draft = json.dumps(dict(kind="speak", text=f"{clock} 去陶艺馆做陶杯，该出门了。".strip()))
            # A response or later hint cannot relax the caller's validation.
            message = proactive_generation.care_invitation(draft, dict(data, required_verbatim=[]))
            self.assertEqual(bool(message), clock == "09:30")
        self.assertEqual(proactive_generation.check_invitation(None, data), (None, "silent"))
        self.assertEqual(proactive_generation.check_invitation("做陶杯", data), (None, "ungrounded"))
        self.assertEqual(proactive_generation.check_invitation(
            "09:30 去陶艺馆做陶杯，出门前检查密码。", data), (None, "policy"))
        follow = dict(phase="followup", time="09:30", topic="做陶杯", venue="陶艺馆")
        self.assertEqual(contract.required_verbatim(follow), ["做陶杯", "陶艺馆"])

    def test_departure_contrasts_with_private_disclosures(self):
        from aetheria_m0 import local_disclosure, turn_privacy
        for clock, venue, topic, text in (
            ("09:20", "图书馆", "还书", "现在可以准备出门，09:20去图书馆还书。"),
            ("10:30", "画室", "学素描", "该准备出门去画室了，10:30 学素描"),
            ("19:00", "社区剧场", "看演出", "现在可以准备出门，19:00 看演出，地点在社区剧场。"),
            ("15:30", "冰场", "学滑冰", "15:30 学滑冰，现在可以准备出门去冰场了。"),
        ):
            plan = dict(phase="today", time=clock, venue=venue, topic=topic, purpose="出门")
            self.assertEqual(proactive_generation.check_invitation(text, plan), (text, "ready"))
            for secret in ("门禁是三四九", "备用钥匙在花盆下", "病历在包里", "卡号四三二", "薪资三万"):
                self.assertEqual(proactive_generation.check_invitation(text + secret, plan), (None, "policy"))
                self.assertTrue(turn_privacy.sensitive_turn("现在可以准备出门" + secret), secret)
        for secret in local_disclosure._PRIVATE:
            self.assertTrue(turn_privacy.sensitive_turn(secret), secret)
        for public in local_disclosure._PUBLIC:
            self.assertFalse(turn_privacy.sensitive_turn(public), public)

    def test_public_art_with_and_without_private_disclosure(self):
        from aetheria_m0 import local_disclosure, turn_privacy
        caption = "是云本身，还是水面把云框住的那一下？"
        self.assertFalse(turn_privacy.isolation(caption, assistant=True))
        for secret in local_disclosure._PRIVATE:
            for message in (caption + secret, secret + "。" + caption):
                self.assertTrue(turn_privacy.sensitive_turn(message), secret)

    def test_priority(self):
        now = self.midnight+880*60000
        later = dict(self.plan, mid="a", remind=now, time=now+3600000)
        earlier = dict(self.plan, mid="b", remind=None, time=now+60000)
        for item in (later, earlier):
            item.update(topic="画展", source="s", version=1, receipt="r", proof="p")
        policy = SimpleNamespace(db=SimpleNamespace(execute=lambda *_: SimpleNamespace(fetchone=lambda: None)),
            settings=lambda _: dict(version=1, paused_until=None, enabled=True, frequency="hourly"), store=None,
            calendar=lambda _: self.start+timedelta(minutes=880), quiet=lambda *_: False,
            context=SimpleNamespace(gate=lambda *_: None), frequencies=dict(hourly=3600000))
        with patch.multiple(care, active=lambda *_: {"review": "accepted"}, latest=lambda *_: 1,
                            plans=lambda *_: [earlier, later], read=lambda *_: {},
                            materialize=lambda db, scope, p, cutoff: p):
            self.assertEqual(care.choose(policy, (), now)[1]["mid"], "a")
            later["remind"] = None
            self.assertEqual(care.choose(policy, (), now, opening=True)[1]["mid"], "b")

    def test_audit_reason_is_closed_and_never_confers_permission(self):
        decision = {"schema": "care_audit_v1", "pass": False, "reason": "date"}
        self.assertEqual(contract.audit_result(json.dumps(decision)), "reject_date")
        self.assertFalse(contract.audited(json.dumps(decision)))
        for change in ({"pass": True}, {"reason": "arbitrary text"}, {"reason": None}):
            with self.assertRaises(ValueError):
                contract.audited(json.dumps({**decision, **change}))

    def test_venue_is_required_only_when_grounded(self):
        plan = dict(self.plan, original="我明天15:00去攀岩馆上体验课。")
        row = dict(schema="care_calendar_v1", state="open", time="15:00", time_quote="15:00",
                   remind=None, remind_quote=None, topic="体验课", venue="攀岩馆")
        decision = contract.review(json.dumps(row), plan)
        self.assertEqual(decision["venue_length"], 3)
        with self.assertRaises(contract.Unsupported):
            contract.review(json.dumps(dict(row, venue="网球馆")), plan)
        payload = dict(topic="体验课", venue="攀岩馆", time="15:00", phase="today")
        for text, accepted in (("15:00 体验课。", False), ("15:00 攀岩馆体验课。", True)):
            message = proactive_generation.care_invitation(json.dumps(dict(kind="speak", text=text)), payload)
            self.assertEqual(bool(message), accepted)
