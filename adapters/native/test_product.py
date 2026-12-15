"""Supplementary Host IPC checks. No renderer or dialogue submission."""

import os
from pathlib import Path
import tempfile
import unittest
from .product import Product


class AuthorityTest(unittest.TestCase):
    def test_rebind_archival_restart(self):
        with tempfile.TemporaryDirectory() as root:
            with Product(Path(root), Path(os.environ["H"]), True) as h:
                h.poll()
                first = h.event
                old = h.body()
                self.assertEqual(
                    h.call("chat_submit", h.ids[1]), {"error": "stale_binding"}
                )
                self.assertIn("error", h.call("service_update", {}))
                h.call("chat_bind", h.ids[1])
                h.poll()
                self.assertGreater(
                    h.event["binding_generation"], first["binding_generation"]
                )
                self.assertGreater(h.event["generation"], first["generation"])
                self.assertEqual(
                    h.link.call("workshop_state", old), {"local_end": "retired_window"}
                )
                h.call("surface", dict(action="revoke"))
                h.poll()
                self.assertIsNone(h.identity)
                h.call("surface", dict(action="restore"))
                h.poll()
                self.assertGreater(
                    h.event["permission_version"], first["permission_version"]
                )
                h.call("surface", dict(action="disconnect"))
                h.poll()
                self.assertIsNone(h.identity)
                h.call("surface", dict(action="connect"))
                h.poll()
                self.assertNotEqual(h.event["core_epoch"], first["core_epoch"])
                self.assertIsNone(h.operation)
            self.assertFalse((h.state / "host.sock").exists())
