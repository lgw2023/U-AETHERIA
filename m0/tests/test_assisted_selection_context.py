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

    def preview(self, message, selected):
        event = source(self.store, self.scope, new_id(), message)
        start = message.index(selected)
        fields = dict(self.scope._asdict(), source_event_id=event, start=start,
                      end=start + len(selected), renderer_pid=os.getpid(), request_key=new_id())
        return self.core.assisted.command(self.scope, "assisted_preview", fields, valid_id)

    def test_rejects_question_example_and_qualifier_crops(self):
        routine = "我晚上会去阳台给花浇水"
        food = "点粥时我爱加一把花生碎"
        cases = (
            (routine + "？", routine),
            (food + "?", food),
            ("以下是一个虚构例句：\n" + routine + "。", routine + "。"),
            ("以下都是虚构例句。" + routine + "。", routine + "。"),
            ("以下都是虚构例句。" + food + "。", food + "。"),
            ("只是举个例子。" + routine + "。", routine + "。"),
            ("小周说：\n" + routine + "。", routine + "。"),
            ("同事的原话如下：\n" + routine + "。", routine + "。"),
            ("下雨时，\n" + routine + "。", routine + "。"),
            ("只有周末，\n" + food + "。", food + "。"),
            (routine + "，\n但只限周末。", routine),
        )
        for message, selected in cases:
            with self.subTest(message=message), self.assertRaisesRegex(Rejected, "ineligible_selection"):
                self.preview(message, selected)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0], 0)

    def test_keeps_complete_facts_and_independent_neighbours(self):
        routine = "我每天会去阳台给花浇水。"
        cases = (
            (routine, routine, "schedule.routine"),
            ("我爱拍照，" + routine, routine, "schedule.routine"),
            ("下雨了。" + routine, routine, "schedule.routine"),
            ("点粥时，我爱加一把花生碎。", "点粥时，我爱加一把花生碎。", "preference.food"),
        )
        for message, selected, topic in cases:
            with self.subTest(message=message):
                plan = self.preview(message, selected)
                self.assertEqual(plan["text"], selected)
                self.assertFalse(plan["authorized"])
                value = selected.removesuffix("。")
                response = dict(kind="fact", topic=topic, quote=selected, value=value, qualifiers=[])
                claim, _ = self.core.assisted.parse_result(json.dumps(response, ensure_ascii=False), plan)
                self.assertEqual((claim.subject_kind, claim.topic, claim.content), ("owner", topic, value))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM extraction_attempts").fetchone()[0], 0)
