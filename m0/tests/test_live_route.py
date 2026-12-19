"""Offline authorization and pre-spawn gates. These tests never instantiate DSH."""
import asyncio
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.__main__ import main, parser
from aetheria_m0.core import Core
from aetheria_m0.history import build as build_context
from aetheria_m0.live import BASE_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES, read_route
from aetheria_m0.store import Store
from aetheria_m0.wire import ProtocolError
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class LiveGateTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "live-route.json"
        self.config = parser().parse_args(["--state", temp.name, "_core", "--adapter", "live"])
        self.store = Store(self.root / "core.sqlite")
        self.addCleanup(self.store.close)

    def stopped(self, reason):
        with patch("aetheria_m0.core.DSHAdapter.open") as open_dsh:
            core = Core(self.config, self.store)
            asyncio.run(core.supervise())
            open_dsh.assert_not_called()
        self.assertEqual(core.runtime_state, reason)
        self.assertEqual(core.dsh_restarts, 0)

    def test_pre_spawn_gates(self):
        self.stopped("unconfigured")
        data = configure(self.root, SimpleNamespace(server_port=9527))
        with patch.dict(os.environ, clear=True):
            self.stopped("credential_missing")
        self.file.write_text(json.dumps({**data, "enabled": False}))
        self.stopped("disabled")
        for field, value in (("endpoint", "https://example.org/anthropic"), ("thinking_effort", "low"),
                             ("max_calls", 1), ("credential_ref", "AETHERIA_OTHER_KEY"),
                             ("data_categories", MEMORY_CATEGORIES)):
            with self.subTest(field=field):
                self.file.write_text(json.dumps({**data, field: value}))
                self.stopped("approval_required")
        for field, value in (("endpoint", "http://example.org"), ("endpoint", "https://user@host"),
                             ("endpoint", "https://host?key=test"), ("provider", "unsupported"),
                             ("data_categories", ["memory"]),
                             ("data_categories", list(reversed(MEMORY_CATEGORIES))),
                             ("data_categories", [*MEMORY_CATEGORIES, "approved_character_memory"]),
                             ("data_categories", [*BASE_CATEGORIES, "persona"]),
                             ("enabled", 1), ("max_output_tokens", 0),
                             ("credential_ref", "DEEPSEEK_API_KEY")):
            with self.subTest(field=field):
                self.file.write_text(json.dumps({**data, field: value}))
                self.stopped("invalid_configuration")

    def test_base_config_does_not_auto_enable_memory_and_memory_scope_changes_grant(self):
        base = configure(self.root, SimpleNamespace(server_port=9527))
        base_route = read_route(self.root)
        self.assertFalse(base_route.memory_enabled)

        _, scope = new_conversation(self.store)
        event = source(self.store, scope, "seed-workday", "我的工作日是周一")
        cid = self.store.memory.extract(scope.character_id, event)["candidate_id"]
        self.store.memory.review(scope.character_id, cid, "accept-workday", {"action": "accept", "expected_version": 1})

        doc, meta = build_context(self.store, scope, live=base_route)
        self.assertEqual(set(doc), {"version", "identity", "turns", "local_date"})
        self.assertNotIn("memory", doc)
        self.assertNotIn("cognitive_manifest", meta)

        expanded = {**base, "data_categories": MEMORY_CATEGORIES}
        self.file.write_text(json.dumps(expanded))
        pending_route = read_route(self.root)
        self.assertEqual(pending_route.state, "approval_required")
        self.assertTrue(pending_route.memory_enabled)
        self.assertNotEqual(pending_route.grant, base_route.grant)

        with patch.dict(os.environ, {base["credential_ref"]: "secret-value"}):
            buf = io.StringIO()
            with redirect_stdout(buf):
                asyncio.run(main(parser().parse_args(["--state", str(self.root), "route-check"])))
            checked = json.loads(buf.getvalue())
            self.assertEqual(checked["status"], "approval_required")
            self.assertTrue(checked["memory_enabled"])
            self.assertTrue(checked["credential_present"])

            self.file.write_text(json.dumps({**expanded, "approved_scope": pending_route.grant}))
            enabled_route = read_route(self.root)
            self.assertTrue(enabled_route.enabled)
            self.assertTrue(enabled_route.memory_enabled)

        repo_root = Path(__file__).resolve().parents[2]
        for name, expected_calls, expected_cats in (
            ("live-route.example.json", 2, BASE_CATEGORIES),
            ("live-memory-route.example.json", 3, MEMORY_CATEGORIES),
        ):
            template = json.loads((repo_root / "m0" / name).read_text())
            self.assertFalse(template["enabled"])
            self.assertEqual(template["approved_scope"], "")
            self.assertEqual(template["service"], "")
            self.assertEqual(template["endpoint"], "")
            self.assertEqual(template["model"], "")
            self.assertEqual(template["max_calls"], expected_calls)
            self.assertEqual(template["data_categories"], expected_cats)

    def test_four_grants_and_unnamed_protocol_retirement(self):
        endpoint = SimpleNamespace(server_port=9527)
        grants = []
        for cats, memory, persona in ((BASE_CATEGORIES, False, False), (MEMORY_CATEGORIES, True, False),
                                      (PERSONA_CATEGORIES, False, True), (COMBINED_CATEGORIES, True, True)):
            cfg = configure(self.root, endpoint, categories=cats)
            with patch.dict(os.environ, {cfg["credential_ref"]: "synthetic-key"}):
                live = read_route(self.root)
                grants.append(live.grant)
                self.assertEqual((live.memory_enabled, live.persona_enabled), (memory, persona))
                self.assertTrue(live.enabled)
                self.file.write_text(json.dumps({**cfg, "enabled": False}))
                disabled = read_route(self.root)
                self.assertEqual(disabled.grant, live.grant)
                status = disabled.categories_status(disabled.enabled, disabled.remaining(self.store.db))
                self.assertFalse(status["memory_available"] or status["persona_available"])
                for other in (BASE_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES):
                    if other != cats:
                        self.file.write_text(json.dumps({**cfg, "data_categories": other}))
                        self.assertEqual(read_route(self.root).state, "approval_required")
        self.assertEqual(len(set(grants)), 4)
        for version in (1, 2):
            old = {k: v for k, v in cfg.items() if k not in ("reply_schema", "role_schema")}
            self.file.write_text(json.dumps(dict(old, version=version)))
            self.stopped("natural_chat_required")
            self.assertFalse(read_route(self.root).enabled)

    def test_modes_conflict_at_both_entry_points(self):
        for command in ("start", "_core"):
            for option in ("--persona-context", "--social-context", "--cognitive-context-preview",
                           "--perception-preview", "--fixture-faults", "--emotion-test-windows"):
                with self.subTest(command=command, option=option), self.assertRaisesRegex(ProtocolError, "conflicting"):
                    asyncio.run(main(parser().parse_args(["--state", str(self.root), command,
                                                          "--adapter", "live", option])))


if __name__ == "__main__":
    unittest.main()
