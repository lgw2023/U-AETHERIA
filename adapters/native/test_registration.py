"""Negative controls on a separate real mock Host. No invented first frame."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from aetheria_m0.outfits import C03, LEASE, PROFILE, package
from aetheria_m0.wire import RequestRejected
from .product import Product
from .registration import verify


class RegistrationTests(unittest.TestCase):
    def test_missing_asset(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.dict(os.environ, FACE=temp, MOTION_ROOT=temp, WAVE_PSD=temp):
                with self.assertRaises(FileNotFoundError):
                    verify([Path(temp) / "missing"] * 9)

    def test_lease_exclusion_and_pending(self):
        with tempfile.TemporaryDirectory() as temp:
            with Product(Path(temp), Path(os.environ["H"]), True, C03) as h:
                h.poll()
                self.assertFalse(h.identity)
                self.assertIsNone(h.outfit)
                ticket = h.pending
                scope = dict(character_id=h.primary, profile_id=PROFILE)
                self.assertTrue(h.ipc("outfit_inspect", **h.renderer)["pending"])
                workshop = dict(
                    **h.ids[0],
                    generation=1,
                    surface_id="a" * 64,
                    outfit_scope=dict(
                        character_id=h.primary,
                        renderer_lease=ticket["lease"],
                        active=None,
                    ),
                )
                self.assertRaisesRegex(
                    RequestRejected,
                    "stale_binding",
                    h.ipc,
                    "workshop_state",
                    **workshop,
                )
                for key, val in (
                    ("digest", package("work")["digest"]),
                    ("package_id", "qiguang-base"),
                    ("selection_id", "stale"),
                    ("binding_generation", 0),
                    ("lease", "old"),
                    ("core_epoch", "old"),
                ):
                    with self.subTest(invalid=key):
                        self.assertRaises(
                            RequestRejected,
                            h.ipc,
                            "outfit_frame",
                            **{**ticket, key: val},
                        )
                self.assertTrue(h.ipc("outfit_cancel", **ticket)["cancelled"])
                self.assertRaises(RequestRejected, h.ipc, "outfit_frame", **ticket)
                h.pending = None
                other = h.ipc("outfit_open", **scope)
                self.assertFalse(
                    h.ipc(
                        "outfit_watch",
                        **scope,
                        lease=ticket["lease"],
                        selection_id=None,
                    )["owned"]
                )
                self.assertRaises(
                    RequestRejected, h.ipc, "outfit_inspect", **h.renderer
                )
                other_lease = {k: other[k] for k in LEASE}
                self.assertTrue(h.ipc("outfit_retire", **other_lease)["retired"])
                wrong = dict(scope, character_id=h.ids[-1]["character_id"])
                opened = h.ipc("outfit_open", **wrong)
                peer = {k: opened[k] for k in LEASE}
                self.assertRaisesRegex(
                    RequestRejected,
                    "invalid_outfit",
                    h.ipc,
                    "outfit_begin",
                    **peer,
                    **C03,
                )
                self.assertTrue(h.ipc("outfit_retire", **peer)["retired"])
                self.assertIsNone(h.ipc("outfit_state", **scope)["active"])
