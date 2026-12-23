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

    def test_clock_only_quote_requires_the_same_attached_day(self):
        data = dict(self.plan, quote="我今天16:00去印刷厂取样书，请在15:30提醒我带上取件单。",
                    content="我今天16:00去印刷厂取样书。", time_quote="16:00")
        plan = anchor(data, self.received)
        self.assertEqual(schedule(plan, self.received), "2026-12-31")
        self.assertEqual(plan["time_quote"], "今天")
        for change in (dict(content="我明天16:00去取样书"), dict(content="16:00去取样书"),
                       dict(quote="今天看展，16:00取样书"), dict(quote="今天16:00或明天16:00"),
                       dict(quote="今天16:00:20取样书"), dict(time_quote="15:30"),
                       dict(quote="今天16:00去取样书，16:00开会"), dict(quote="可能今天16:00去取样书"),
                       dict(quote="今天25:00取样书", content="今天25:00取样书", time_quote="25:00")):
            item = dict(data, **change)
            self.assertIs(anchor(item, self.received), item)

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

    def test_independent_dates_in_one_message_and_moved_day(self):
        monday = int(datetime(2026, 12, 21, 19).timestamp() * 1000)
        for source, literal, content, expected in (
            ("今天好烦，明天去写生。", "明天", "我明天去写生", "2026-12-22"),
            ("周五去看展，下周一读书。", "周五", "我周五看展", "2026-12-25"),
            ("周五去看展，下周一读书。", "下周一", "我下周一读书", "2026-12-28"),
            ("周五的展改到本周日。", "本周日", "周五的展改到本周日", "2026-12-27"),
            ("明天去写生改到下周三下午。", "下周三下午", "下周三下午去写生", "2026-12-30"),
        ):
            with self.subTest(literal=literal):
                data = dict(self.plan, quote=source, content=content, time_quote=literal)
                plan = anchor(data, monday)
                self.assertEqual(schedule(plan, monday), expected)
                self.assertIn(expected, chat_memory(dict(plan, plan_day=expected), monday)["content"])
        for source, literal in (("下周五再去", "周五"), ("明天或后天再去", "明天"),
                                ("明天到后天", "后天"), ("可能明天去", "明天")):
            data = dict(self.plan, quote=source, time_quote=literal)
            self.assertIs(anchor(data, monday), data)

    def test_move_labels_only_the_destination_not_a_suffix_of_the_previous_day(self):
        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        wednesday = int(datetime(2026, 12, 23, 9).timestamp() * 1000)
        for source, summary, previous, target, span, label, day in (
            ("刚通知，从下周五提前到周五了", "脱口秀从下周五提前到周五", "下周五", "周五", "从下周五提前到周五",
             "脱口秀从下周五提前到后天（2026-12-25 周五）", "2026-12-25"),
            ("陶艺从下周五提前到周五", "陶艺从下周五提前到了本周五", "下周五", "周五", "下周五提前到周五",
             "陶艺从下周五提前到了后天（2026-12-25 周五）", "2026-12-25"),
            ("录音从大后天改到后天，明天备好东西", "录音时间从大后天改到了后天", "大后天", "后天", "从大后天改到后天",
             "录音时间从大后天改到了今天（2026-12-23 周三）", "2026-12-23"),
        ):
            for literal in (target, previous, span):
                with self.subTest(literal=literal):
                    data = dict(self.plan, quote=source, content=summary, time_quote=literal)
                    plan = anchor(data, monday)
                    self.assertEqual(schedule(plan, monday), day)
                    self.assertEqual(plan["time_quote"], target)
                    self.assertEqual(chat_memory(dict(plan, plan_day=day), wednesday)["content"], label)
                    self.assertEqual(plan["content"], summary)

    def test_summary_may_repeat_only_the_destination(self):
        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        data = dict(self.plan, quote="音乐节从下周五提前到周五了", time_quote="从下周五提前到周五")
        for extra, expected in (("周五", "2026-12-25"), ("本周五", "2026-12-25"),
                                ("下周五", None), ("周三", None)):
            plan = anchor(dict(data, content=f"我{extra}去音乐节，通知说从下周五提前到了周五"), monday)
            self.assertEqual(schedule(plan, monday), expected)

    def test_cross_day_repeat_never_leaves_a_second_stale_destination(self):
        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        data = dict(self.plan, quote="录音从大后天改到后天", time_quote="大后天改到后天",
                    content="我后天要录音，时间从大后天改到后天。")
        plan = anchor(data, monday)
        day = schedule(plan, monday)
        self.assertEqual(day, "2026-12-23")
        rendered = chat_memory(dict(plan, plan_day=day), plan["valid_at"])
        self.assertEqual(rendered["content"], "我今天（2026-12-23 周三）要录音，时间从大后天改到今天（2026-12-23 周三）。")
        self.assertEqual(plan["content"], data["content"])

    def test_no_anchor_from_suffix_in_summary(self):
        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        data = dict(self.plan, quote="周五去写生", content="下周五去写生")
        del data["time_quote"]
        self.assertIs(anchor(data, monday), data)
        move = dict(data, quote="下周五提前到周五", time_quote="周五")
        self.assertIs(anchor(move, monday), move)

    def test_no_repair_without_matching_dates_and_direction(self):
        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        source = "排练从下周五提前到周五"
        for quote, content in (
            ("可能" + source, source), (source, "排练从周五改到下周五"),
            (source, "排练还是下周五"), (source + "或者周六", source),
            (source, "排练从下周五提前到明天"), ("排练从下周五到周五", source),
        ):
            data = dict(self.plan, quote=quote, content=content, time_quote="下周五")
            self.assertIs(anchor(data, monday), data)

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

    def test_dated_move_allows_split_summary_only_in_the_same_direction(self):
        from aetheria_m0.plan_calendar import move_days
        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        data = dict(self.plan, quote="取件从下周六改到本周日，还是中午去。",
                    time_quote="本周日", content="原定下周六取件，改到本周日中午。")
        self.assertEqual([word for word, _ in move_days(data, monday)], ["下周六", "本周日"])
        for text in ("原定本周日取件，改到下周六", "原定下周六取件，可能改到本周日",
                     "下周六和本周日都取件", "下周六取件，改到本周日或者周一"):
            self.assertIsNone(move_days(dict(data, content=text), monday))

    def test_corroborated_two_week_destination_keeps_both_clocks(self):
        from aetheria_m0.plan_calendar import move_days
        text = "取件改期了，从下周二下午三点改到下下周三下午四点，地点照旧。"
        data = dict(self.plan, quote=text, content="我" + text, time_quote="下下周三")
        clock = int(datetime(2026, 12, 29, 11).timestamp()*1000)
        dates = move_days(data, clock)
        self.assertEqual([t.date().isoformat() for _, t in dates], ["2027-01-05", "2027-01-13"])
        plan = anchor(data, clock)
        self.assertEqual(schedule(plan, clock), "2027-01-13")
        for bad in (dict(time_quote="下周三"), dict(content=text.replace("三点", "两点")),
                    dict(content=text.replace("下下", "下")), dict(quote=text.replace("从", "可能从")),
                    dict(content=text + "或者周日"), dict(quote=text.replace("下下", "下下下"))):
            self.assertIsNone(move_days(dict(data, **bad), clock))
