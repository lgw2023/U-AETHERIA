from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pet import feiyu_sample as sample


TINY = {"q": (48, 64), "q-half": (48, 56), "portrait": (40, 72), "portrait-half": (40, 52)}
SIDE_FRAMES = [
    "walk/side-near-forward", "walk/side-near-half", "walk/side-far-lift", "walk/side-far-half",
    "walk/side-far-forward", "walk/side-far-half", "walk/side-near-lift", "walk/side-near-half",
]


class FeiyuSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = TemporaryDirectory(prefix="feiyu-sample-tests-", dir=sample.REPOSITORY.parent)
        cls.base = Path(cls.storage.name)

    @classmethod
    def tearDownClass(cls):
        cls.storage.cleanup()

    def setUp(self):
        self.workspace = TemporaryDirectory(dir=self.base)
        self.work = Path(self.workspace.name)
        self.addCleanup(self.workspace.cleanup)

    def test_catalog_locks_masters_aliases_and_review_anchors(self):
        catalog = sample.load_catalog()
        self.assertEqual(catalog["routes"]["full/E02"], sample.Q_MASTER)
        self.assertEqual(catalog["routes"]["portrait/E02"], sample.P_MASTER)
        self.assertEqual(catalog["routes"]["q/front"], catalog["routes"]["full/E02"])
        self.assertEqual(catalog["routes"]["q/side"],
                         "547efb77f108e2e161d34e29c6a52b4b8b7fd27d2bdfb955818770533835fcd6")
        self.assertEqual(catalog["routes"]["q/back"],
                         "a5936331f904df2236a88f253d7a4e0bc34e1311cb327b4f62b4b6cbbed42bb9")
        self.assertEqual(catalog["files"]["feiyu-q-e02.png"], catalog["files"]["feiyu-q-c01.png"])
        self.assertEqual(catalog["files"]["feiyu-p-e02.png"], catalog["files"]["feiyu-p-c01.png"])
        self.assertEqual(len(catalog["routes"]), 54)
        self.assertEqual(len(set(catalog["routes"].values())), 53)
        self.assertEqual(len(catalog["files"]), 55)
        self.assertEqual(sample.FORM_SIZE["q"], (1086, 1448))
        self.assertEqual(sample.FORM_SIZE["q-half"], (1086, 1260))
        self.assertEqual(sample.FORM_SIZE["portrait"], (1152, 2048))
        self.assertEqual(sample.FORM_SIZE["portrait-half"], (1152, 1460))
        text = Path(sample.__file__).read_text(encoding="utf-8")
        self.assertNotIn("avatar-workshop-asset-rights-audit", text)
        self.assertNotIn("AI角色素材精选", text)

    def test_clips_flip_only_walk_right_and_keep_deepseek_eat_timing(self):
        clips, _digest = sample.load_clips()
        by_name = {clip["name"]: clip for clip in clips}
        left, right = by_name["向左行走"], by_name["向右行走"]
        self.assertFalse(left["mirror"])
        self.assertTrue(right["mirror"])
        self.assertEqual([frame["route"] for frame in left["frames"]], SIDE_FRAMES)
        self.assertEqual(left["frames"], right["frames"])
        self.assertEqual(left["rest"], "q/side")
        self.assertEqual(tuple(frame["duration_ms"] for frame in by_name["休闲"]["frames"]),
                         (370, 360, 360, 3420))
        self.assertEqual(by_name["休闲"]["rest"], "full/E02")
        self.assertEqual([frame["route"] for frame in by_name["向下行走"]["frames"]],
                         ["walk/front-left", "full/E02", "walk/front-right", "full/E02"])
        self.assertEqual(by_name["向上行走"]["rest"], "q/back")
        self.assertEqual([frame["route"] for frame in by_name["工作"]["frames"]],
                         ["work/01", "work/02", "work/03"])
        self.assertEqual(by_name["工作"]["rest"], "work/04")
        self.assertEqual([frame["duration_ms"] for frame in by_name["等待确认"]["frames"]], [0])
        self.assertEqual([item["pixels_low"] for item in sample.RETAINED if "pixels_low" in item], [26, 10])

    def test_synthetic_bundle_is_deduplicated_and_outside_the_repository(self):
        path = sample.prepare_synthetic(self.work / "synthetic")
        manifest = sample.verify_sample(path)
        self.assertEqual(manifest["input_kind"], "synthetic")
        self.assertEqual(manifest["facing"], {"side_source": "left", "walk_left": "original",
                                               "walk_right": "horizontal-flip"})
        names = {clip["name"]: clip for clip in manifest["clips"]}
        self.assertFalse(names["向左行走"]["mirror"])
        self.assertTrue(names["向右行走"]["mirror"])
        self.assertEqual(manifest["assets"]["q/front"], manifest["assets"]["full/E02"])
        self.assertEqual(len(manifest["assets"]), 54)
        self.assertEqual(len(list((path.parent / "images").iterdir())), 53)
        self.assertNotIn(str(self.base), path.read_text(encoding="utf-8"))
        self.assertFalse(path.parent.is_relative_to(sample.REPOSITORY))

    def _miniatures(self):
        blobs = {}
        rows = []
        for row in sample.CATALOG:
            if row[3] not in blobs:
                blobs[row[3]] = sample._synthetic_png(*TINY[row[1]], len(blobs))
            data = blobs[row[3]]
            rows.append((row[0], row[1], row[2], sha256(data).hexdigest(), len(data), *row[5:]))
        by_old = {old: sha256(data).hexdigest() for old, data in blobs.items()}
        return rows, blobs, by_old

    def _write_roots(self, rows, blobs, by_old):
        plain, halves = self.work / "plain", self.work / "halves"
        plain.mkdir()
        halves.mkdir()
        nested = plain / "nested"
        nested.mkdir()
        by_hash = {sha256(data).hexdigest(): data for data in blobs.values()}
        for row in rows:
            target = halves if "half" in row[2] else plain
            (target / row[2]).write_bytes(by_hash[row[3]])
            if len(row) == 6:
                (plain / row[5]).write_bytes(by_hash[row[3]])
        (nested / "feiyu-q-e01.png").write_bytes(b"not-a-direct-child")
        return plain, halves

    def test_original_fixture_copies_bytes_without_flipping_side_frames(self):
        rows, blobs, by_old = self._miniatures()
        plain, halves = self._write_roots(rows, blobs, by_old)
        before = {path.name: sha256(path.read_bytes()).hexdigest()
                  for root in (plain, halves) for path in root.iterdir() if path.is_file()}
        with patch.multiple(sample, CATALOG=tuple(rows), FORM_SIZE=TINY,
                            Q_MASTER=by_old[sample.Q_MASTER], P_MASTER=by_old[sample.P_MASTER]):
            path = sample.prepare_sample(self.work / "original", [plain, halves])
            manifest = sample.verify_sample(path)
        after = {path.name: sha256(path.read_bytes()).hexdigest()
                 for root in (plain, halves) for path in root.iterdir() if path.is_file()}
        self.assertEqual(before, after)
        entry = manifest["assets"]["walk/side-near-forward"]
        self.assertEqual((path.parent / entry["path"]).read_bytes(),
                         (plain / "feiyu-q-walk-side-near-forward.png").read_bytes())
        self.assertFalse(manifest["clips"][[clip["name"] for clip in manifest["clips"]].index("向左行走")]["mirror"])
        self.assertTrue(manifest["clips"][[clip["name"] for clip in manifest["clips"]].index("向右行走")]["mirror"])
        self.assertEqual(manifest["provenance"]["input_verification"]["files_read"], 55)
        self.assertEqual(manifest["provenance"]["original_files_modified"], False)
        self.assertEqual(manifest["provenance"]["audit_json_modified"], False)
        self.assertEqual(manifest["provenance"]["workshop_pack_modified"], False)

    def test_missing_alias_or_wrong_bytes_leave_no_output(self):
        rows, blobs, by_old = self._miniatures()
        plain, halves = self._write_roots(rows, blobs, by_old)
        (plain / "feiyu-q-c01.png").unlink()
        output = self.work / "missing"
        with patch.multiple(sample, CATALOG=tuple(rows), FORM_SIZE=TINY,
                            Q_MASTER=by_old[sample.Q_MASTER], P_MASTER=by_old[sample.P_MASTER]):
            with self.assertRaises(sample.SampleError):
                sample.prepare_sample(output, [plain, halves])
        self.assertFalse(output.exists())
        (plain / "feiyu-q-c01.png").write_bytes((plain / "feiyu-q-e02.png").read_bytes())
        (plain / "feiyu-q-e01.png").write_bytes((plain / "feiyu-q-e03.png").read_bytes())
        with patch.multiple(sample, CATALOG=tuple(rows), FORM_SIZE=TINY,
                            Q_MASTER=by_old[sample.Q_MASTER], P_MASTER=by_old[sample.P_MASTER]):
            with self.assertRaises(sample.SampleError):
                sample.prepare_sample(output, [plain, halves])
        self.assertFalse(output.exists())

    def test_duplicate_filename_and_repository_output_are_refused(self):
        rows, blobs, by_old = self._miniatures()
        plain, halves = self._write_roots(rows, blobs, by_old)
        extra = self.work / "extra"
        shutil.copytree(plain, extra)
        output = self.work / "duplicate"
        with patch.multiple(sample, CATALOG=tuple(rows), FORM_SIZE=TINY,
                            Q_MASTER=by_old[sample.Q_MASTER], P_MASTER=by_old[sample.P_MASTER]):
            with self.assertRaises(sample.SampleError):
                sample.prepare_sample(output, [plain, halves, extra])
        self.assertFalse(output.exists())
        with self.assertRaises(sample.SampleError):
            sample.prepare_synthetic(sample.REPOSITORY / "spikes/avatar/pet/_feiyu_sample_refused")
        self.assertFalse((sample.REPOSITORY / "spikes/avatar/pet/_feiyu_sample_refused").exists())

    def test_tampered_mirror_fails_verification(self):
        path = sample.prepare_synthetic(self.work / "tamper")
        document = json.loads(path.read_text(encoding="utf-8"))
        for clip in document["clips"]:
            if clip["name"] == "向左行走":
                clip["mirror"] = True
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(sample.SampleError):
            sample.verify_sample(path)
