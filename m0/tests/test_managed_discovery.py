from contextlib import closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0 import discovery_credentials as cfg, full_message_claim, memory_api
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source
from spikes.avatar.local_app import discovery


def save(state, value, name):
    path = state / name
    path.write_text(json.dumps(value))
    path.chmod(0o600)


class ManagedDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = self.enterContext(closing(Store(self.root / "core.sqlite")))
        self.core = Core(SimpleNamespace(state=self.root, adapter="mock"), self.store)
        self.driver = self.core.continuous
        _, self.scope = new_conversation(self.store)
        self.owner = self.core.settings.scope
        self.key = "synthetic-managed"
        self.enterContext(patch.object(memory_api, "_scope", self.owner))
        self.enterContext(patch.object(memory_api, "_managed", None))
        self.enterContext(patch.dict(os.environ, {"huawei_dashscope": self.key, "OPENAI_API_KEY": "other-fixture"}, clear=True))
        self.cmd("mode", mode="local", revision=self.driver.revision(self.scope))

    def cmd(self, name, **fields):
        return self.driver.command(self.scope, "cognition_" + name, {**self.scope._asdict(), **fields}, valid_id)

    def review(self):
        return self.cmd("api_review", maximum=3, days=1)["review"]

    def confirm(self, review):
        return self.cmd("api_authorize", maximum=3, days=1, review=review)

    def stage(self, provider="dashscope", model=None, operation="save", previous=""):
        choice = discovery.selected(self.root, provider, model)
        return discovery.stage(self.root, choice, operation, previous, save)

    def handoff(self, row, key=None):
        return discovery.handoff(row, dict(state="ok", generation=row["generation"], key=key or self.key))

    def complete(self, row):
        row = discovery.finish(self.root, row, "save", "ok", save)
        memory_api.configure_handoff(self.owner, self.handoff(row))
        return row

    def test_pending_incomplete_mismatch_and_foreign_accounts_fail_closed(self):
        legacy = memory_api.binding(self.root)
        self.assertNotIn("managed_revision", legacy)
        self.assertEqual(legacy["provider"], "openai")
        pending = self.stage("openai")
        self.assertEqual(memory_api.status(self.root, self.owner)["credential_state"], "pending")
        with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
            memory_api.binding(self.root)
        row = self.complete(pending)
        managed = memory_api.binding(self.root)
        self.assertEqual(managed["messages_url"], "https://api.openai.com/v1/responses")
        self.assertEqual(memory_api.key_for(managed), self.key)
        for credential in (
            None,
            self.handoff({**row, "target": cfg.target(self.owner, "dashscope")}),
            self.handoff({**row, "target": cfg.target({**self.owner, "host_id": "elsewhere"}, "openai")}),
            self.handoff({**row, "generation": uuid4().hex}),
        ):
            memory_api.configure_handoff(self.owner, credential)
            with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
                memory_api.binding(self.root)
        self.assertIsNone(discovery.handoff(row, {"state":"denied"}))
        memory_api.configure_handoff(self.owner, self.handoff(row))
        (self.root / cfg.MANAGED).unlink()
        with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
            memory_api.binding(self.root)
        save(self.root, row, cfg.MANAGED)
        save(self.root, {"provider":"dashscope"}, cfg.CONFIG)
        with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
            memory_api.binding(self.root)

    def test_switch_invalidates_pending_sources_reviews_and_grants_with_same_key(self):
        self.confirm(self.review())
        legacy_preview = self.review()
        source(self.store, self.scope, uuid4().hex, "我晚上会去阳台给花浇水。")
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM cognition_opportunities WHERE status='pending'").fetchone()[0], 1)
        row = self.complete(self.stage())
        self.driver.refresh_binding()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "not_authorized")
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.confirm(legacy_preview)
        self.confirm(self.review())
        preview = self.review()
        same = self.stage(operation="configure", previous=row["generation"])
        self.assertEqual(same, row)
        self.driver.refresh_binding()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "authorized")
        with self.assertRaises(ValueError):
            self.stage(model="fixture-model", operation="configure", previous=row["generation"])
        changed = self.complete(self.stage())
        self.assertNotEqual(changed["generation"], row["generation"])
        memory_api.configure_handoff(self.owner, self.handoff(changed))
        self.driver.refresh_binding()
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.confirm(preview)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM cognition_opportunities WHERE status='pending'").fetchone()[0], 0)
        self.assertEqual(tuple(self.driver.usage(self.scope)), (0, 0))

    def test_managed_target_cannot_inherit_old_local_full_message_grant(self):
        with self.store.db:
            self.store.db.execute("INSERT INTO continuous_grants VALUES (?,?,?,?,?,0,?,0,1)",
                ("old", self.driver.current(self.scope)["id"], "legacy",
                 json.dumps({"purpose":full_message_claim.LEGACY_PURPOSE}), 4, 2**60))
        self.complete(self.stage())
        self.driver.refresh_binding()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertEqual(self.store.db.execute("SELECT id,enabled FROM continuous_grants").fetchone()[:], ("old", 0))

    def test_removal_and_recovery_do_not_activate_an_unconfirmed_generation(self):
        row = self.complete(self.stage())
        pending = self.stage(previous=row["generation"])
        unchanged = self.stage(operation="configure", previous=row["generation"])
        self.assertEqual((unchanged["state"], unchanged["generation"]), ("missing", ""))
        newest = self.stage()
        self.assertNotEqual(newest["revision"], pending["revision"])
        with self.assertRaises(ValueError):
            discovery.finish(self.root, pending, "save", "ok", save)
        recovered = self.stage(operation="configure", previous=newest["generation"])
        self.assertEqual((recovered["state"], recovered["generation"]), ("present", newest["generation"]))
        pending_remove = self.stage(operation="remove", previous=recovered["generation"])
        gone = discovery.finish(self.root, pending_remove, "remove", "ok", save)
        self.assertEqual((gone["state"], gone["generation"]), ("missing", ""))
        with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
            memory_api.binding(self.root)
