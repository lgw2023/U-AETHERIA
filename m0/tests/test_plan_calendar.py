from datetime import datetime
import os
import time
import unittest
from unittest.mock import patch

from aetheria_m0.hybrid_recall import chat_memory
from aetheria_m0.plan_calendar import anchor, resolve, schedule


class PlanCalendar(unittest.TestCase):
    def setUp(self):
        self.received = int(datetime(2026, 12, 31, 23, 59).timestamp() * 1000)
        self.plan = dict(kind="event", phase="planned", actor="owner", modality="planned",
                         quote="我明天打算去西湖旅游。", content="我明天去西湖旅游。", time_quote="明天", precision="relative")

    def test_at_midnight_follow_up_never_changes_phase(self):
        plan = anchor(self.plan, self.received)
        day = schedule(plan, self.received)
        self.assertEqual(day, "2027-01-01")
        self.assertEqual(plan["precision"], "day")
        self.assertEqual(plan["valid_at"], self.received + 60000)
        for delay in (-1, 0, 60000):
            item = chat_memory(dict(plan, plan_day=day), plan["valid_at"] + delay)
            label = "今天" if delay >= 0 else "明天"
            self.assertEqual(item["content"], f"我{label}（2027-01-01 周五）去西湖旅游。")
            self.assertEqual(item["event"], dict(actor="owner", phase="planned", follow_up=delay >= 0))
        self.assertIsNone(schedule(dict(plan, valid_at=plan["valid_at"] + 1), self.received))

    def test_only_unique_days(self):
        for word, day in (("后天", 2), ("下周一", 4), ("下星期天", 10)):
            self.assertEqual(resolve(word, self.received)[1].day, day)
        for phrase in ("下周", "下周末", "下下周五", "明天到后天", "下周一到周五", "也许明天", "明天之前",
                       "北京时间明天", "明天或周五", "不是明天", "今天说明天"):
            self.assertIsNone(resolve(phrase, self.received), phrase)
        for change in (dict(modality="reported"), dict(phase="completed"), dict(time_quote="后天"),
                       dict(valid_at=123, precision="instant"), dict(kind="open_loop"), dict(condition="晴天")):
            plan = dict(self.plan, **change)
            self.assertIs(anchor(plan, self.received), plan)

    @unittest.skipUnless(hasattr(time, "tzset"), "requires system time zone support")
    def test_calendar_days_across_dst(self):
        try:
            with patch.dict(os.environ, TZ="America/New_York"):
                time.tzset()
                start = int(datetime(2026, 3, 8).timestamp()*1000)
                target = resolve("明天", start)[1]
                self.assertEqual(target.hour, 0)
                self.assertEqual(target.timestamp() - start/1000, 23 * 3600)
        finally:
            time.tzset()
