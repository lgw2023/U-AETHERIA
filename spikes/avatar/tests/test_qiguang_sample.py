from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pet import qiguang_sample as sample


class QiguangSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = TemporaryDirectory(prefix="qiguang-sample-tests-", dir=sample.REPOSITORY.parent)
        cls.base = Path(cls.storage.name)
        cls.index, cls.source_checks = sample._load_review_index()
        cls.cycle, cls.timing_sha = sample.load_cycle()
        cls.routes = sample.route_index(cls.index, cls.cycle)
        cls.template = sample.prepare_synthetic(cls.base / "template")
        cls.template_manifest = sample.verify_sample(cls.template)

        # Exercise original-input plumbing using clearly synthetic test pixels.
        # Only this test process replaces indexed identities; production has no
        # index override option and always checks the recorded source bindings.
        cls.fixture_index = deepcopy(cls.index)
        original_by_id = {a["id"]: a for a in cls.index["assets"]}
        cls.fixture_roots = [cls.base / "fixture-a", cls.base / "fixture-b"]
        for root in cls.fixture_roots:
            root.mkdir()
        identities = {}
        for route, aid in cls.routes.items():
            identity = original_by_id[aid]["sha256"]
            if identity not in identities:
                size = sample.ORIGINAL_SIZE[route.split("/")[0]]
                identities[identity] = sample._synthetic_png(*size, len(identities))
        neutral = original_by_id["expression.E02"]["sha256"]
        written = set()
        for asset in cls.fixture_index["assets"]:
            old_identity = asset["sha256"]
            if old_identity not in identities:
                continue
            data = identities[old_identity]
            for record in (asset, *asset.get("aliases", [])):
                record.update(bytes=len(data), sha256=sha256(data).hexdigest())
            if old_identity not in written:
                name = "qiguang-master-c03-e02-raw.png" if old_identity == neutral else asset["filename"]
                (cls.fixture_roots[len(written) % 2] / name).write_bytes(data)
                written.add(old_identity)
        cls.by_id = {a["id"]: a for a in cls.fixture_index["assets"]}
        # P03 remains intentionally invalid: the complete R02 action does not
        # depend on this optional static comparison and must not read it.
        (cls.fixture_roots[0] / original_by_id["keypose.P03"]["filename"]).write_bytes(b"optional-test-only")

    @classmethod
    def tearDownClass(cls):
        cls.storage.cleanup()

    def setUp(self):
        self.workspace = TemporaryDirectory(dir=self.base)
        self.work = Path(self.workspace.name)
        self.addCleanup(self.workspace.cleanup)

    def copied_sample(self):
        path = self.work / "bundle"
        shutil.copytree(self.template.parent, path)
        return path / "sample.json"

    def write_manifest(self, path, document):
        path.write_text(json.dumps(document), encoding="utf-8")

    def copied_inputs(self):
        return [Path(shutil.copytree(root, self.work / root.name)) for root in self.fixture_roots]

    def fixture_load(self):
        return patch.object(sample, "_load_review_index", return_value=(self.fixture_index, self.source_checks))

    def test_real_source_bindings_and_scoped_semantic_routes(self):
        self.assertEqual(self.source_checks["status"], "passed")
        self.assertEqual((self.source_checks["source_records"], self.source_checks["field_bindings"]), (9, 162))
        self.assertEqual(len(self.routes), 43)
        self.assertEqual(self.routes["cycle/B02"], "book.B02")
        self.assertNotIn("cycle/P03", self.routes)
        self.assertNotIn("turnaround.B02", self.routes.values())
        self.assertEqual({r for r in self.routes if r.startswith("full/")}, {"full/" + e for e in sample.EXPRESSIONS})
        self.assertEqual({r for r in self.routes if r.startswith("half/")}, {"half/" + e for e in sample.EXPRESSIONS})

    def test_timing_is_imported_from_shared_source_with_budget_and_neutral_end(self):
        self.assertEqual(self.timing_sha, sha256(sample.TIMING_SOURCE.read_bytes()).hexdigest())
        self.assertEqual(len(self.cycle["segments"]), 32)
        self.assertEqual(self.cycle["total_ms"], 8360)
        self.assertEqual(sum(s["duration_ms"] for s in self.cycle["segments"]), 8360)
        self.assertEqual(self.cycle["segments"][-1], {
            "pose": "P00", "route": "cycle/P00", "phase": "idle-return", "duration_ms": 300})
        read = [s for s in self.cycle["segments"] if s["phase"] == "read"]
        self.assertEqual([(s["pose"], s["duration_ms"]) for s in read], [("B06", 1600)])
        self.assertEqual([s["duration_ms"] for s in self.cycle["segments"] if s["pose"] in ("M01", "M02")], [120, 120])

    def test_synthetic_bundle_is_explicit_decodable_and_deduplicated(self):
        manifest = self.template_manifest
        self.assertEqual(manifest["input_kind"], "synthetic")
        self.assertEqual(manifest["provenance"]["input_verification"]["original_files_read"], 0)
        self.assertEqual(len(manifest["assets"]), 43)
        self.assertEqual(len(list((self.template.parent / "images").iterdir())), 42)
        self.assertEqual(manifest["assets"]["full/E02"], manifest["assets"]["cycle/P00"])
        for route, entry in manifest["assets"].items():
            data = (self.template.parent / entry["path"]).read_bytes()
            self.assertEqual(sample.png_info(data), sample.SYNTHETIC_SIZE[route.split("/")[0]])
            self.assertEqual((len(data), sha256(data).hexdigest()), (entry["bytes"], entry["sha256"]))
        self.assertEqual(self.template.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.template.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(str(self.base), self.template.read_text())

    def test_original_branch_copies_verified_fixture_bytes_and_approved_neutral_alias(self):
        before = {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
                  for root in self.fixture_roots for p in root.iterdir()}
        with self.fixture_load():
            path = sample.prepare_sample(self.work / "original", self.fixture_roots)
            manifest = sample.verify_sample(path)
        self.assertEqual(manifest["input_kind"], "original")
        self.assertEqual(manifest["provenance"]["input_verification"]["files_read"], 42)
        for route, entry in manifest["assets"].items():
            expected = self.by_id[self.routes[route]]
            self.assertEqual((entry["bytes"], entry["sha256"]), (expected["bytes"], expected["sha256"]))
            self.assertEqual(sha256((path.parent / entry["path"]).read_bytes()).hexdigest(), expected["sha256"])
        after = {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
                 for root in self.fixture_roots for p in root.iterdir()}
        self.assertEqual(before, after)
        self.assertNotIn(str(self.base), path.read_text())

    def test_all_registered_neutral_names_can_supply_both_routes(self):
        roots = self.copied_inputs()
        current = next(p for root in roots for p in root.iterdir() if p.name == "qiguang-master-c03-e02-raw.png")
        names = [self.by_id["expression.E02"]["filename"],
                 *[a["filename"] for a in self.by_id["expression.E02"]["aliases"]],
                 self.by_id["keypose.P00"]["filename"]]
        for name in names:
            target = current.with_name(name)
            current.rename(target)
            current = target
            with self.subTest(name=name):
                inputs, receipt = sample._original_inputs(self.fixture_index, self.routes, roots)
                self.assertEqual(receipt["status"], "verified")
                self.assertEqual(inputs["expression.E02"], inputs["keypose.P00"])

    def test_missing_corrupt_or_conflicting_required_input_prevents_output(self):
        roots = self.copied_inputs()
        name = self.by_id["cycle-r02.M02"]["filename"]
        target = next(root / name for root in roots if (root / name).exists())
        data = target.read_bytes()
        with self.fixture_load():
            target.unlink()
            with self.assertRaisesRegex(sample.SampleError, "required originals"):
                sample.prepare_sample(self.work / "missing", roots)
            target.write_bytes(data + b"corruption")
            with self.assertRaisesRegex(sample.SampleError, "required originals"):
                sample.prepare_sample(self.work / "corrupt", roots)
            target.write_bytes(data)
            other = next(root for root in roots if root != target.parent)
            (other / name).write_bytes(b"conflicting registered name")
            with self.assertRaisesRegex(sample.SampleError, "required originals"):
                sample.prepare_sample(self.work / "conflict", roots)
        for name in ("missing", "corrupt", "conflict"):
            self.assertFalse((self.work / name).exists())

    def test_input_kind_output_scope_and_no_overwrite(self):
        for kwargs in ({}, {"asset_roots": self.fixture_roots, "synthetic": True}):
            with self.subTest(kwargs=tuple(kwargs)), self.assertRaisesRegex(sample.SampleError, "exactly one"):
                sample.prepare_sample(self.work / "unused", **kwargs)
        with self.assertRaisesRegex(sample.SampleError, "new directory"):
            sample.prepare_synthetic(self.template.parent)
        with self.assertRaisesRegex(sample.SampleError, "outside"):
            sample.prepare_synthetic(sample.REPOSITORY / "never-create-native-sample")
        with self.assertRaisesRegex(sample.SampleError, "separate"):
            sample.prepare_sample(self.fixture_roots[0] / "nested", self.fixture_roots)
        with self.assertRaisesRegex(sample.SampleError, "outside"):
            sample.prepare_sample(self.work / "outside", [sample.REPOSITORY])

    def test_symlinked_original_root_or_image_is_rejected(self):
        linked_root = self.work / "linked-root"
        linked_root.symlink_to(self.fixture_roots[0], target_is_directory=True)
        with self.assertRaisesRegex(sample.SampleError, "direct existing"):
            sample.prepare_sample(self.work / "no-root", [linked_root])
        roots = self.copied_inputs()
        name = self.by_id["cycle-r02.M02"]["filename"]
        target = next(root / name for root in roots if (root / name).exists())
        origin = next(root / name for root in self.fixture_roots if (root / name).exists())
        target.unlink()
        target.symlink_to(origin)
        with self.fixture_load(), self.assertRaisesRegex(sample.SampleError, "required originals"):
            sample.prepare_sample(self.work / "no-image", roots)

    def test_verifier_rejects_bad_hash_and_png_structure(self):
        path = self.copied_sample()
        document = deepcopy(self.template_manifest)
        entry = document["assets"]["half/E01"]
        image = path.parent / entry["path"]
        damaged = image.read_bytes()[:-1] + bytes([image.read_bytes()[-1] ^ 1])
        image.write_bytes(damaged)
        with self.assertRaisesRegex(sample.SampleError, "SHA-256"):
            sample.verify_sample(path)
        digest = sha256(damaged).hexdigest()
        entry.update(sha256=digest, path=f"images/{digest}.png")
        image.rename(path.parent / entry["path"])
        self.write_manifest(path, document)
        with self.assertRaisesRegex(sample.SampleError, "CRC"):
            sample.verify_sample(path)

    def test_verifier_rejects_mapping_timing_provenance_or_kind_substitution(self):
        path = self.copied_sample()
        for fault in ("route", "neutral", "expression", "duration", "timing-source", "input-kind"):
            document = deepcopy(self.template_manifest)
            if fault == "route":
                del document["assets"]["cycle/M02"]
            elif fault == "neutral":
                document["neutral"] = "full/E01"
            elif fault == "expression":
                document["expressions"]["half"]["E07"] = "half/E02"
            elif fault == "duration":
                document["cycle"]["segments"][8]["duration_ms"] = 121
            elif fault == "timing-source":
                document["provenance"]["timing_source"]["sha256"] = "0" * 64
            else:
                document["input_kind"] = "original"
                document["provenance"]["input_verification"] = {"status": "verified", "required_missing": 0}
            self.write_manifest(path, document)
            with self.subTest(fault=fault), self.assertRaises(sample.SampleError):
                sample.verify_sample(path)

    def test_verifier_rejects_traversal_symlinks_and_unlisted_image_files(self):
        path = self.copied_sample()
        for bad_path in ("../private.png", "/private.png", "images/../../private.png", "images\\private.png"):
            document = deepcopy(self.template_manifest)
            document["assets"]["half/E01"]["path"] = bad_path
            self.write_manifest(path, document)
            with self.subTest(path=bad_path), self.assertRaisesRegex(sample.SampleError, "content-addressed"):
                sample.verify_sample(path)
        self.write_manifest(path, self.template_manifest)
        entry = self.template_manifest["assets"]["half/E01"]
        image = path.parent / entry["path"]
        image.unlink()
        image.symlink_to(self.template.parent / entry["path"])
        with self.assertRaisesRegex(sample.SampleError, "symlink"):
            sample.verify_sample(path)
        image.unlink()
        shutil.copyfile(self.template.parent / entry["path"], image)
        (path.parent / "images" / "extra.png").write_bytes(b"unlisted")
        with self.assertRaisesRegex(sample.SampleError, "unexpected"):
            sample.verify_sample(path)

    def test_cli_requires_explicit_input_kind(self):
        script = sample.REPOSITORY / "spikes/avatar/pet/qiguang_sample.py"
        for flags in ([], ["--synthetic", "--asset-root", str(self.fixture_roots[0])]):
            result = subprocess.run([sys.executable, "-B", str(script), "prepare", "--output", str(self.work / "unused"), *flags],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((self.work / "unused").exists())


if __name__ == "__main__":
    unittest.main()
