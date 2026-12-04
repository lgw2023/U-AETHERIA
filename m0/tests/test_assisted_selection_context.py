"""Check what the manual extraction preview receives from an actual owner turn."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class AssistedSelectionContextTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        route = configure(root, SimpleNamespace(server_port=8111))
        self.enterContext(patch.dict(os.environ, {route["credential_ref"]: "synthetic"}))
        self.store = Store(root / "core.sqlite")
        self.addCleanup(self.store.close)
        self.core = Core(SimpleNamespace(adapter="live", state=root), self.store)
        self.core.runtime_state = "ready"
        _, self.scope = new_conversation(self.store)

        connect = self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("preview connected")))
        self.addCleanup(connect.assert_not_called)

    def preview(self, message, start, end):
        event = source(self.store, self.scope, new_id(), message)
        fields = dict(self.scope._asdict(), source_event_id=event, start=start, end=end,
                      renderer_pid=os.getpid(), request_key=new_id())
        return self.core.assisted.command(self.scope, "assisted_preview", fields, valid_id)

    def check_selection(self, message, start, end, selected, topic):
        self.assertEqual(message[start:end], selected)
        if topic is None:
            with self.assertRaisesRegex(Rejected, "ineligible_selection"):
                self.preview(message, start, end)
        else:
            plan = self.preview(message, start, end)
            self.assertEqual(plan["text"], selected)
            self.assertFalse(plan["authorized"])
            value = selected.removesuffix("。")
            response = dict(kind="fact", topic=topic, quote=selected, value=value, qualifiers=[])
            claim, _ = self.core.assisted.parse_result(json.dumps(response, ensure_ascii=False), plan)
            self.assertEqual((claim.subject_kind, claim.topic, claim.content), ("owner", topic, value))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0], 0)

    def test_native_selection_ranges(self):
        cases = Path(__file__).with_name("fixtures") / "manual_selection_mac.json"
        for case in json.loads(cases.read_bytes()):
            with self.subTest(case=case):
                self.assertEqual(case["expected"], "allow" if case.get("topic") else "reject")
                self.check_selection(case["source"], case["start"], case["end"], case["selection"], case.get("topic"))

    def test_adjacent_source_context(self):
        # Cross the same boundaries with both routine wordings and other memory topics.
        facts = (("我每天会去阳台给花浇水", "schedule.routine"), ("我晚上会去阳台给花浇水", "schedule.routine"),
                 ("我喜欢喝红茶", "preference.drink"), ("点粥时我爱加一把花生碎", "preference.food"))
        for fact, topic in facts:
            cases = (
                ("以下都是虚构例句。", "。", None),
                ("只是举个例子。", "。", None),
                ("小周说：\n", "。", None),
                ("小周说：\r\n", "。", None),
                ("小周说：\n我爱拍照，", "。", None),
                ("同事的原话如下：\n", "。", None),
                ("我爱拍照的时候，", "。", None),
                ("下雨时\n", "。", None),
                ("下雨时，\n我爱拍照，", "。", None),
                ("仅限周末，我爱拍照，", "。", None),
                ("以下都是虚构例句。\n我爱拍照，", "。", None),
                ("以下是一个虚构例句：\n我爱拍照，", "。", None),
                ("我喜欢举例说明，", "。", None),
                ("", "\n但只限周末。", None),
                ("", "\r\n但只限周末。", None),
                ("", "，\n但只限周末。", None),
                ("", "。\n但只限周末。", None),
                ("我爱拍照，", "。", topic),
                ("", "，我爱拍照。", topic),
                ("下雨了。", "。", topic),
                ("我喜欢散步，我喜欢喝红茶，", "。", topic),
                ("回复太长时，我倾向于先看摘要，", "。", topic),
                ("", "，回复太长时，我倾向于先看摘要。", topic),
                ("", "。\n不过我也爱拍照。", topic),
            )
            for prefix, suffix, expected in cases:
                message = prefix + fact + suffix
                with self.subTest(message=message, expected=expected):
                    self.check_selection(message, len(prefix), len(prefix) + len(fact), fact, expected)

            for suffix, expected in (("\n但只限周末。", None), ("\n不过我也爱拍照。", topic)):
                selected = fact + "。"
                with self.subTest(selected=selected, suffix=suffix):
                    self.check_selection(selected + suffix, 0, len(selected), selected, expected)

    def test_unregistered_neighbour_cannot_hide_a_later_qualification(self):
        for fact in ("我每天会去阳台给花浇水", "我晚上会去阳台给花浇水", "我喜欢喝红茶", "点粥时我爱加一把花生碎"):
            for prefix, suffix in (
                ("", "，我爱拍照；但以上两件事都只限周末。"),
                ("我爱拍照，", "。以上两句话是小周的原话。"),
            ):
                with self.subTest(fact=fact, prefix=prefix, suffix=suffix):
                    self.check_selection(prefix + fact + suffix, len(prefix), len(prefix) + len(fact), fact, None)
