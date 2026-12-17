import asyncio
from dataclasses import replace
import threading
import time
import unittest
from unittest.mock import patch

from aetheria_m0 import hybrid_recall as hr
from aetheria_m0.identity import now_ms
from aetheria_m0.local_intent import Candidate
from aetheria_m0.schema_v2 import Decision
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import setup, seed, ROUTE, RECIPIENT, LiveMemoryContextRequest
from m0.tests.test_memory import scopes_card


class Hybrid(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.db = self.store.db
        self.scope = setup(self.store)
        other = scopes_card(self.store, self.scope.character_id)
        self.request = LiveMemoryContextRequest(other, "蓝伞", RECIPIENT, ROUTE)
        self.store.cognitive.assisted_binding = lambda *args, **kw: ("binding",)
        self.access = hr.authority(self.store, self.request)
        self.mem = self.store.memory

    def make(self, i, text, parents=(), **fields):
        payload = dict(
            kind="event",
            speaker="owner",
            evidence_id="source",
            quote=text,
            content=text,
            modality="asserted",
            actor="owner",
            action=text,
            phase="completed",
        )
        payload.update(fields)
        with self.db:
            return seed(
                self.store, self.scope, i, text, payload=payload, parents=[(m, 1, "context") for m in parents]
            )

    def ready(self, *ids):
        entries = []
        for mid in ids:
            item, proof, names, anchor, *_ = hr.admit(self.db, self.access, (mid, 1), now_ms(), [])
            entries.append(hr.Entry(item, bytes.fromhex(proof), names, anchor))
        index = hr.Index(
            hr.authority(self.store, self.request), 0, hr.END, (), len(entries), frozenset(), False
        )
        return hr.Prepared(
            index,
            hr.Ranking((), (), (), (), tuple(entries)),
            self.request.user_input,
            Decision(),
            time.monotonic() + 1,
        )

    def render(self, r):
        return self.store.cognitive.build_live_memory(self.request, schema_query=Decision(), prepared=r)

    def test_per_item_and_deadline(self):
        until = now_ms() + 90000
        a = self.make(
            1,
            "约定",
            kind="open_loop",
            holder="owner",
            loop_kind="owner_plan",
            commitment="约定",
            state="open",
            due_until=until,
        )
        b = self.make(2, "天气", (a,), invalid_at=until + 100)
        c = self.make(3, "蓝伞", (b,))
        d = self.make(4, "出发", invalid_at=until + 200)
        e = self.make(5, "红伞", (d,))
        snap = self.render(self.ready(c, e))
        refs = snap.manifest["included_refs"]["memory"]
        self.assertEqual(snap.manifest["expires_at"], until)
        self.assertEqual([r["valid_until"] for r in refs], [until, until + 200])
        self.assertEqual([{s["memory_id"] for s in r["progress_sources"]} for r in refs], [{a, b}, {d}])
        self.assertFalse(any(r.get("progress") for r in refs))
        self.assertEqual(snap.document["memory"], [dict(type="summary", content=t) for t in ("蓝伞", "红伞")])

        def check():
            return self.store.cognitive.check(self.request.scope, snap.manifest, RECIPIENT).allows()

        self.assertTrue(check())
        with patch.object(self.store.cognitive, "clock", lambda: until):
            self.assertFalse(check())
        with self.db:
            self.db.execute("UPDATE assisted_recall SET receipt='rotated' WHERE memory_id=?", (a,))
        self.assertFalse(check())

    def test_pre_gate_and_stale(self):
        a = self.make(1, "蓝伞")
        b = self.make(2, "子记录", (a,))
        prepared = self.ready(b)
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (a,))
        self.assertFalse(self.render(prepared).document.get("memory"))
        for k in (a, b):
            with self.assertRaises(hr.Rejected):
                hr.admit(self.db, self.access, (k, 1), now_ms(), [])
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=1,recipient='other'")
        with self.assertRaises(hr.Rejected):
            self.ready(a)
        for req in (
            replace(self.request, user_input="只聊一次"),
            replace(self.request, route={}),
            replace(self.request, recipient=replace(RECIPIENT, model="other")),
        ):
            with self.assertRaises(hr.Rejected):
                hr.authority(self.store, req)

    def test_partial_duplicate_nonfinite(self):
        pool = (Candidate("x", 1, "a"), Candidate("y", 1, "b"))
        for result in ([], [("x", 1, 1.0)], [("x", 1, 1.0)] * 2, [("z", 1, 1.0)], [("x", 1, float("nan"))]):
            with self.assertRaises(ValueError):
                hr.complete_scores("a", pool, lambda *_: result)

    async def test_timeout_and_drop(self):
        self.make(1, "蓝伞")
        engine = hr.Recall("missing")
        self.addCleanup(engine.close)
        event = threading.Event()

        def wait(items, cancelled):
            self.assertEqual(items[0].content, "蓝伞")
            event.wait(2)

        engine.worker.encoder = object()
        engine.worker.encode = wait
        start = time.monotonic()
        try:
            result = await engine.prepare(self.store, self.request, Decision())
            self.assertIsNone(result)
            self.assertLess(time.monotonic() - start, 0.24)
            self.assertFalse(self.db.in_transaction)
            engine.invalidate()
        finally:
            event.set()
        await asyncio.sleep(0.01)
        self.assertIsNone(engine.index)

    def test_fail_closed_on_permission_time_generation_and_tombstone(self):
        mid = self.make(1, "蓝伞")
        ready = self.ready(mid)
        with self.db:
            self.db.execute(
                "UPDATE conversations SET context_generation=context_generation+1 WHERE id=?",
                (self.scope.conversation_id,),
            )
        with self.assertRaises(hr.Rejected):
            self.ready(mid)
        self.assertFalse(self.render(ready).document.get("memory"))
        with self.db:
            self.db.execute("UPDATE conversations SET context_generation=1")
        self.mem.review(self.scope.character_id, mid, "forget-key", dict(action="forget", expected_version=1))
        with self.assertRaises(hr.Rejected):
            self.ready(mid)

    def test_partial_index_and_same_name(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        from types import SimpleNamespace

        v = np.eye(1, 512, dtype=np.float32)
        encoder = SimpleNamespace(embed=lambda *_a, **kw: v[0])
        one = hr.Entry(Candidate("one", 1, "小余借了蓝伞。"), b"", ("小余",), "蓝伞")
        index = hr.Index(self.access, 0, hr.END, ((0, (one,), v),), 1, frozenset(), False)

        def rank(i):
            return hr.rank(i, "小余的蓝伞", (), encoder).selected

        self.assertEqual(rank(index), (one,))
        self.assertFalse(rank(replace(index, conflicts=frozenset({"小余"}))))
        self.assertFalse(rank(replace(index, incomplete_identity=True)))
        with self.assertRaises(ValueError):
            rank(replace(index, count=2))
        with self.assertRaises(ValueError):
            rank(replace(index, pages=((1, (one,), v),)))
        with patch.object(hr, "rank_admitted", return_value=()):
            with self.assertRaises(ValueError):
                rank(index)
        self.assertFalse(hr.rank(index, "小余的蓝伞和红伞", ("蓝伞", "红伞"), encoder).selected)

    async def test_encoder_receives_only_authorized_items(self):
        self.make(1, "许可项")
        parent = self.make(2, "拒绝项")
        self.make(3, "无父许可", (parent,))
        self.make(4, "已到期", invalid_at=now_ms() - 1)
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (parent,))
        engine = hr.Recall("missing")
        self.addCleanup(engine.close)
        sent = []

        def capture(rows, cancelled):
            sent.extend(r.content for r in rows)
            raise FileNotFoundError()

        engine.worker.encode = capture
        self.assertIsNone(await engine.prepare(self.store, self.request, Decision()))
        with self.assertRaises(FileNotFoundError):
            await engine.building
        self.assertEqual(sent, ["许可项"])

    def test_corroboration_uses_whole_reviewed_field_only(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        from types import SimpleNamespace

        inputs = []

        def embed(text, query=False):
            inputs.append((text, query))
            return np.eye(1, 512, k=int(text == "other"), dtype=np.float32)[0]

        encoder = SimpleNamespace(embed=embed)
        x = hr.Entry(Candidate("x", 1, "subject report"), b"", (), "subject")
        y = hr.Entry(Candidate("y", 1, "other report"), b"", (), "other")
        matrix = np.eye(2, 512, dtype=np.float32)
        index = hr.Index(self.access, 0, hr.END, ((0, (x, y), matrix),), 2, frozenset(), False)
        result = hr.rank(index, "paraphrase", (), encoder)
        self.assertEqual(result.selected, (x,))
        self.assertEqual(inputs, [("paraphrase", True), ("subject", False), ("other", False)])
        missing = replace(index, pages=((0, (replace(x, anchor=None), y), matrix),))
        self.assertFalse(hr.rank(missing, "paraphrase", (), encoder).selected)

        single = replace(index, pages=((0, (x, replace(y, anchor=None)), matrix),))
        self.assertEqual(hr.rank(single, "paraphrase", (), encoder).selected, (x,))
        for first, second in ((.47, .1), (.70, .9), (.70, .69), (.70, float("nan"))):
            scores = {"subject": first, "other": second, "paraphrase": 1}
            enc = SimpleNamespace(embed=lambda t, **kw: matrix[0] * scores[t])
            if second != second:
                with self.assertRaises(ValueError):
                    hr.rank(index, "paraphrase", (), enc)
            else:
                self.assertFalse(hr.rank(index, "paraphrase", (), enc).selected)

    async def test_cold_literal_complete_snapshot_without_encoder(self):
        engine = hr.Recall("missing")
        self.addCleanup(engine.close)
        decision = Decision(recall=("蓝伞",), lookup="object")
        mid = self.make(1, "蓝伞在门口")
        with patch.object(engine.worker, "encode", side_effect=AssertionError):
            ready = await engine.prepare(self.store, self.request, decision)
            self.assertEqual(ready.ranking.selected[0].item.memory_id, mid)
            self.assertIsNone(engine.index)
            self.assertTrue(ready.project(self.store, self.request, decision, now_ms()))
            with self.db:
                self.db.execute("UPDATE assisted_recall SET enabled=0")
            self.assertFalse(ready.project(self.store, self.request, decision, now_ms()))
            self.assertIsNone(await engine.prepare(self.store, self.request, decision))
            with self.db:
                self.db.execute("UPDATE assisted_recall SET enabled=1")
            for i in range(hr.PAGE):
                self.make(10+i, str(i))
            self.make(100, "蓝伞在窗边")
            ambiguous = await engine.prepare(self.store, self.request, decision)
            self.assertFalse(ambiguous.ranking.selected)
            with patch.object(hr, "DEADLINE", 0):
                self.assertIsNone(await engine.prepare(self.store, self.request, decision))

    def test_unanchored_requires_order_and_a_clear_dense_winner(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        from types import SimpleNamespace

        query = "which book won"
        old = hr.Entry(Candidate("a", 1, "which book won the prize"), b"", (), None)
        rival = hr.Entry(Candidate("b", 1, "an unrelated record"), b"", (), None)
        vec = np.eye(1, 512, dtype=np.float32)[0]
        encoder = SimpleNamespace(embed=lambda *args, **kw: vec)

        def rank(body, score, other):
            matrix = np.stack([vec * score, vec * other])
            first = replace(old, item=replace(old.item, content=body))
            index = hr.Index(self.access, 0, hr.END, ((0, (first, rival), matrix),), 2, frozenset(), False)
            return hr.rank(index, query, (), encoder).selected

        self.assertEqual(rank(old.item.content, 0.84, 0.5), (old,))
        self.assertFalse(rank(old.item.content, 0.84, 0.83))
        self.assertFalse(rank(old.item.content, 0.60, 0.1))
        self.assertFalse(rank("won book which the prize", 0.96, 0.1))
        self.assertFalse(rank("which book wins", 0.98, 0.1))

    def test_page_matches_exact_graph_and_batches_reads(self):
        ids = [self.make(i, str(i)) for i in range(1, hr.PAGE + 1)]
        child = self.make(100, "child", (ids[-1],))
        access = hr.authority(self.store, self.request)
        now = now_ms()
        page = self.db.execute(hr.PAGE_KEYS, (*access.scope[:2], "", hr.PAGE)).fetchall()
        queries = []
        self.db.set_trace_callback(queries.append)
        try:
            accepted = list(hr.admit_page(self.db, access, page, now, []))
        finally:
            self.db.set_trace_callback(None)
        self.assertEqual(len(queries), 2)
        self.assertEqual(accepted, [hr.admit(self.db, access, (mid, 1), now, []) for mid in ids])
        last = self.db.execute(hr.PAGE_KEYS, (*access.scope[:2], ids[-1], hr.PAGE)).fetchall()
        self.assertEqual(list(hr.admit_page(self.db, access, last, now, [])),
                         [hr.admit(self.db, access, (child, 1), now, [])])
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (ids[-1],))
        self.assertFalse(hr.Recall.unchanged(self.store, access))
        with patch.object(hr, "bodies", wraps=hr.bodies) as fetch:
            self.assertEqual(list(hr.admit_page(self.db, access, last, now, [])), [])
            self.assertEqual(fetch.call_args.args[-1], {})

    async def test_epoch_rejects_a_pending_build_even_after_grant_restored(self):
        self.make(1, "authorized")
        engine = hr.Recall("missing")
        self.addCleanup(engine.close)
        started, release = threading.Event(), threading.Event()

        def hold(*_):
            started.set()
            release.wait(2)

        engine.worker.encode = hold
        self.assertIsNone(await engine.prepare(self.store, self.request, Decision()))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 1))
            with self.db:
                self.db.execute("UPDATE assisted_recall SET enabled=0")
                self.db.execute("UPDATE assisted_recall SET enabled=1")
        finally:
            release.set()
        with self.assertRaisesRegex(hr.Rejected, "stale_generation"):
            await engine.building
        self.assertIsNone(engine.index)
