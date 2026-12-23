"""v27 upgrade, rollback, provenance and local-only policy contracts."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0 import batch_protocol
from aetheria_m0.batch_match import compare
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import setup, seed
from m0.tests.test_memory_v26_migration import ledger, version


class Upgrade(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("aetheria_m0.store.VERSION", 28))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "core.sqlite"
        self.backup = self.path.with_suffix(".backup")
        with patch("aetheria_m0.store.VERSION", 27), closing(Store(self.path)) as old:
            self.scope = setup(old)
            with old.db:
                self.mid = seed(old, self.scope, 1, "测试旧版本")
                gone = seed(old, self.scope, 2, "旧屏蔽")
            old.memory.review(self.scope.character_id, gone, new_id(), dict(action="forget", expected_version=1))
            self.before = ledger(old.db)
            self.sources = sorted(tuple(row) for row in old.db.execute("SELECT * FROM candidate_sources"))
            with closing(sqlite3.connect(self.backup)) as dst:
                old.db.backup(dst)

    def test_upgrade_idempotent_restore_and_stale_snapshot(self):
        for _ in range(2):
            with closing(Store(self.path)) as current:
                db = current.db
                self.assertEqual(version(db), 28)
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                snapshot = ledger(db)
                for name in ("memory_batches", "memory_inbox", "memory_batch_items"):
                    self.assertEqual(snapshot.pop(name), [])
                self.assertEqual(snapshot, self.before)
                self.assertEqual(
                    sorted(tuple(row) for row in db.execute("SELECT * FROM candidate_sources")), self.sources
                )
        with patch("aetheria_m0.store.VERSION", 27), self.assertRaisesRegex(Rejected, "unsupported_version"):
            Store(self.path)
        with closing(Store(self.path)) as current:
            current.memory.review(
                self.scope.character_id, self.mid, new_id(), dict(action="forget", expected_version=1)
            )
        with closing(Store(self.path)) as current:
            self.assertEqual(current.db.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0], 2)
        shutil.copyfile(self.backup, self.path)
        with self.assertRaisesRegex(Rejected, "stale_memory_backup"):
            Store(self.path)

    def test_interrupted_migration_preserves_v27(self):
        original = Path.read_text

        def broken(p):
            return original(p) + "\nINSERT INTO missing VALUES(1);"

        with patch.object(Path, "read_text", broken), self.assertRaises(sqlite3.OperationalError):
            Store(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(version(db), 27)
            self.assertEqual(ledger(db), self.before)
            self.assertEqual(
                sorted(tuple(row) for row in db.execute("SELECT * FROM candidate_sources")), self.sources
            )
        with patch("aetheria_m0.store.VERSION", 27), closing(Store(self.backup)) as old:
            self.assertEqual(ledger(old.db), self.before)


class Contract(unittest.TestCase):
    def test_bad_sibling_does_not_erase_valid_proposal(self):
        text = "好累哦，我平时就爱来点冰美式，明天还约了去看海。"
        item = dict(
            source=1,
            actor="owner",
            content="我偏爱冰美式。",
            stance="like",
            phase="in_progress",
            action="偏爱",
            object="冰美式",
        )

        def parse(items):
            return batch_protocol.parse(
                json.dumps(dict(schema=batch_protocol.SCHEMA, items=items)), [dict(content=text)]
            )

        self.assertEqual(parse([]), [])
        with self.assertRaises(Rejected):
            parse([item] * 13)
        self.assertEqual(len(parse([item] * 12)), 12)
        self.assertEqual([p[0] for p in parse([item]*5+[dict(item, actor=3)]+[item]*4)], [1,2,3,4,5,7,8,9,10])
        raw = json.dumps(dict(schema=batch_protocol.SCHEMA, items=[item]*9))
        raw = raw.replace('"source": 1', '"source": 2,"source": 1', 1)
        self.assertEqual([p[0] for p in batch_protocol.parse(raw, [dict(content=text)])], list(range(2,10)))
        with self.assertRaises(Rejected):
            parse([dict(item, source=True), dict(item, source=2), dict(item, start=2)])
        (proposal,) = parse([dict(item, source=0), item, dict(item, actor="character")])
        self.assertEqual(proposal[2]["quote"], text)
        self.assertEqual(proposal[2]["content"], item["content"])
        matches = compare([proposal, (3, *proposal[1:])], [], None)
        self.assertEqual(matches, [("candidate", None, None), ("duplicate", None, 2)])

    def test_repeated_mention_still_requires_one_alias_per_person(self):
        text = "阿遥是我同桌，阿遥喜欢骑行。"
        actor = dict(mention="阿遥", external_id="p1")
        habit = dict(source=1, stance="like", actor=actor, basis="third_party",
                     content="阿遥喜欢骑行", phase="in_progress", action="喜欢", object="骑行")
        relation = {"source": 1, "stance": "relation", "basis": "third_party",
                    "from": actor, "to": "owner", "content": "阿遥是我同桌",
                    "relation": "同桌", "direction": "mutual", "state": "confirmed"}

        def parse(*items):
            return batch_protocol.parse(json.dumps(dict(schema=batch_protocol.SCHEMA, items=items)),
                                        [dict(content=text)])

        self.assertEqual([r[2]["kind"] for r in parse(habit, relation)], ["event", "relation"])
        copied = dict(habit, actor=dict(actor, external_id=actor["mention"]))
        self.assertEqual(parse(copied)[0][2]["actor"]["external_id"], "p1")
        with self.assertRaises(Rejected):
            parse(dict(habit, actor=dict(actor, external_id="database_key")))
        with self.assertRaises(Rejected):
            parse(dict(habit, actor=dict(actor, mention="小遥")))
        with self.assertRaises(Rejected):
            parse(dict(relation, to=dict(actor, external_id="p2")))

    def test_model_cannot_launder_a_condition_or_request_into_a_preference(self):
        from aetheria_m0.memory_policy import explicit

        def accepts(quote, content, obj):
            return explicit(dict(quote=quote, content=content, object=obj, phase="in_progress",
                                 modality="asserted", actor="owner", kind="event"), "explicit")

        quote = "下雨天习惯听黑胶，周末要是放晴才去看帆船。"
        self.assertTrue(accepts(quote, "我下雨天听黑胶", "黑胶"))
        self.assertFalse(accepts(quote, "我周末去看帆船", "帆船"))
        self.assertFalse(accepts("给我讲个海盗故事呗？我困死了", "我喜欢听海盗故事", "海盗故事"))
        self.assertTrue(accepts("我平时爱听海盗故事。给我讲个笑话？", "我爱听海盗故事", "海盗故事"))
        self.assertFalse(accepts("破例买奶茶解气，我平时喝白茶", "我喜欢奶茶", "奶茶"))
        self.assertTrue(accepts("破例买奶茶解气，我平时喝白茶", "我平时喝白茶", "白茶"))

    def test_one_update_for_repeated_day_of_same_rescheduled_plan(self):
        from datetime import datetime
        from aetheria_m0.batch_match import merge_reschedules

        move = dict(kind="event", modality="planned", phase="planned", actor="owner", object="篆刻课",
                    time_quote="本周日", quote="篆刻课改到本周日，周日一整天泡在那儿", content="我的篆刻课改到本周日")
        echo = dict(move, time_quote="周日", content="周日一整天参加篆刻课")
        messages = [dict(received_at=int(datetime(2026, 12, 21).timestamp()*1000))] * 2
        hit = ("conflict", ("plan", 1), None)
        def merge(data, source=1, second=hit):
            proposals = [(1, source, data, "event", None), (2, 1, move, "event", None)]
            return merge_reschedules(messages, proposals, [hit, second])
        self.assertEqual(merge(echo), [("duplicate", ("plan", 1), 2), hit])
        for change in (dict(time_quote="下周日"), dict(condition="晚上"), dict(object="书法课"),
                       dict(phase="cancelled"), dict(time_quote="周日上午")):
            self.assertEqual(merge(dict(echo, **change)), [hit, hit])
        self.assertEqual(merge(dict(echo, quote="篆刻课改到本周日")), [hit, hit])
        self.assertEqual(merge(echo, source=2), [hit, hit])
        other = ("conflict", ("second", 2), None)
        self.assertEqual(merge(echo, second=other), [hit, other])

    def test_identity_and_qualifiers(self):
        data = dict(actor="owner", content="我喜欢咖啡", object="咖啡", action="喝", phase="in_progress")
        for other in (
            dict(data, actor={"mention": "朋友"}),
            dict(data, condition="周末"),
            dict(data, time_quote="去年"),
        ):
            matches = compare([(1, 1, data, "like", None)], [(("id", 1), None, other, "like")], None)
            self.assertEqual(matches, [("candidate", None, None)])

    def test_reschedule_requires_unique_existing_plan_and_real_change(self):
        old = dict(actor="owner", phase="planned", action="看", object="影展",
                   time_quote="周五", content="我周五去看影展")
        new = dict(old, time_quote="周日", content="我周五的影展改到周日", quote="周五影展改到周日")
        prior = [(("plan", 1), None, old, "event")]
        def match(data, rows=prior, replaces=None):
            return compare([(1, 1, data, "event", replaces)], rows, None)[0]
        self.assertEqual(match(new), ("conflict", ("plan", 1), None))
        self.assertEqual(match(new, replaces="周五影展")[0], "conflict")
        self.assertEqual(match(new, prior + [(("another", 1), None, old, "event")])[0], "ambiguous")
        self.assertEqual(match(dict(new, content="我周日也去看影展", quote="周日再去看影展"))[0], "candidate")
        self.assertEqual(match(dict(new, object="音乐会"))[0], "ambiguous")
        self.assertEqual(match(new, [(("old", 1), None, dict(old, phase="cancelled"), "event")])[0],
                         "ambiguous")

    def test_ticket_move_needs_exact_old_day_shared_activity_and_unique_target(self):
        from datetime import datetime
        from aetheria_m0.plan_calendar import anchor

        monday = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        old = anchor(dict(kind="event", phase="planned", modality="planned", actor="owner",
                          action="订", object="下周五的音乐节票", content="订好下周五的音乐节票",
                          quote="订好下周五的音乐节票", time_quote="下周五"), monday)
        move = dict(old, content="音乐节从下周五提前到周五", quote="音乐节从下周五提前到周五",
                    action="参加", object="音乐节")
        for key in ("valid_at", "precision", "time_zone"):
            del move[key]

        class Vector:
            def __init__(self, text):
                self.text = text

            def __matmul__(self, other):
                return 0.77 if self.text == move["content"] else 0.74

        def match(*versions):
            rows = [((str(i), 1), None, prior, "event") for i, prior in enumerate(versions)]
            return compare([(1, 2, move, "event", None)], rows, unittest.mock.Mock(embed=Vector),
                           [monday + 7 * 86400000, monday])[0]

        wrong_day = dict(old, valid_at=old["valid_at"] + 86400000)
        self.assertEqual(match(wrong_day, old), ("conflict", ("1", 1), None))
        # A different canonical label does not erase shared text evidence.
        move["object"] = "音乐盛会"
        ticket = dict(old, object="音乐节")
        self.assertEqual(match(ticket), ("conflict", ("0", 1), None))
        for rows in ((wrong_day,), (ticket, ticket), (dict(old, object="歌剧票"),),
                     (dict(ticket, precision="relative"),), (dict(ticket, object="周五"),)):
            self.assertEqual(match(*rows)[0], "ambiguous")

    def test_calendar_prefix_is_removed_only_for_corroborated_semantic_matching(self):
        from aetheria_m0.batch_match import same_activity

        old = dict(content="下周五有人来修烤箱", quote="下周五有人来修烤箱", object="下周五修烤箱")
        new = dict(content="烤箱维修从下周五提前到周五", object="烤箱维修", quote="修烤箱从下周五提前到周五啦")
        move = (("下周五", None), ("周五", None))
        similarity = unittest.mock.Mock(return_value=0.91)
        self.assertTrue(same_activity(new, old, move, similarity))
        similarity.assert_called_once_with("修烤箱", "烤箱维修")
        self.assertFalse(same_activity(dict(new, quote="送货从下周五提前到周五"), old, move, similarity))
        self.assertFalse(same_activity(new, old, move, lambda a, b: 0.6))
        self.assertEqual(old["object"], "下周五修烤箱")
        rephrased = dict(new, object="修烤箱时间", content="修烤箱的时间提前到周五")
        self.assertTrue(same_activity(rephrased, dict(old, object="烤箱维修"), move, similarity))
        self.assertFalse(same_activity(rephrased, dict(old, object="电视维修"), move, similarity))

    def test_only_one_compatible_plan_can_be_offered_for_cancellation(self):
        old = dict(actor="owner", phase="planned", object="古城", content="我打算去古城。")
        cancelled = dict(actor="owner", phase="cancelled", object="去古城的行程", content="我取消了去古城的行程。")

        class Score:
            def __init__(self, text):
                self.text = text

            def __matmul__(self, other):
                return 0.84 if self.text == cancelled["content"] else 0.77

        class Local:
            embed = Score

        item = [(1, 1, cancelled, "event", None)]
        rows = [(("a", 1), None, old, "event")]
        self.assertEqual(compare(item, rows, Local()), [("conflict", ("a", 1), None)])
        rows.append((("b", 1), None, old, "event"))
        self.assertEqual(compare(item, rows, Local()), [("ambiguous", None, None)])
        self.assertEqual(compare(item, rows, None), [("ambiguous", None, None)])
