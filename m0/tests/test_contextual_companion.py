"""A23 policy and migration fixtures. All observations are synthetic."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from aetheria_m0.proactive import Proactive
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation


def authorize(policy, scope, action="grant", hours=1):
    status = policy.status(scope)
    context = status["context"]
    change = dict(context_action=action, hours=hours if action == "grant" else 0,
                  installation_id=context["installation_id"], capture_version=context["capture_version"],
                  stamp=status["stamp"])
    return policy.configure(scope, dict(change=change, expected_version=status["settings"]["version"],
                                        request_key="ctx-" + str(status["settings"]["version"])))


class Collector:
    def __init__(self, policy):
        self.policy, self.context = policy, policy.context
        grant, = self.call("plan")["grants"]
        self.binding = self.call("begin", category="idle_state", version=grant["version"],
                                 context_version=list(grant["context_version"]))

    def call(self, verb, **fields):
        return self.context.command("_perception_" + verb, fields)

    def frame(self, state, *, observed=None, **extras):
        frame = dict(observed_at=self.policy.clock() if observed is None else observed, **extras)
        if state in ("idle", "active"):
            frame.update(state="active", payload={"state":state})
        else:
            frame["state"] = state
        return self.call("sample", binding=self.binding, frame=frame)

    def end(self):
        self.call("end", binding=self.binding)


class ContextTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(Path(root.name)/"db")
        self.addCleanup(self.store.close)
        _, self.scope = new_conversation(self.store)
        self.now, self.mono = 10_000_000, 0
        self.policy = Proactive(self.store, lambda:False, clock=lambda:self.now, monotonic=lambda:self.mono,
                                frequencies={"hourly":10_000})
        self.context = self.policy.context
        self.context.supported = True
        self.context.capture.clock = self.policy.clock
        self.policy.configure(self.scope, dict(request_key="schedule", expected_version=1, change=dict(
            stamp=self.policy.status(self.scope)["stamp"], enabled=True, frequency="hourly",quiet_start=None,quiet_end=None)))
        self.pulse()

    def pulse(self):
        self.policy.delivery("proactive_presence", self.scope, dict(available=True, surface_id="primary"))

    def age(self, ms):
        self.now += ms
        self.mono += ms/1000
        self.pulse()

    def state(self):
        return self.context.state(self.scope)[0]

    def start(self):
        authorize(self.policy, self.scope)
        return Collector(self.policy)

    def test_independent_grant_receipt_and_short_preview(self):
        cap = self.store.perception.change("idle_state","grant",0,duration_ms=1_800_000)
        self.assertIsNone(self.context.plan())
        self.assertEqual(self.state(),"off")
        reply = authorize(self.policy, self.scope, hours=8)
        self.assertEqual(self.context.status(self.scope)["expires_at"],cap["expires_at"])
        authorize(self.policy,self.scope,"revoke")
        self.assertEqual(reply,self.policy.command("proactive_receipt", dict(method="proactive_receipt",
                         **self.scope._asdict(),request_key="ctx-2"),self.scope,lambda _:True))
        self.assertEqual(self.state(),"revoked")
        self.assertIsNone(self.context.plan())
        authorize(self.policy,self.scope)
        self.age(1_800_001)
        self.assertEqual(self.state(),"expired")
        self.now -= 60_000
        self.assertEqual(self.state(),"expired")
        self.assertIsNone(self.context.plan())
        authorize(self.policy,self.scope,"off")
        self.assertIsNone(self.context.gate(self.scope))

    def test_continuous_transition_and_existing_schedule(self):
        collector = self.start()
        self.assertEqual(self.state(),"waiting")
        collector.frame("active")
        self.assertEqual(self.state(),"active")
        self.age(4500)
        collector.frame("idle")
        self.age(5500)
        self.policy.tick()
        self.assertEqual(self.policy.counts, {"context_idle":1})
        self.age(1000)
        collector.frame("active")
        self.assertEqual(self.state(),"resumed")
        self.assertIsNone(self.policy.open_event())
        self.age(5000)
        self.policy.tick()
        collector.frame("active")
        self.age(4000)
        self.policy.tick()
        event = self.policy.open_event()
        # Source expires at 19.5s. A later normal opportunity has no greeting marker.
        self.assertEqual(event["reason"],"scheduled_check_in")
        self.age(1)
        collector.frame("idle")
        self.assertIsNone(self.policy.open_event())
        self.age(5000)
        self.policy.tick()
        collector.frame("active")
        self.age(5000)
        self.policy.tick()
        self.assertEqual(self.policy.open_event()["reason"],"resumed_interaction")
        self.assertEqual(self.state(),"active")
        self.policy.tick()
        self.assertEqual(self.policy.counts,{"context_idle":1,"triggered":2})

    def test_restart_duplicates_clock_ttl_and_suspension(self):
        collector = self.start()
        collector.frame("idle")
        for stamp in (self.now, self.now-1):
            self.assertFalse(collector.frame("active",observed=stamp)["accepted"])
        self.assertEqual(self.state(),"idle")
        self.age(15_001)
        # Expiring the surface also starts a new capture lifetime.
        collector = Collector(self.policy)
        collector.frame("active")
        self.assertEqual(self.state(),"active")
        self.age(1)
        collector.frame("idle")
        self.now += 5000
        collector.frame("active")
        self.assertEqual(self.state(),"active")
        self.age(5)
        collector.frame("suspended",lifecycle="will_sleep")
        self.age(5)
        self.assertFalse(collector.frame("active")["accepted"])
        collector.end()
        new = Collector(self.policy)
        self.assertFalse(collector.frame("idle")["accepted"])
        new.frame("active")
        self.assertEqual(self.state(),"active")
        for _ in range(42):
            self.age(50)
            new.frame("active")
        self.assertEqual(len(self.context.capture.recent),32)
        authorize(self.policy,self.scope,"pause")
        self.assertIsNone(self.context.plan())
        self.assertFalse(self.context.capture.recent)
        self.assertEqual(self.context.return_until,0)

    def test_guard_target_and_no_provider_or_raw_projection(self):
        self.store.perception.rule("exclude","org.fixture.sensitive")
        authorize(self.policy,self.scope)
        self.assertEqual(self.state(),"guard_missing")
        self.assertIsNone(self.context.plan())
        self.store.perception.change("frontmost_app","grant",0,duration_ms=2000)
        collector = Collector(self.policy)
        self.assertTrue(collector.binding["check_app"])
        self.assertEqual(collector.binding["rules"][0]["bundle_id"],"org.fixture.sensitive")
        collector.frame("active")
        collector.frame("sensitive_context_suppressed",reason="app_excluded")
        self.assertEqual(self.state(),"guard_suppressed")
        projection = repr(self.context.status(self.scope))
        for value in ("idle_bucket_s","org.fixture","lease","payload"):
            self.assertNotIn(value,projection)
        self.age(2000)
        self.assertIsNone(self.context.plan())
        self.assertEqual(self.state(),"guard_missing")
        self.context.supported = False
        self.assertEqual(self.context.gate(self.scope),"context_unsupported")
        self.context.supported = True
        with self.store.db:
            self.store.db.execute("UPDATE characters SET permission_version=permission_version+1 WHERE id=?",
                                  (self.scope.character_id,))
        self.assertEqual(self.state(),"binding_changed")
        self.assertFalse(collector.frame("active")["accepted"])

    def test_volatile_source_ids_are_absent_from_storage_and_receipts(self):
        collector = self.start()
        self.age(100)
        collector.frame("idle")
        self.age(100)
        collector.frame("active")
        ids = [row["observation_id"] for row in self.context.capture.recent]
        self.assertEqual(len(ids),2)
        dump = "\n".join(self.store.db.iterdump())
        status = repr(self.policy.status(self.scope))
        for name in [*ids, collector.binding["lease"], "idle_bucket_s"]:
            self.assertNotIn(name,dump)
            self.assertNotIn(name,status)
        for name in ("operations","conversation_history","relationship_events","proactive_attempts"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {name}").fetchone()[0],0)
        self.policy.delivery("proactive_retire",self.scope,dict(surface_id="primary"))
        self.assertFalse(self.context.capture.recent)
        self.assertEqual(self.context.return_until,0)

    def test_surface_and_installation_switch_cannot_reuse_old_frames(self):
        collector = self.start()
        collector.frame("idle")
        self.policy.delivery("proactive_retire",self.scope,dict(surface_id="primary"))
        # Reattach within the same wall-clock millisecond.
        self.pulse()
        self.assertFalse(collector.frame("active")["accepted"])
        new = Collector(self.policy)
        new.frame("active")
        self.assertEqual(self.state(),"active")
        with self.store.db:
            self.store.db.execute("UPDATE proactive_idle_use SET installation_id='other-fixture'")
        self.assertIsNone(self.context.plan())
        self.assertEqual(self.state(),"binding_changed")
        self.assertFalse(new.frame("idle")["accepted"])

    def test_expired_witness_is_terminal_even_if_refreshed_before_next_tick(self):
        collector = self.start()
        collector.frame("active")
        with self.store.db:
            self.policy.schedule(self.policy.presence,self.policy.settings(self.scope),self.now,self.now,None)
        event = self.policy.open_event()["event_id"]
        # Hold presence eligible while delaying a new capture beyond the observation TTL.
        self.policy.presence.lease_until += 60
        self.mono += 16
        self.now += 16_000
        collector.frame("active")
        self.assertEqual(self.state(),"active")
        self.assertIsNone(self.policy.open_event())
        row = self.store.db.execute("SELECT outcome FROM proactive_events WHERE event_id=?",(event,)).fetchone()
        self.assertEqual(row[0],"context_waiting")

    def test_migrate_real_v16_rows_and_capture_only(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"db"
            with patch("aetheria_m0.store.VERSION",16), closing(Store(path)) as old:
                _, scope = new_conversation(old)
                old.perception.change("idle_state","grant",0,duration_ms=1_800_000)
                with old.db:
                    old.db.execute("INSERT INTO proactive_settings VALUES(?,?,4,1,'rare',NULL,NULL,NULL,777,'model',NULL)",scope[:2])
                    old.db.execute("INSERT INTO proactive_grants VALUES('g',?,?,'r','b','{}','[]',3)",scope[:2])
                    old.db.execute("UPDATE proactive_settings SET grant_id='g'")
                    old.db.execute("""INSERT INTO proactive_attempts VALUES('event','attempt','g',?,?,?,1,1,1,4,
                        'surface',1,2,'h','ref','[]',1,2,'speak','closed','user',3,4)""",scope)
                    old.submit("previous","synthetic",scope=scope)
                tables = [t for t, in old.db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                before = {t:list(map(tuple,old.db.execute(f'SELECT * FROM "{t}"'))) for t in tables}
            with closing(Store(path)) as upgraded:
                self.assertEqual(upgraded.db.execute("PRAGMA user_version").fetchone()[0],upgraded.schema_version)
                for t,rows in before.items():
                    if t == "proactive_settings":
                        rows = [row + (0,) for row in rows]
                    self.assertEqual(list(map(tuple,upgraded.db.execute(f'SELECT * FROM "{t}"'))),rows,t)
                self.assertFalse(upgraded.db.execute("SELECT * FROM proactive_idle_use").fetchall())
