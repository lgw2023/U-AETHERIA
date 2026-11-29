"""Check the private pack recipe against the independently registered C03 routes without originals."""
import unittest

from aetheria_m0.outfits import package
from base_expressions import DIGEST, IDS, LIMIT, recipe
from pet import qiguang_sample as sample
from work_motion import digest


class ExpressionRecipeTests(unittest.TestCase):
    def test_exact_full_body_sources(self):
        index, _, routes, _ = sample._recipe()
        assets = {asset["id"]: asset for asset in index["assets"]}
        spec = recipe()
        self.assertEqual(digest(spec), DIGEST)
        self.assertEqual(spec["dependency"], package("base"))
        self.assertEqual([r["id"] for r in spec["entries"]], list(IDS))
        for entry in spec["entries"]:
            self.assertEqual(entry["route"], "full/" + entry["id"])
            source = assets[routes[entry["route"]]]
            self.assertEqual((entry["source_id"], entry["filename"], entry["sha256"], entry["bytes"]),
                             (source["id"], source["filename"], source["sha256"], source["bytes"]))
        self.assertEqual(spec["entries"][1]["sha256"], package("base")["digest"])
        self.assertEqual(spec["entries"][6]["sha256"], "a95f205ef8415ee9625cd0896d4b0f0d0a3af654ab6e479ff502b7c1eacc2c34")
        self.assertLess(sum(entry["bytes"] for entry in spec["entries"]), LIMIT)
