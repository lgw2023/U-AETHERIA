"""Exercise v21 data, v22 DDL rollback and a fresh migration from that same file."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from aetheria_m0.store import Rejected, Store, VERSION
from m0.tests.continuous_migration import verify_upgrade
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class LocalDiscoveryMigrationTests(unittest.TestCase):
    def test_existing_grant_and_sources_survive_atomic_upgrade(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "v21.sqlite"
            with patch("aetheria_m0.store.VERSION", 21), closing(Store(path)) as old:
                _, scope = new_conversation(old)
                owner_actor = old.identity.owner()["actor_id"]
                with old.db:
                    old.db.execute("INSERT INTO cognition_scopes VALUES ('s',?,?,?,1,1,1,'local',0,0,?)",
                                   (*scope, owner_actor))
                    old.db.execute("INSERT INTO continuous_grants VALUES ('g','s','old-binding','{}',5,0,?,0,1)",
                                   (2**60,))
                event = source(old, scope, "previous", "我喜欢喝红茶。")
                with old.db:
                    old.db.execute("INSERT INTO continuous_attempts VALUES ('r','attempt','g',?,'hash','host','unknown',1,2)",
                                   (event,))
            current, retained = verify_upgrade(path, 21)
            self.assertEqual(current, VERSION)
            for name in ("cognition_scopes", "continuous_grants", "continuous_attempts", "cognition_opportunities"):
                self.assertEqual(retained[name]["rows"], 1)
            with closing(Store(path)) as store:
                for name in ("local_discovery_spans", "local_discovery_metrics"):
                    self.assertEqual(store.db.execute(f"SELECT count(*) FROM {name}").fetchone()[0], 0)
            with patch("aetheria_m0.store.VERSION", 21), self.assertRaisesRegex(Rejected, "unsupported_version"):
                Store(path)
