"""Offline authorization and pre-spawn gates. These tests never instantiate DSH."""
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.__main__ import main, parser
from aetheria_m0.core import Core
from aetheria_m0.store import Store
from aetheria_m0.wire import ProtocolError
from m0.tests.live_integration import configure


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
        for field, value in (("endpoint", "https://example.org/anthropic"), ("model", "other-text"),
                             ("max_calls", 1), ("credential_ref", "AETHERIA_OTHER_KEY")):
            with self.subTest(field=field):
                self.file.write_text(json.dumps({**data, field: value}))
                self.stopped("approval_required")
        for field, value in (("endpoint", "http://example.org"), ("endpoint", "https://user@host"),
                             ("endpoint", "https://host?key=test"), ("provider", "unsupported"),
                             ("data_categories", ["memory"]), ("enabled", 1), ("max_output_tokens", 0),
                             ("credential_ref", "DEEPSEEK_API_KEY")):
            with self.subTest(field=field):
                self.file.write_text(json.dumps({**data, field: value}))
                self.stopped("invalid_configuration")

    def test_modes_conflict_at_both_entry_points(self):
        for command in ("start", "_core"):
            for option in ("--persona-context", "--social-context", "--cognitive-context-preview",
                           "--perception-preview", "--fixture-faults", "--emotion-test-windows"):
                with self.subTest(command=command, option=option), self.assertRaisesRegex(ProtocolError, "conflicting"):
                    asyncio.run(main(parser().parse_args(["--state", str(self.root), command,
                                                          "--adapter", "live", option])))
