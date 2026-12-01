from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zoneinfo import ZoneInfo

from aetheria_m0.conversation import RESET
from aetheria_m0.core import valid_id
from aetheria_m0.identity import LEGACY, Rejected
from aetheria_m0.proactive import EVENT_LIMIT, FREQUENCIES, STAGES, TTL, Proactive
from aetheria_m0.store import Store


class ProactiveTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "core.sqlite"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.zone = ZoneInfo("Asia/Shanghai")
        self.wall = int(datetime(2026, 12, 1, 12, tzinfo=self.zone).timestamp() * 1000)
        self.mono = 0
        self.key = 0
        self.busy = False
        identity = self.store.identity
        character = identity.create(dict(display_name="同名角色"))["character_id"]
        conversation = self.store.conversations.create(character)["conversation_id"]
        self.scope = self.store.conversations.scope(character, conversation)
        self.fields = self.scope._asdict()
        self.open()

    def open(self):
        self.proactive = Proactive(self.store, lambda: self.busy, clock=lambda: self.wall,
                                   monotonic=lambda: self.mono,
                                   calendar=lambda now: datetime.fromtimestamp(now / 1000, self.zone))
        self.proactive.boot()

    def command(self, method, **fields):
        request = {"method":method, **self.fields, **fields}
        if "surface_id" in fields:
            request.pop("owner_id")
        return self.proactive.command(method, request, self.scope, valid_id)

    def status(self):
        return self.command("proactive_status")

    def change(self, *, enabled=True, start=None, end=None, **extra):
        status = self.status()
        self.key += 1
        change = extra or dict(enabled=enabled, frequency="hourly", quiet_start=start, quiet_end=end)
        return self.command("proactive_configure", request_key=f"key-{self.key}",
                            expected_version=status["settings"]["version"], change={**change, "stamp":status["stamp"]})

    def surface(self, method="presence", surface="first", **fields):
        if method == "presence":
            fields.setdefault("available", True)
        return self.command(f"proactive_{method}", surface_id=surface, **fields)

    def age(self, milliseconds):
        self.wall += milliseconds
        self.mono += milliseconds / 1000

    def due(self, **surface):
        self.age(self.status()["settings"]["next_due"] - self.wall - 3000)
        self.surface(**surface)
        self.proactive.tick()
        self.age(4000)
        self.proactive.tick()

    def event(self):
        return self.surface()["event_id"]

    def stage(self, event, action, stages=()):
        return self.surface("settle", event_id=event, action=action, stages=list(stages))

    def displayed(self):
        self.change()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.stage(event, "displayed", STAGES)
        return event

    def test_default_opt_in_cooldown_and_independent_ledger(self):
        self.assertFalse(self.status()["settings"]["enabled"])
        self.surface()
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {})
        self.assertEqual(self.status()["settings"]["version"], 1)
        self.change()
        self.due()
        event = self.event()
        projection = self.surface("claim", event_id=event)
        self.assertEqual((projection["reason"], projection["policy_version"]), ("scheduled_check_in", 1))
        self.assertTrue(projection["message"])
        self.assertEqual(projection["expires_at"] - projection["created_at"], TTL)
        self.assertEqual(self.stage(event, "displayed", ["accepted"]), {})
        result = self.stage(event, "displayed", STAGES)
        self.assertEqual(self.stage(event, "displayed", STAGES), result)
        self.assertEqual(self.stage(event, "closed"), {"status":"closed"})
        self.assertEqual(self.stage(event, "closed"), {"status":"closed"})
        self.age(5000)
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"triggered":1})
        self.assertEqual(self.status()["last"]["event_id"], event)
        for table in ("conversation_history", "live_admissions", "operations", "relationship_events"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        self.assertFalse(self.store.perception.recent)

    def test_scope_bound_receipt_and_version_conflict(self):
        status = self.status()
        settings = self.change()
        self.assertEqual(self.command("proactive_receipt", request_key="key-1"), settings)
        same = dict(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None, stamp=status["stamp"])
        self.assertEqual(self.command("proactive_configure", request_key="key-1", expected_version=1, change=same), settings)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.command("proactive_configure", request_key="key-1", expected_version=1,
                         change={**same, "frequency":"rare"})
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.command("proactive_configure", request_key="new", expected_version=1, change=same)
        with self.assertRaisesRegex(Rejected, "stale_binding"):
            self.command("proactive_configure", request_key="new", expected_version=2, change={**same, "stamp":[1,1,9]})
        self.assertEqual(self.status()["settings"], settings)

    def test_overnight_quiet_hours_and_timezone_change_at_claim(self):
        self.change(start=22*60, end=7*60)
        self.age(12 * 3_600_000)
        self.surface()
        self.proactive.tick()  # The offline due time was missed.
        self.due()
        self.assertEqual(self.proactive.last_reason, "quiet_hours")
        self.age(10*3_600_000)
        self.surface()
        self.proactive.tick()
        self.due()
        event = self.event()
        self.zone = ZoneInfo("Atlantic/Reykjavik")
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "quiet_hours")

    def test_pause_disable_and_busy(self):
        event = self.displayed()
        self.change(pause_minutes=60)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "settings_changed")
        self.assertEqual(self.surface(), {})
        self.change(pause_minutes=0)
        self.due(available=False)
        self.assertEqual(self.proactive.last_reason, "busy")
        self.busy = True
        self.due()
        self.assertEqual(self.proactive.last_reason, "busy")
        self.busy = False
        self.due()
        candidate = self.event()
        self.change(enabled=False)
        self.assertEqual(self.surface("claim", event_id=candidate), {})
        self.assertFalse(self.status()["settings"]["enabled"])

    def test_restarts_clock_jumps_and_sleep_skip_backlog(self):
        event = self.displayed()
        due = self.status()["settings"]["next_due"]
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.assertEqual(self.status()["settings"]["next_due"], due)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "core_restart")
        self.age(3 * FREQUENCIES["hourly"])
        self.surface(surface="after-restart")
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"missed":1})
        new_due = self.status()["settings"]["next_due"]
        self.wall -= 2*FREQUENCIES["hourly"]
        self.mono += 2
        self.surface(surface="after-restart")
        self.proactive.tick()
        self.assertEqual(self.status()["settings"]["next_due"], new_due)
        self.wall += 6*FREQUENCIES["hourly"]
        self.mono += 2
        self.surface(surface="after-restart")
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"missed":2})

    def test_two_surfaces_lost_claim_and_read_only_receipt_recovery(self):
        self.change()
        self.due()
        event = self.event()
        self.assertEqual(self.surface(surface="second"), {})
        self.assertEqual(self.surface("claim", surface="second", event_id=event), {})
        self.assertEqual(self.surface("claim", event_id=event)["status"], "claimed")
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.stage(event, "displayed", STAGES)
        persisted = self.surface("event", event_id=event)
        self.assertEqual(persisted["stages"], STAGES)
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.age(TTL)
        self.surface()
        self.assertEqual(self.surface("event", event_id=event)["status"], "expired")
        self.assertEqual(self.proactive.metrics()["counts"], {"triggered":1})

    def test_archive_permission_and_context_generation_fences(self):
        event = self.displayed()
        current = self.store.conversations.reset_preview(self.scope)
        self.store.conversations.write(RESET, {**self.fields, **{k:v for k,v in current.items() if k.startswith("expected_")},
                                             "request_key":"reset"},
                                       self.store.withdraw_queued)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "conversation_changed")
        self.surface()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        self.store.conversations.set_state(self.scope, "active", self.store.withdraw_queued)
        self.assertEqual(self.stage(event, "displayed", STAGES), {})
        self.assertEqual(self.surface("event", event_id=event)["status"], "suppressed")
        self.surface()
        self.due()
        event = self.event()
        self.store.identity.set_state(self.scope.character_id, "archived", 1, self.store.withdraw_queued)
        self.store.identity.set_state(self.scope.character_id, "active", 2, self.store.withdraw_queued)
        self.assertFalse(self.status()["settings"]["enabled"])
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "character_changed")
        self.assertEqual(self.surface("claim", event_id=event), {})

    def test_explicit_rebind_and_lost_claim_do_not_reissue(self):
        self.change()
        self.due()
        lost = self.event()
        self.surface("claim", event_id=lost)
        self.assertEqual(self.surface("claim", event_id=lost), {})
        self.surface("retire")
        self.assertEqual(self.surface("event", event_id=lost)["status"], "suppressed")

        former = self.scope, self.fields
        character = self.store.identity.create({"display_name":"同名角色"})["character_id"]
        self.scope = self.store.conversations.scope(character, self.store.conversations.create(character)["conversation_id"])
        self.fields = self.scope._asdict()
        self.assertFalse(self.status()["settings"]["enabled"])
        self.assertFalse(self.surface())
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.surface("event", event_id=lost)
        self.surface("retire")
        self.scope, self.fields = former
        self.surface(surface="rebound")
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"triggered":1})
        self.assertTrue(self.status()["settings"]["enabled"])

    def test_missing_scope_creates_no_records_and_perception_is_unused(self):
        with self.assertRaisesRegex(Rejected, "invalid_request"):
            self.proactive.command("proactive_presence", {"method":"proactive_presence", "surface_id":"wrong",
                                                         "available":True}, LEGACY, valid_id)
        self.store.perception = object()
        self.displayed()
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM proactive_events").fetchone()[0], 1)

    def test_pruning_limit(self):
        self.change()
        for _ in range(EVENT_LIMIT + 5):
            self.due(available=False)
        with closing(self.store.db.execute("SELECT count(DISTINCT event_id),count(*) FROM proactive_events")) as query:
            self.assertEqual(tuple(query.fetchone()), (EVENT_LIMIT, EVENT_LIMIT))
