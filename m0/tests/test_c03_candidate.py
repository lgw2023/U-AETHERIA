"""The isolated mock registry cannot grant another character or a retired lease."""
from pathlib import Path
import json
import tempfile
import unittest

from aetheria_m0.identity import Rejected
from aetheria_m0.outfits import C03, LEASE, PROFILE, Outfits, package
from aetheria_m0.store import Store


class CandidateTests(unittest.TestCase):
    def test_offline_registration_and_replacement(self):
        db = Store(":memory:")
        self.addCleanup(db.close)
        primary, other = [db.identity.create({"display_name": n})["character_id"] for n in ("one", "two")]
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "c03-offline.json"
            path.write_text(json.dumps(dict(character_id=primary, package=C03)))
            self.assertRaises(Rejected, package, C03["outfit_id"])
            self.assertRaises(Rejected, Outfits(db, "regular").resolve, primary, C03["outfit_id"])
            outfits = Outfits(db, "mock", offline_registry=path)
            self.assertRaises(Rejected, outfits.resolve, other, C03["outfit_id"])
            scope = dict(character_id=primary, profile_id=PROFILE)
            first = outfits.command(dict(method="outfit_open", **scope))
            lease = {k: first[k] for k in LEASE}
            ticket = outfits.command(dict(method="outfit_begin", **lease, **C03))["ticket"]
            self.assertRaises(Rejected, outfits.command, dict(ticket, method="outfit_frame", digest=package("base")["digest"]))
            outfits.command(dict(method="outfit_frame", **ticket))
            self.assertTrue(outfits.authorize(primary, ticket, lease["lease"]))
            second = outfits.command(dict(method="outfit_open", **scope))
            self.assertFalse(outfits.authorize(primary, ticket, second["lease"]))
            self.assertRaises(Rejected, outfits.command, dict(method="outfit_frame", **ticket))
            path.unlink()
            self.assertRaises(Rejected, outfits.resolve, primary, C03["outfit_id"])
