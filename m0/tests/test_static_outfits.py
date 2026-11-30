import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from aetheria_m0.identity import Rejected
from aetheria_m0.outfits import LEASE, PROFILE, Outfits, package
from aetheria_m0.store import VERSION, Store


class OutfitStateTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.character = self.store.identity.create({"display_name": "栖光"})["character_id"]
        self.core = Outfits(self.store, "epoch-1")
        self.lease = self.open()

    def open(self):
        r = self.core.command(dict(method="outfit_open", character_id=self.character, profile_id=PROFILE))
        return {k: r[k] for k in LEASE}

    def begin(self, outfit):
        return self.core.command(dict(method="outfit_begin", **self.lease, **package(outfit)))["ticket"]

    def frame(self, ticket):
        return self.core.command(dict(method="outfit_frame", **ticket))["active"]

    def test_replacement_cancel_retirement_and_replay(self):
        a = self.begin("base")
        self.assertIsNone(self.core.active(self.character))
        active = self.frame(a)
        self.assertEqual(active, self.frame(a))
        b = self.begin("work")
        c = self.begin("base")
        self.assertGreater(c["binding_generation"], b["binding_generation"])
        for late in (a, b):
            with self.assertRaisesRegex(Rejected, "stale_binding"):
                self.frame(late)
        self.core.command(dict(method="outfit_cancel", **c))
        with self.assertRaises(Rejected):
            self.frame(c)
        d = self.begin("work")
        self.core.command(dict(method="outfit_retire", **self.lease))
        with self.assertRaises(Rejected):
            self.frame(d)
        self.assertEqual(self.core.active(self.character), active)

    def test_default_return_observation_and_lost_reply(self):
        def watch(selection=None):
            return self.core.command(dict(method="outfit_watch", character_id=self.character,
                                          profile_id=PROFILE, lease=self.lease["lease"], selection_id=selection))
        previous = self.frame(self.begin("work"))
        ticket = self.begin("default")
        self.assertEqual(watch()["active"], previous)
        self.assertNotIn("active", watch(previous["ticket"]["selection_id"]))
        returned = self.frame(ticket)
        self.assertEqual(returned, self.frame(ticket))
        self.assertEqual(watch()["active"], returned)
        self.assertNotIn("active", watch(ticket["selection_id"]))
        newer = self.begin("base")
        with self.assertRaises(Rejected):
            self.frame(ticket)
        self.open()
        self.assertFalse(watch(ticket["selection_id"])["owned"])
        with self.assertRaises(Rejected):
            self.frame(newer)
        self.assertEqual(watch()["active"], returned)

    def test_all_receipt_fields_and_character_ownership(self):
        other = self.store.identity.create({"display_name": "栖光"})["character_id"]
        t = self.begin("base")
        for key in t:
            with self.subTest(key=key), self.assertRaises(Rejected):
                self.frame({**t, key: other if key == "character_id" else "mismatch"})
        for generation in (True, 1.0):
            with self.assertRaises(Rejected):
                self.frame({**t, "binding_generation": generation})
        self.assertIsNone(self.core.active(self.character))
        self.frame(t)

    def test_upgrade_restart_and_unrelated_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "core.sqlite"
            with patch("aetheria_m0.store.VERSION", 12), closing(Store(path)) as old:
                char = old.identity.create({"display_name": "栖光"})
            with closing(Store(path)) as db:
                self.assertEqual(db.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
                def unrelated():
                    return [line for line in db.db.iterdump() if "pet_outfits" not in line]
                before = unrelated()
                self.core = Outfits(db, "old")
                self.character = char["character_id"]
                self.lease = self.open()
                active = self.frame(self.begin("work"))
                unfinished = self.begin("base")
                self.assertEqual(unrelated(), before)
            with closing(Store(path)) as db:
                self.core = Outfits(db, "new")
                self.lease = self.open()
                with self.assertRaises(Rejected):
                    self.frame(unfinished)
                self.assertEqual(self.core.active(self.character), active)
                self.assertGreater(self.begin("base")["binding_generation"], unfinished["binding_generation"])
