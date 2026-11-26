import tempfile
import unittest
from pathlib import Path

from aetheria_m0.store import Store, VERSION


class PermissionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "core.db"
        self.store = Store(self.path)
        self.addCleanup(self.store.close)

    def test_new_install_requires_a_separate_grant_per_category(self):
        service = self.store.perception
        self.assertEqual(service.plan(), [])
        service.change("frontmost_app", "grant", 0, duration_ms=60000)
        self.assertEqual(
            [row["data_category"] for row in service.plan()], ["frontmost_app"]
        )
        self.assertEqual(service.status()["grants"]["window_title"]["status"], "off")

    def test_revoke_clears_live_observations_and_denies_delayed_helper(self):
        s = self.store.perception
        grant = s.change("idle_state", "grant", 0, duration_ms=60000)
        config = s.begin("idle_state", grant["version"])
        frame = {
            "observed_at": s.clock(),
            "state": "active",
            "payload": {"state": "idle", "idle_bucket_s": 30},
        }
        self.assertTrue(s.consume(config, frame)["accepted"])
        s.change("idle_state", "revoke", 1)
        self.assertFalse(s.consume(config, frame)["accepted"])
        self.assertEqual(s.status()["recent"], [])

    def test_expiry_pause_resume_restart_and_asynchronous_callbacks(self):
        from aetheria_m0.identity import Rejected
        from aetheria_m0.perception import PermissionService

        now = [20000]
        s = PermissionService(
            self.store.db,
            self.store.identity.owner_id,
            clock=lambda: now[0],
            ttl_ms=1000,
        )
        s.change("frontmost_app", "grant", 0, duration_ms=5000)
        b = s.begin("frontmost_app", 1)

        def observe(binding, when):
            return s.consume(
                binding,
                {
                    "observed_at": when,
                    "state": "active",
                    "payload": {
                        "display_name": "测试夹具",
                        "bundle_id": "org.example.fixture",
                    },
                },
            )

        self.assertTrue(observe(b, now[0])["accepted"])
        now[0] += 1000
        self.assertEqual(s.status()["recent"], [])
        self.assertFalse(observe(b, now[0] - 1000)["accepted"])
        self.assertTrue(observe(b, now[0])["accepted"])
        s.change("frontmost_app", "pause", 1)
        self.assertEqual(s.status()["recent"], [])
        self.assertFalse(observe(b, now[0])["accepted"])
        self.assertEqual(s.plan(), [])
        s.change("frontmost_app", "resume", 2)
        with self.assertRaises(Rejected):
            s.change("frontmost_app", "pause", 1)
        fresh = s.begin("frontmost_app", 3)
        self.assertFalse(observe(b, now[0])["accepted"])
        self.assertTrue(observe(fresh, now[0])["accepted"])
        replacement = s.begin("frontmost_app", 3)
        self.assertFalse(observe(fresh, now[0])["accepted"])
        self.assertTrue(observe(replacement, now[0])["accepted"])
        with Store(self.path).db as db:
            new_core = PermissionService(
                db, self.store.identity.owner_id, clock=lambda: now[0]
            )
            self.assertEqual(new_core.grants()["frontmost_app"]["version"], 3)
            self.assertEqual(new_core.status()["recent"], [])
            self.assertFalse(new_core.consume(replacement, {})["accepted"])
        now[0] += 4000
        self.assertEqual(s.grants()["frontmost_app"]["status"], "expired")
        self.assertFalse(observe(replacement, now[0])["accepted"])

    def test_sensitive_scope_and_unsupported_destinations(self):
        from aetheria_m0.identity import Rejected

        s = self.store.perception
        for cat in ("window_metadata", "window_title", "idle_state", "frontmost_app"):
            s.change(cat, "grant", 0, duration_ms=60000)

        def capture(binding, payload):
            return s.consume(
                binding,
                {"observed_at": s.clock(), "state": "active", "payload": payload},
            )["accepted"]

        b = s.begin("window_title", 1)
        title = {
            "bundle_id": "org.example.fixture",
            "window_id": "safe",
            "title": "合成窗口",
        }
        self.assertFalse(capture(b, title))
        self.assertTrue(
            s.rule("window_allow", "org.example.fixture", "safe")["changed"]
        )
        self.assertFalse(
            s.rule("window_allow", "org.example.fixture", "safe")["changed"]
        )
        self.assertFalse(capture(b, title))
        allowed = s.begin("window_title", 2)
        self.assertTrue(capture(allowed, title))
        self.assertFalse(capture(allowed, dict(title, title="/private/sample")))
        meta = s.begin("window_metadata", 2)
        self.assertFalse(capture(meta, title))
        self.assertTrue(
            capture(
                meta,
                {
                    "bundle_id": "org.example.fixture",
                    "window_id": "safe",
                    "bounds": [2, 4, 300, 400],
                    "visible": True,
                },
            )
        )
        idle = s.begin("idle_state", 1)
        self.assertFalse(
            capture(
                idle,
                {
                    "state": "idle",
                    "idle_bucket_s": 5,
                    "bundle_id": "org.example.fixture",
                },
            )
        )
        app = s.begin("frontmost_app", 1)
        self.assertFalse(capture(app, {"bundle_id": "", "display_name": "?"}))
        s.rule("exclude", "org.example.fixture")
        self.assertEqual(s.status()["recent"], [])
        self.assertFalse(capture(allowed, title))
        self.assertFalse(capture(s.begin("window_title", 3), title))
        for other in (
            "local_storage",
            "provider_processing",
            "memory_extraction",
            "proactive_use",
        ):
            with self.assertRaises(Rejected):
                s.change(other, "grant", 0, duration_ms=60000)

    def test_status_uses_no_observation_storage_and_bounds_payloads(self):
        s = self.store.perception
        s.change("idle_state", "grant", 0, duration_ms=60000)
        self.assertEqual(
            s.change("idle_state", "grant", 1, duration_ms=60000)["version"], 1
        )
        b = s.begin("idle_state", 1)
        for n in range(80):
            frame = {
                "observed_at": s.clock(),
                "state": "active",
                "payload": {"state": "idle", "idle_bucket_s": 5 * n},
            }
            self.assertTrue(s.consume(b, frame)["accepted"])
        recent = s.status()["recent"]
        self.assertEqual(len(recent), 32)
        self.assertTrue(
            all(
                r["permission_id"] == b["permission_id"]
                and r["recipient"] == "local_core"
                and r["purpose"] == "local_capture"
                and r["observed_at"] <= r["received_at"] < r["expires_at"]
                for r in recent
            )
        )
        self.assertEqual(s.change("idle_state", "revoke", 1)["version"], 2)
        self.assertEqual(s.change("idle_state", "revoke", 2)["version"], 2)
        self.assertFalse(s.plan())

    def test_v6_in_place_and_injected_rollback(self):
        from contextlib import closing
        import sqlite3
        from unittest.mock import patch
        from aetheria_m0 import store

        path = self.path.with_name("legacy.sqlite")
        with patch.object(store, "VERSION", 6), closing(Store(path)) as old:
            old.submit("stable-operation", "保留已有对话")
            old.identity.create({"display_name": "旧档案"})
        inode = path.stat().st_ino

        def all_rows(db, tables):
            return {
                name: db.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()
                for name in tables
            }

        with closing(sqlite3.connect(path)) as db:
            names = [
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            ]
            before = all_rows(db, names)
        original = Path.read_text

        def inject(file, *args, **kwargs):
            return original(file, *args, **kwargs) + (
                "\nSELECT * FROM migration_failure;" if file.name == "007.sql" else ""
            )

        with (
            patch.object(Path, "read_text", inject),
            self.assertRaises(sqlite3.OperationalError),
        ):
            Store(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 6)
            self.assertFalse(
                db.execute(
                    "SELECT name FROM sqlite_master WHERE name LIKE 'perception_%'"
                ).fetchall()
            )
            self.assertEqual(all_rows(db, names), before)
        with closing(Store(path)) as updated:
            self.assertFalse(updated.perception.plan())
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], VERSION)
            self.assertEqual(all_rows(db, names), before)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        self.assertEqual(path.stat().st_ino, inode)

    def test_retried_grant_cannot_revive_a_revoked_grant(self):
        from aetheria_m0.identity import Rejected

        s = self.store.perception
        old = s.change("idle_state", "grant", 0, duration_ms=60000, request_id="first")
        s.change("idle_state", "revoke", 1, request_id="stop")
        self.assertEqual(
            s.change("idle_state", "grant", 0, duration_ms=60000, request_id="first")[
                "version"
            ],
            old["version"],
        )
        self.assertEqual(
            s.change("idle_state", "revoke", 1, request_id="stop")["version"], 2
        )
        with self.assertRaises(Rejected):
            s.change("window_title", "grant", 0, duration_ms=60000, request_id="first")
        self.assertEqual(s.plan(), [])

    def test_idle_only_never_inspects_an_app_to_resolve_exclusions(self):
        s = self.store.perception
        s.change("idle_state", "grant", 0, duration_ms=60000)
        idle = s.begin("idle_state", 1)
        self.assertFalse(idle["check_app"])
        s.rule("exclude", "org.example.sensitive")
        self.assertFalse(s.plan())
        self.assertEqual(s.overview()["idle_state"], "sensitive_context_suppressed")
        s.change("frontmost_app", "grant", 0, duration_ms=12000)
        idle = s.begin("idle_state", 2)
        self.assertTrue(idle["check_app"])
        self.assertEqual(idle["expires_at"], s.grants()["frontmost_app"]["expires_at"])
        frame = {
            "state": "active",
            "observed_at": s.clock(),
            "payload": {"state": "active", "idle_bucket_s": 0},
        }
        self.assertTrue(s.consume(idle, frame)["accepted"])
        s.change("frontmost_app", "revoke", 1)
        self.assertFalse(s.consume(idle, frame)["accepted"])
        self.assertEqual(s.status()["recent"], [])
        self.assertEqual(s.grants()["idle_state"]["status"], "granted")

    def test_observations_cannot_reach_cognitive_context_or_side_effect_tables(self):
        import json
        from aetheria_m0.cognitive import CognitiveContextRequest, ProviderRecipient
        from m0.tests.test_identity_conversation import new_conversation

        _, scope = new_conversation(self.store)
        query = CognitiveContextRequest(
            scope, "测试", ProviderRecipient.loopback(31000)
        )
        before = self.store.cognitive.build(query)
        s = self.store.perception
        s.change("frontmost_app", "grant", 0, duration_ms=60000)
        b = s.begin("frontmost_app", 1)
        marker = "L1PRIVATECanary"
        frame = {
            "observed_at": s.clock(),
            "state": "active",
            "payload": {"bundle_id": "org.example.fixture", "display_name": marker},
        }
        self.assertTrue(s.consume(b, frame)["accepted"])
        after = self.store.cognitive.build(query)
        self.assertEqual(before.document, after.document)
        self.assertNotIn(marker, json.dumps(after.document))
        archive = "\n".join(self.store.db.iterdump())
        self.assertNotIn(marker, archive)
        for table in (
            "memory_candidates",
            "evolution_candidates",
            "relationship_candidates",
            "emotion_candidates",
            "operations",
        ):
            self.assertFalse(
                self.store.db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
            )

    def test_revoke_all_rolls_back_every_grant_before_purging(self):
        import sqlite3

        s = self.store.perception
        for cat in ("idle_state", "frontmost_app"):
            s.change(cat, "grant", 0, duration_ms=60000)
        b = s.begin("idle_state", 1)
        s.consume(
            b,
            {
                "observed_at": s.clock(),
                "state": "active",
                "payload": {"state": "idle", "idle_bucket_s": 35},
            },
        )
        self.store.db.execute("""CREATE TRIGGER fail_stop BEFORE UPDATE ON perception_grants
            WHEN NEW.data_category='idle_state' AND NEW.status='revoked'
            BEGIN SELECT RAISE(ABORT,'injected fault'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            s.change_all("revoke")
        self.assertEqual(
            sorted(r["data_category"] for r in s.plan()),
            ["frontmost_app", "idle_state"],
        )
        self.assertEqual(len(s.status()["recent"]), 1)
        self.store.db.execute("DROP TRIGGER fail_stop")
        s.change_all("revoke")
        self.assertEqual(s.plan(), [])
        self.assertFalse(s.status()["recent"])

    def test_helper_errors_are_contained_and_capture_cannot_change_purpose(self):
        from aetheria_m0.perception import command
        from aetheria_m0.identity import Rejected

        s = self.store.perception
        req = {
            "category": "frontmost_app",
            "action": "grant",
            "expected_version": 0,
            "duration_ms": 60000,
        }
        for extra in (
            {"purpose": "provider_processing"},
            {"recipient": "remote"},
            {"scope": "all_windows"},
        ):
            with self.assertRaises(Rejected):
                command(s, "_perception_change", {**req, **extra})
        self.assertFalse(s.plan())
        command(s, "_perception_change", req)
        b = s.begin("frontmost_app", 1)
        self.assertFalse(
            s.consume(b, {"observed_at": s.clock(), "state": []})["accepted"]
        )
        self.assertTrue(
            s.consume(
                b,
                {
                    "observed_at": s.clock(),
                    "state": "active",
                    "payload": {
                        "bundle_id": "org.example.fixture",
                        "display_name": "临时",
                    },
                },
            )["accepted"]
        )
        self.assertFalse(
            s.consume(
                b,
                {
                    "observed_at": s.clock(),
                    "state": "active",
                    "payload": {"password": "fixture"},
                },
            )["accepted"]
        )
        self.assertEqual(s.status()["recent"], [])
        self.assertEqual(s.overview()["frontmost_app"], "degraded")

    def test_sleep_and_session_switch_require_a_new_lease(self):
        s = self.store.perception
        now = 10000
        s.clock = lambda: now
        s.change("idle_state", "grant", 0, duration_ms=60000)

        for entering, leaving in (
            ("will_sleep", "did_wake"),
            ("session_resigned", "session_activated"),
        ):
            with self.subTest(transition=entering):
                old = s.begin("idle_state", 1)
                frame = {
                    "state": "active",
                    "observed_at": now,
                    "payload": {"idle_bucket_s": 0, "state": "active"},
                }
                self.assertTrue(s.consume(old, frame)["accepted"])
                for event in (entering, leaving):
                    now += 1
                    s.consume(
                        old,
                        {"state": "suspended", "lifecycle": event, "observed_at": now},
                    )
                    now += 1
                    frame["observed_at"] = now
                    self.assertEqual(
                        s.consume(old, frame),
                        {"accepted": False, "reason": "suspended_lease"},
                    )
                    self.assertFalse(s.status()["recent"])
                    self.assertEqual(s.transitions[event], 1)
                fresh = s.begin("idle_state", 1)
                self.assertNotEqual(old["lease"], fresh["lease"])
                self.assertTrue(s.consume(fresh, frame)["accepted"])
                self.assertEqual(s.consume(old, frame)["reason"], "invalid_grant")

    def test_rule_removal_uses_an_explicit_json_boolean(self):
        from aetheria_m0.identity import Rejected
        from aetheria_m0.perception import command

        service = self.store.perception
        rule = {"rule": "exclude", "bundle_id": "org.example.fixture"}
        command(service, "_perception_rule", {**rule, "remove": False})
        with self.assertRaises(Rejected):
            command(service, "_perception_rule", {**rule, "remove": 1})
        self.assertEqual(len(service.rules()), 1)
        self.assertTrue(
            command(service, "_perception_rule", {**rule, "remove": True})["changed"]
        )
        self.assertEqual(service.rules(), [])

    def test_removing_exclusion_rebuilds_all_four_category_bindings(self):
        s = self.store.perception
        bundle = "org.example.fixture"
        window_id = "fixture-main"
        payloads = {
            "frontmost_app": {"bundle_id": bundle, "display_name": "合成窗口"},
            "idle_state": {"state": "active", "idle_bucket_s": 0},
            "window_metadata": {
                "bundle_id": bundle,
                "window_id": window_id,
                "visible": True,
                "bounds": [0, 0, 320, 120],
            },
            "window_title": {
                "bundle_id": bundle,
                "window_id": window_id,
                "title": "合成窗口",
            },
        }
        s.rule("window_allow", bundle, window_id)
        for category in payloads:
            s.change(category, "grant", 0, duration_ms=60000)

        def sample(binding):
            return s.consume(
                binding,
                {
                    "state": "active",
                    "observed_at": s.clock(),
                    "payload": payloads[binding["data_category"]],
                },
            )

        original = {cat: s.begin(cat, 1) for cat in payloads}
        for b in original.values():
            self.assertTrue(sample(b)["accepted"])
        s.rule("exclude", bundle)
        self.assertEqual(s.status()["recent"], [])
        excluded = {cat: s.begin(cat, 2) for cat in payloads}
        self.assertEqual(excluded["idle_state"]["guard_version"], 2)
        for b in excluded.values():
            s.consume(
                b,
                {
                    "state": "sensitive_context_suppressed",
                    "reason": "app_excluded",
                    "observed_at": s.clock(),
                },
            )
        s.rule("exclude", bundle, remove=True)
        self.assertEqual(s.status()["suppression_reasons"], {})
        for cat, b in excluded.items():
            self.assertEqual(sample(b)["reason"], "invalid_grant")
            current = s.begin(cat, 3)
            self.assertEqual(current["guard_version"], 0)
            self.assertTrue(sample(current)["accepted"])
        self.assertEqual(
            {row["data_category"] for row in s.status()["recent"]}, set(payloads)
        )
