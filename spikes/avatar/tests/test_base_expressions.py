"""Check the private pack recipe against the independently registered C03 routes without originals."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.outfits import package
from base_expressions import DIGEST, IDS, LIMIT, WORK_DIGEST, WORK_LIMIT, ExpressionPackage, recipe
from pet import qiguang_full_work_sample as work_sample, qiguang_sample as sample
from static_outfits import StaticPackages
from work_motion import digest


class ExpressionRecipeTests(unittest.TestCase):
    def test_open_existing_profile_without_art_production_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(sample, "INDEX", root / "offline-index.json"):
                pack = ExpressionPackage(StaticPackages(root / "static-packages"))
                self.assertEqual(digest(pack.spec), DIGEST)
                self.assertFalse(pack.path.exists())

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
            self.assertEqual(entry["name"], source["label_cn"].removesuffix("（第二稿）"))
            self.assertEqual((entry["source_id"], entry["filename"], entry["sha256"], entry["bytes"]),
                             (source["id"], source["filename"], source["sha256"], source["bytes"]))
        self.assertEqual(spec["entries"][1]["sha256"], package("base")["digest"])
        self.assertEqual(spec["entries"][6]["sha256"], "a95f205ef8415ee9625cd0896d4b0f0d0a3af654ab6e479ff502b7c1eacc2c34")
        self.assertLess(sum(entry["bytes"] for entry in spec["entries"]), LIMIT)

    def test_work_pack_matches_registered_originals_and_scopes_shared_ids(self):
        rows = work_sample.source_rows()
        with tempfile.TemporaryDirectory() as tmp:
            static = StaticPackages(Path(tmp) / "static-packages")
            with patch.object(work_sample, "INDEX", Path(tmp) / "offline-index.json"):
                work = ExpressionPackage(static, "work")
                base = ExpressionPackage(static)
            self.assertEqual(work.identity, WORK_DIGEST)
            self.assertEqual(work.spec["dependency"], package("work"))
            self.assertEqual(work.neutral, "W01")
            self.assertEqual([entry["id"] for entry in rows], ["W01", "E01", "E07"])
            self.assertEqual(work.limit, WORK_LIMIT)
            self.assertNotEqual(base.path, work.path)
            base_hashes = {entry["id"]: entry["sha256"] for entry in base.spec["entries"]}
            for entry, source in zip(work.spec["entries"], rows, strict=True):
                for key in ("id", "route", "filename", "bytes", "sha256"):
                    self.assertEqual(entry[key], source[key])
                self.assertNotEqual(entry["sha256"], base_hashes.get(entry["id"]))
            self.assertEqual(work.spec["entries"][0]["sha256"], package("work")["digest"])
