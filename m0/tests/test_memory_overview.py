"""The private overview uses current authority and reads only scoped metadata."""

import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from aetheria_m0 import memory_api
from aetheria_m0.auto_followup import PLAN_TTL
from aetheria_m0.core import Core
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.live import BASE_CATEGORIES
from aetheria_m0.memory_overview import METHOD
from aetheria_m0.service_settings import document
from aetheria_m0.store import Store, VERSION
from m0.tests.test_auto_followup import FOOD, candidate_for
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_managed_discovery import save
from m0.tests.test_memory import source
from spikes.avatar.local_app import discovery


class MemoryOverviewTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = self.enterContext(closing(Store(self.root / "core.sqlite")))
        _, self.scope = new_conversation(self.store)
        self.sibling = self.store.conversations.scope(self.scope.character_id,
            self.store.conversations.create(self.scope.character_id)["conversation_id"])
        _, self.peer = new_conversation(self.store)
        self.now = now_ms() + 60_000
        self.enterContext(patch.dict("os.environ", {}, clear=True))
        self.enterContext(patch.object(memory_api, "_scope", None))
        self.enterContext(patch.object(memory_api, "_managed", None))
        self.start_core("live")

    def start_core(self, adapter):
        self.core = Core(SimpleNamespace(state=self.root, adapter=adapter), self.store)
        self.core.proactive.clock = self.core.continuous.clock = self.store.cognition_clock = lambda: self.now

    def call(self, method, **fields):
        return asyncio.run(self.core.command(dict(method=method, **fields)))

    def fields(self, scope):
        return dict(scope._asdict(), stamp=list(self.core.proactive.target(scope)[1]),
                    core_generation=self.core.generation)

    def view(self, scope=None, **patches):
        return self.call(METHOD, **(self.fields(scope or self.scope) | patches))

    def mode(self, mode):
        return self.call("cognition_mode", **self.scope._asdict(), mode=mode,
                         revision=self.core.continuous.revision(self.scope))

    def configure(self, **change):
        status = self.call("proactive_status", **self.scope._asdict())
        return self.call("proactive_configure", **self.scope._asdict(), request_key=new_id(),
                         expected_version=status["settings"]["version"], change=dict(change, stamp=status["stamp"]))

    def candidates(self, scope, text):
        event = source(self.store, scope, new_id(), text)
        return candidate_for(self.store, scope, event, text)

    def test_capability_validation_and_generation_replay(self):
        self.assertEqual(VERSION, 30)
        self.assertEqual(self.call("owner")["memory_overview"], 1)
        current = self.fields(self.scope)
        self.assertEqual(self.call(METHOD, **current), self.call(METHOD, **current))
        for patch_fields, code in (
            ({"extraneous": "no"}, "invalid_request"), ({"stamp": [True, 1, 1]}, "invalid_request"),
            ({"owner_id": new_id()}, "stale_owner"),
            ({"character_id": self.peer.character_id}, "not_found"),
            ({"conversation_id": self.peer.conversation_id}, "not_found"),
            ({"core_generation": new_id()}, "stale_binding"), ({"stamp": [2, 1, 1]}, "version_conflict"),
        ):
            with self.subTest(patch_fields=patch_fields), self.assertRaisesRegex(Rejected, code):
                self.call(METHOD, **(current | patch_fields))
        with self.store.db:
            self.store.db.execute("UPDATE characters SET permission_version=permission_version+1 WHERE id=?",
                                  (self.scope.character_id,))
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.call(METHOD, **current)
        self.start_core("live")
        with self.assertRaisesRegex(Rejected, "stale_binding"):
            self.call(METHOD, **current)

    def test_text_route_and_partial_failures(self):
        self.assertEqual(self.view()["text"], {"state": "unconfigured"})
        raw, route = document(dict(service="fixture", endpoint="http://127.0.0.1:2020/v1", version=2, model="deepseek-flash",
            reply_schema="natural_chat_v1", role_schema="semantic_roles_v1", provider="deepseek-official", credential_ref="AETHERIA_OVERVIEW_KEY", data_categories=BASE_CATEGORIES,
            max_calls=1, max_output_tokens=90))
        (self.root / "live-route.json").write_bytes(raw)
        self.assertEqual(self.view()["text"]["state"], "configuration_changed")
        self.start_core("live")
        self.core.runtime_state = self.core.live.state
        self.assertEqual(self.view()["text"]["state"], "disabled")
        (self.root / "live-route.json").write_text(
            json.dumps(json.loads(raw) | {"enabled": True, "approved_scope": route.grant}))
        self.start_core("live")
        self.core.runtime_state = self.core.live.state
        self.assertEqual(self.view()["text"]["state"], "credential_missing")
        with patch.dict("os.environ", AETHERIA_OVERVIEW_KEY="synthetic"):
            self.start_core("live")
            self.core.schema_v2 = True
            self.core.runtime_state, self.core.connection = "ready", "sdk_ready"
            self.assertEqual(self.view()["text"]["state"], "sdk_ready")
            self.core.connection = "authentication"
            self.assertEqual(self.view()["text"]["state"], "authentication")
        with patch.object(self.core.settings, "runtime_status", side_effect=sqlite3.OperationalError):
            view = self.view()
            self.assertNotIn("text", view)
            self.assertEqual(view["proactive"]["state"], "off")
            self.assertEqual(view["cognition"]["mode"], "closed")

    def test_managed_configuration_grant_and_modes_are_independent(self):
        self.assertEqual(self.view()["discovery"]["credential_state"], "unconfigured")
        choice = discovery.selected(self.root, "openai", "synthetic-overview-model")
        staged = discovery.stage(self.root, choice, "save", "", save)
        memory_api.configure_handoff(self.core.settings.scope, None)
        self.assertEqual(self.view()["discovery"]["credential_state"], "pending")
        row = discovery.finish(self.root, staged, "save", "ok", save)
        credential = discovery.handoff(row, dict(state="ok", generation=row["generation"], key="fixture-secret"))
        memory_api.configure_handoff(self.core.settings.scope, credential)

        def grant():
            return self.view()["discovery_grant"]["state"]

        state = self.view()
        self.assertEqual(state["discovery"], {"source": "keychain", "credential_state": "ready"})
        self.assertEqual(grant(), "not_authorized")
        self.mode("local")
        scope = self.scope._asdict()
        with self.store.db:
            self.store.db.execute("INSERT INTO continuous_grants VALUES (?,?,?,?,?,?,?,0,1)",
                (new_id(), self.core.continuous.current(self.scope)["id"], "synthetic",
                 '{"purpose":"continuous_memory"}', 3, self.now, self.now + 60_000))
        self.assertEqual(grant(), "legacy_only")
        self.call("cognition_revoke", **scope, revision=self.core.continuous.revision(self.scope))
        review = self.call("cognition_api_review", **scope, maximum=3, days=1)["review"]
        self.call("cognition_api_authorize", **scope, maximum=3, days=1, review=review)
        self.assertEqual(grant(), "authorized")
        self.assertEqual(self.view()["discovery_grant"]["remaining"], 3)
        self.assertEqual(self.view(self.sibling)["discovery_grant"]["state"], "not_authorized")
        self.mode("paused")
        self.assertEqual(self.view()["cognition"]["mode"], "paused")
        self.assertEqual(grant(), "authorized")
        with patch.object(self.core.continuous, "usage", return_value=(3, 2)):
            self.assertEqual(grant(), "exhausted")
        with patch.object(memory_api, "inspect_configuration", return_value=(
            {"source": "keychain", "credential_state": "ready"},
            dict(memory_api.binding(self.root), model="changed-synthetic-model"),
        )):
            self.assertEqual(grant(), "binding_changed")
        with patch.object(self.core.continuous, "clock", return_value=self.now + PLAN_TTL):
            self.assertEqual(grant(), "expired")
        self.call("cognition_revoke", **scope, revision=self.core.continuous.revision(self.scope))
        self.assertEqual(grant(), "not_authorized")
        self.mode("closed")
        self.assertEqual(self.view()["cognition"]["mode"], "closed")
        self.assertNotIn("fixture-secret", json.dumps(self.view()))

    def test_role_candidates_and_plans_have_distinct_scope_and_no_content_reads(self):
        seen = []
        self.mode("local")
        self.candidates(self.sibling, FOOD)
        candidate = self.candidates(self.scope, "我喜欢咖啡")
        approved = self.store.memory.review(self.scope.character_id, candidate, new_id(),
                                            {"action": "accept", "expected_version": 1})
        self.configure(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        self.configure(followup_memory=approved["memory_id"], followup_version=1)
        refs = [dict(memory_id=approved["memory_id"], memory_version=1)]
        preview = self.call("proactive_auto_followup_preview", **self.scope._asdict(), items=refs)
        self.configure(auto_followup=refs, preview=preview["preview"])
        self.configure(pause_minutes=60)
        self.store.db.set_authorizer(lambda access, table, column, *_: seen.append((access, table, column)) or
                                     (sqlite3.SQLITE_DENY if access == sqlite3.SQLITE_READ and column == "content"
                                      else sqlite3.SQLITE_OK))
        tables = ("conversation_turns", "memory_candidates", "continuous_grants", "continuous_attempts",
                  "proactive_settings", "proactive_events", "local_auto_followup_items", "cognition_opportunities")
        def ledger():
            return tuple(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in tables)
        before = ledger()
        with patch.object(memory_api, "infer", side_effect=AssertionError("outbound request")):
            view = self.view()
            self.assertEqual(view, self.view())
            sibling, peer = self.view(self.sibling), self.view(self.peer)
        self.assertEqual(ledger(), before)
        self.assertFalse(any(access == sqlite3.SQLITE_READ and column == "content" for access, _, column in seen))
        self.assertEqual(view["cognition"]["pending"], 1)
        self.assertEqual(sibling["cognition"]["pending"], 1)
        self.assertEqual(peer["cognition"]["pending"], 0)
        self.assertEqual(view["proactive"]["state"], "paused")
        self.assertGreaterEqual(view["proactive"]["next_at"], view["proactive"]["paused_until"])
        for key in ("followup", "auto_followup"):
            self.assertEqual(view[key]["remaining"], 1)
            self.assertEqual(sibling[key]["state"], "none")
            self.assertEqual(peer[key]["state"], "none")
        for private in (*self.scope, approved["memory_id"], "咖啡", "米饭"):
            self.assertNotIn(private, json.dumps(view, ensure_ascii=False))
        self.store.db.set_authorizer(None)

        self.configure(pause_minutes=0)
        with self.store.db:
            self.store.db.execute("UPDATE proactive_followups SET offered_event_id=?", (new_id(),))
            self.store.db.execute("UPDATE local_auto_followup_items SET event_id=?,admitted_at=?,delivery='pending' ", (new_id(), self.now))
        self.assertEqual(self.view()["followup"]["state"], "offered")
        self.assertEqual(self.view()["auto_followup"]["state"], "used")
        self.now += 24 * 60 * 60_000
        self.assertEqual(self.view()["followup"]["state"], "expired")
        self.assertEqual(self.view()["followup"]["state"], "none")
        plan = self.call("proactive_status", **self.scope._asdict())["auto_followup"]
        self.configure(revoke_auto_followup={"key": plan["key"]})
        self.assertEqual(self.view()["auto_followup"]["state"], "revoked")
