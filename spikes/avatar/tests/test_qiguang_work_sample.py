from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pet import qiguang_work_sample as sample


class QiguangWorkSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.storage = TemporaryDirectory(prefix="qiguang-work-sample-tests-", dir=sample.REPOSITORY.parent)
        cls.base = Path(cls.storage.name)
        cls.index, cls.source_checks = sample._load_review_index()
        cls.sequence, cls.timing_sha = sample.load_sequence()
        cls.routes = {"work/" + p: "work." + p for p in sample.POSES}
        cls.template = sample.prepare_synthetic(cls.base / "template")
        cls.template_manifest = sample.verify_sample(cls.template)

        # Only these unit tests substitute indexed identities, so they can test
        # original-intake plumbing with generated pixels and no private art.
        # The production CLI has no index override and binds the accepted report.
        cls.fixture_index = deepcopy(cls.index)
        cls.fixture_roots = [cls.base / "input-a", cls.base / "input-b"]
        for root in cls.fixture_roots:
            root.mkdir()
        for seed, asset in enumerate(cls.fixture_index["assets"]):
            data = sample._synthetic_png(*sample.ORIGINAL_SIZE, seed + 10)
            asset.update(bytes=len(data), sha256=sha256(data).hexdigest())
            (cls.fixture_roots[seed % 2] / asset["filename"]).write_bytes(data)

    @classmethod
    def tearDownClass(cls):
        cls.storage.cleanup()

    def setUp(self):
        self.storage = TemporaryDirectory(dir=self.base)
        self.work = Path(self.storage.name)
        self.addCleanup(self.storage.cleanup)

    def copied_sample(self, name="bundle"):
        return Path(shutil.copytree(self.template.parent, self.work / name)) / "sample.json"

    def copied_inputs(self):
        return [Path(shutil.copytree(root, self.work / root.name)) for root in self.fixture_roots]

    def fixture_load(self):
        return patch.object(sample, "_load_review_index", return_value=(self.fixture_index, self.source_checks))

    def save(self, path, manifest):
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def replace_image(self, path, manifest, data):
        entry = manifest["assets"]["work/WP04"]
        (path.parent / entry["path"]).unlink()
        digest = sha256(data).hexdigest()
        entry.update(path=f"images/{digest}.png", sha256=digest, bytes=len(data))
        (path.parent / entry["path"]).write_bytes(data)
        self.save(path, manifest)

    def test_index_binds_four_required_sources_to_the_accepted_report(self):
        self.assertEqual(self.source_checks, sample.SOURCE_CHECKS)
        self.assertEqual(self.index["counts"], {"semantic_assets": 4, "unique_sha256": 4})
        self.assertEqual(self.index["groups"][0]["assets"], ["work." + p for p in sample.POSES])
        source = json.loads((sample.REPOSITORY / sample.SOURCE_RECORD).read_text())
        for asset, record in zip(self.index["assets"], source["sources"]):
            self.assertEqual((asset["id"], asset["filename"], asset["bytes"], asset["sha256"]),
                             ("work." + record["id"], Path(record["file"]).name, record["bytes"], record["sha256"]))
        changed = deepcopy(self.index)
        changed["assets"][0]["sha256"] = "0" * 64
        path = self.work / "changed-index.json"
        self.save(path, changed)
        with patch.object(sample, "INDEX", path), self.assertRaisesRegex(sample.SampleError, "source bindings"):
            sample._load_review_index()

    def test_timing_uses_shared_export_and_distinct_stop_and_completion_endpoints(self):
        self.assertEqual(self.timing_sha, sha256(sample.TIMING_SOURCE.read_bytes()).hexdigest())
        self.assertEqual([(s["pose"], s["route"], s["phase"], s["duration_ms"])
                          for s in self.sequence["segments"]], [
            ("WP01", "work/WP01", "enter", 240), ("WP04", "work/WP04", "close", 240),
            ("WP05", "work/WP05", "turn-grip", 180), ("WP03", "work/WP03", "closed", 540)])
        self.assertEqual(self.sequence["total_ms"], 1200)
        self.assertEqual(self.template_manifest["control_policy"], {
            "entry": "work/WP01", "stop": "work/WP01", "complete": "work/WP03",
            "reduced": "work/WP03", "hidden": "cancel-and-keep-current", "pause_resume": False})
        source = {"segments": [{"pose": s["pose"], "phase": s["phase"], "durationMs": s["duration_ms"]}
                                for s in self.sequence["segments"]],
                  "totalMs": 1200, "resetPose": "WP01", "fallback": "WP03", "finalPose": "WP03"}
        for field, value in (("resetPose", "WP03"), ("fallback", "WP01"), ("totalMs", 1201)):
            changed = {**source, field: value}
            with self.subTest(field=field), patch.object(sample.subprocess, "run", return_value=
                    subprocess.CompletedProcess([], 0, stdout=json.dumps(changed))), self.assertRaises(sample.SampleError):
                sample.load_sequence()

    def test_synthetic_is_explicit_decodable_closed_and_tied_to_actual_git_head(self):
        manifest = self.template_manifest
        self.assertEqual(manifest["schema"], "qiguang-work-closing-sample/v1")
        self.assertEqual(manifest["source_commit"], subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=sample.REPOSITORY, text=True).strip())
        self.assertEqual(manifest["input_kind"], "synthetic")
        self.assertEqual(manifest["provenance"]["input_verification"], sample.SYNTHETIC_RECEIPT)
        self.assertEqual(set(manifest["assets"]), set(self.routes))
        self.assertEqual({p.name for p in self.template.parent.iterdir()}, {"sample.json", "images"})
        self.assertEqual(len(list((self.template.parent / "images").iterdir())), 4)
        for entry in manifest["assets"].values():
            data = (self.template.parent / entry["path"]).read_bytes()
            self.assertEqual(sample.png_info(data), (186, 248))
            self.assertEqual((len(data), sha256(data).hexdigest()), (entry["bytes"], entry["sha256"]))
        self.assertEqual(self.template.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.template.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(str(self.base), self.template.read_text())

    def test_original_intake_copies_verified_bytes_without_modifying_inputs(self):
        before = {p.name: sha256(p.read_bytes()).hexdigest() for r in self.fixture_roots for p in r.iterdir()}
        with self.fixture_load():
            path = sample.prepare_sample(self.work / "original", self.fixture_roots)
            manifest = sample.verify_sample(path)
        receipt = manifest["provenance"]["input_verification"]
        self.assertEqual(receipt["selected_groups"], ["work-closing"])
        self.assertEqual((receipt["files_read"], receipt["semantic_assets"], receipt["unique_sha256"]), (4, 4, 4))
        self.assertEqual(manifest["input_kind"], "original")
        for asset in self.fixture_index["assets"]:
            entry = manifest["assets"][asset["id"].replace(".", "/")]
            self.assertEqual((entry["bytes"], entry["sha256"]), (asset["bytes"], asset["sha256"]))
            self.assertEqual(sample.png_info((path.parent / entry["path"]).read_bytes()), sample.ORIGINAL_SIZE)
        self.assertEqual(before, {p.name: sha256(p.read_bytes()).hexdigest()
                                  for r in self.fixture_roots for p in r.iterdir()})

    def test_input_choice_is_required_and_unambiguous(self):
        for roots, synthetic in (([], False), (self.fixture_roots, True), ([], 1)):
            with self.subTest(roots=bool(roots), synthetic=synthetic), self.assertRaises(sample.SampleError):
                sample.prepare_sample(self.work / "invalid", roots, synthetic=synthetic)
        self.assertFalse((self.work / "invalid").exists())

    def test_missing_wrong_source_and_conflicting_inputs_leave_no_output(self):
        roots = self.copied_inputs()
        first = self.fixture_index["assets"][0]
        path = roots[0] / first["filename"]
        original = path.read_bytes()
        with self.fixture_load():
            path.unlink()
            with self.assertRaisesRegex(sample.SampleError, "required originals"):
                sample.prepare_sample(self.work / "missing", roots)
            path.write_bytes(sample._synthetic_png(*sample.ORIGINAL_SIZE, 25))
            with self.assertRaisesRegex(sample.SampleError, "required originals"):
                sample.prepare_sample(self.work / "wrong", roots)
            path.write_bytes(original)
            (roots[1] / first["filename"]).write_bytes(original + b"changed")
            with self.assertRaisesRegex(sample.SampleError, "required originals"):
                sample.prepare_sample(self.work / "conflict", roots)
        for name in ("missing", "wrong", "conflict"):
            self.assertFalse((self.work / name).exists())
        # The production binding rejects even valid full-size geometric PNGs.
        with self.assertRaisesRegex(sample.SampleError, "required originals"):
            sample.prepare_sample(self.work / "unapproved", self.fixture_roots)
        self.assertFalse((self.work / "unapproved").exists())

    def test_input_search_is_direct_and_ignores_unregistered_files(self):
        roots = self.copied_inputs()
        asset = self.fixture_index["assets"][0]
        path = roots[0] / asset["filename"]
        nested = roots[0] / "nested"
        nested.mkdir()
        path.rename(nested / path.name)
        (roots[0] / "unregistered.png").write_bytes(b"not-an-image")
        with self.fixture_load(), self.assertRaisesRegex(sample.SampleError, "required originals"):
            sample.prepare_sample(self.work / "nested-source", roots)
        (nested / path.name).rename(path)
        with self.fixture_load():
            result = sample.prepare_sample(self.work / "direct-source", roots)
            self.assertEqual(sample.verify_sample(result)["provenance"]["input_verification"]["files_read"], 4)

    def test_existing_repository_and_overlapping_output_paths_are_rejected(self):
        existing = self.work / "existing"
        existing.mkdir()
        marker = existing / "keep.txt"
        marker.write_text("untouched")
        for output, roots, synthetic in (
                (existing, [], True), (sample.REPOSITORY / "work-sample-test-output", [], True),
                (self.fixture_roots[0] / "inside-input", self.fixture_roots, False),
                (self.work / "missing-parent" / "output", [], True)):
            with self.subTest(output=output.name), self.assertRaises(sample.SampleError):
                sample.prepare_sample(output, roots, synthetic=synthetic)
        self.assertEqual(marker.read_text(), "untouched")
        self.assertFalse((self.work / "missing-parent").exists())
        alias = self.work / "input-alias"
        alias.symlink_to(self.fixture_roots[0], target_is_directory=True)
        with self.assertRaisesRegex(sample.SampleError, "direct existing"):
            sample.prepare_sample(self.work / "bad-alias", [alias])

    def test_registered_symlinks_and_nonregular_inputs_fail_before_intake(self):
        roots = self.copied_inputs()
        asset = self.fixture_index["assets"][0]
        path = roots[0] / asset["filename"]
        path.unlink()
        path.symlink_to(self.fixture_roots[0] / path.name)
        with self.fixture_load(), self.assertRaisesRegex(sample.SampleError, "symlinks"):
            sample.prepare_sample(self.work / "symlink-input", roots)
        path.unlink()
        os.mkfifo(path)
        with self.fixture_load(), self.assertRaisesRegex(sample.SampleError, "bounded regular"):
            sample.prepare_sample(self.work / "fifo-input", roots)
        self.assertFalse((self.work / "symlink-input").exists())
        self.assertFalse((self.work / "fifo-input").exists())

    def test_write_failure_removes_only_the_new_output(self):
        output = self.work / "failed-output"
        real_write = sample._write_new
        calls = 0

        def fail_second(path, data):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("test write failure")
            real_write(path, data)

        with patch.object(sample, "_write_new", side_effect=fail_second), self.assertRaises(sample.SampleError):
            sample.prepare_synthetic(output)
        self.assertEqual(calls, 2)
        self.assertFalse(output.exists())
        self.assertTrue(self.template.exists())

    def test_manifest_shape_routes_and_duplicate_keys_are_checked(self):
        mutations = [lambda m: m.update(schema="qiguang-native-sample/v1"),
                     lambda m: m.update(unexpected=True),
                     lambda m: m["assets"].pop("work/WP05"),
                     lambda m: m["assets"].update({"work/WP06": m["assets"]["work/WP03"]}),
                     lambda m: m["assets"]["work/WP01"].update(width=True),
                     lambda m: m.update(source_commit="declared-but-not-a-git-commit")]
        for number, mutation in enumerate(mutations):
            path = self.copied_sample(str(number))
            manifest = deepcopy(self.template_manifest)
            mutation(manifest)
            self.save(path, manifest)
            with self.subTest(number=number), self.assertRaises(sample.SampleError):
                sample.verify_sample(path)
        path = self.copied_sample("duplicate-key")
        path.write_text('{"schema":"ignored",' + path.read_text()[1:])
        with self.assertRaisesRegex(sample.SampleError, "duplicate JSON"):
            sample.verify_sample(path)

    def test_sequence_controls_and_provenance_tampering_are_rejected(self):
        mutations = [lambda m: m["sequence"]["segments"].reverse(),
                     lambda m: m["sequence"]["segments"][2].update(duration_ms=181),
                     lambda m: m["sequence"]["segments"][1].update(phase="closed"),
                     lambda m: m["sequence"].update(total_ms=1200.0),
                     lambda m: m["control_policy"].update(stop="work/WP03"),
                     lambda m: m["control_policy"].update(pause_resume=0),
                     lambda m: m["provenance"]["timing_source"].update(sha256="0" * 64),
                     lambda m: m["provenance"]["semantic_routes"].update({"work/WP04": "work.WP05"}),
                     lambda m: m["provenance"]["review_index"]["source_checks"].update(source_records=True),
                     lambda m: m["provenance"]["input_verification"].update(original_files_read=4)]
        for number, mutation in enumerate(mutations):
            path = self.copied_sample(str(number))
            manifest = deepcopy(self.template_manifest)
            mutation(manifest)
            self.save(path, manifest)
            with self.subTest(number=number), self.assertRaises(sample.SampleError):
                sample.verify_sample(path)

    def test_path_escape_and_symlinked_images_are_rejected(self):
        for number, bad_path in enumerate(("../outside.png", "/elsewhere/image.png", "images/renamed.png")):
            path = self.copied_sample(str(number))
            manifest = deepcopy(self.template_manifest)
            manifest["assets"]["work/WP01"]["path"] = bad_path
            self.save(path, manifest)
            with self.subTest(path=bad_path), self.assertRaisesRegex(sample.SampleError, "content-addressed"):
                sample.verify_sample(path)
        path = self.copied_sample("linked-file")
        entry = self.template_manifest["assets"]["work/WP01"]
        target = path.parent / entry["path"]
        target.unlink()
        target.symlink_to(self.template.parent / entry["path"])
        with self.assertRaisesRegex(sample.SampleError, "symlinks"):
            sample.verify_sample(path)
        path = self.copied_sample("linked-images")
        shutil.rmtree(path.parent / "images")
        (path.parent / "images").symlink_to(self.template.parent / "images", target_is_directory=True)
        with self.assertRaisesRegex(sample.SampleError, "direct directory"):
            sample.verify_sample(path)

    def test_inventory_rejects_extra_missing_and_aliased_images(self):
        for name, location in (("extra-root", "notes.txt"), ("extra-image", "images/unregistered.png")):
            path = self.copied_sample(name)
            (path.parent / location).write_text("unregistered")
            with self.subTest(name=name), self.assertRaisesRegex(sample.SampleError, "unexpected or missing"):
                sample.verify_sample(path)
        path = self.copied_sample("missing-image")
        (path.parent / self.template_manifest["assets"]["work/WP04"]["path"]).unlink()
        with self.assertRaises(sample.SampleError):
            sample.verify_sample(path)
        path = self.copied_sample("aliased-image")
        manifest = deepcopy(self.template_manifest)
        manifest["assets"]["work/WP04"] = manifest["assets"]["work/WP01"]
        self.save(path, manifest)
        with self.assertRaisesRegex(sample.SampleError, "four distinct"):
            sample.verify_sample(path)

    def test_png_decode_rejects_corruption_even_with_updated_hash_and_byte_count(self):
        valid = (self.template.parent / self.template_manifest["assets"]["work/WP04"]["path"]).read_bytes()
        invalid = [b"not-png", valid[:-1], valid[:-1] + bytes([valid[-1] ^ 1]),
                   sample._synthetic_png(10, 10, 40)]
        for number, data in enumerate(invalid):
            path = self.copied_sample(str(number))
            self.replace_image(path, deepcopy(self.template_manifest), data)
            with self.subTest(number=number), self.assertRaisesRegex(sample.SampleError, "PNG"):
                sample.verify_sample(path)

    def test_forged_complete_receipt_cannot_relabel_synthetic_as_original(self):
        path = self.copied_sample()
        manifest = deepcopy(self.template_manifest)
        manifest["input_kind"] = "original"
        receipt = {"status": "verified", "selected_groups": ["work-closing"], "semantic_assets": 4,
                   "required_semantic_assets": 4, "unique_sha256": 4, "roots_supplied": 1,
                   "files_checked": 4, "files_read": 4, "required_missing": 0,
                   "counts": {"verified": 4, "missing": 0, "mismatch": 0, "conflict": 0}, "results": []}
        for asset in self.index["assets"]:
            identity = {k: asset[k] for k in ("bytes", "sha256")}
            receipt["results"].append({"id": asset["id"], "required": True, "status": "verified",
                                       "expected": identity, "matches": [{"root": 1, "status": "read",
                                       "filename": asset["filename"], **identity}]})
        sample._verify_intake(receipt, self.index, self.routes)
        manifest["provenance"]["input_verification"] = receipt
        for entry in manifest["assets"].values():
            entry.update(width=1086, height=1448)
        self.save(path, manifest)
        with self.assertRaisesRegex(sample.SampleError, "original identity"):
            sample.verify_sample(path)

    def test_original_receipt_rejects_missing_duplicate_wrong_source_and_false_counts(self):
        receipt = sample._support._review_module().inspect_assets(self.fixture_index, self.fixture_roots, ["work-closing"])
        mutations = [lambda r: r["results"].pop(),
                     lambda r: r["results"][1].update(id=r["results"][0]["id"]),
                     lambda r: r["results"][0]["matches"][0].update(filename="renamed.png"),
                     lambda r: r["results"][0]["matches"][0].update(
                         bytes=float(r["results"][0]["matches"][0]["bytes"])),
                     lambda r: r["results"][0]["expected"].update(sha256="0" * 64),
                     lambda r: r.update(files_read=5),
                     lambda r: r.update(required_missing=False)]
        for number, mutation in enumerate(mutations):
            changed = deepcopy(receipt)
            mutation(changed)
            with self.subTest(number=number), self.assertRaises(sample.SampleError):
                sample._verify_intake(changed, self.fixture_index, self.routes)

    def test_cli_can_verify_and_reports_sanitized_failure(self):
        result = subprocess.run([sys.executable, str(Path(sample.__file__)), "verify", str(self.template)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((json.loads(result.stdout)["routes"], json.loads(result.stdout)["total_ms"]), (4, 1200))
        missing = self.work / "private-name" / "sample.json"
        result = subprocess.run([sys.executable, str(Path(sample.__file__)), "verify", str(missing)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["status"], "failed")
        self.assertNotIn(str(self.work), result.stderr)


if __name__ == "__main__":
    unittest.main()
