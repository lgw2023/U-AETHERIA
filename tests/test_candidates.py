from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from PIL import Image

from scripts.deepseek_candidates import advance, disocclusion_scan, import_bundle, lid_scan
from scripts.fixtures import new_recipe, joint, part, save, source
from studio.compiler import compile_recipe, publish
from studio.io import digest, json_bytes, read_json


class CandidateRecovery(TestCase):
    def test_dense_probe_coverage(self):
        texture = Image.new("RGBA", (8, 8), "white")
        box = [8, 12, 16, 20]
        part = {"bounds": box}
        closed = np.ones((8, 8), dtype=np.float32)
        absent = np.zeros_like(closed)
        self.assertTrue(lid_scan(closed, closed * .5, closed)["passed"])
        self.assertFalse(lid_scan(closed, closed, closed)["passed"])
        self.assertFalse(lid_scan(closed, closed * .5, absent)["passed"])
        task = {"sweep": "eye"}
        passing = disocclusion_scan((32, 32), box, part, texture, closed, task, [12, 16])
        self.assertTrue(passing["passed"])
        self.assertGreater(passing["exposing_phases"], 0)
        self.assertFalse(disocclusion_scan((32, 32), box, part, texture, absent, task, [12, 16])["passed"])

    def test_failed_candidate_preserved_and_confirm_freeze_order(self):
        with TemporaryDirectory() as directory:
            parent = Path(directory)
            model = parent / "model"
            root = model / "input"
            root.mkdir(parents=True)
            recipe = new_recipe("sample", "sample", [32, 32])
            joint(recipe, "head", None, "neckPivot", [12, 16])
            part(recipe, "visible-eye", "iris", "head", "right")
            path = root / "visible-eye.png"
            reference = Image.new("RGBA", (32, 32))
            reference.paste((20, 30, 40, 255), (8, 12, 16, 20))
            reference.save(path)
            recipe["sources"]["visible-eye"] = source(path)
            save(root, recipe, reference)
            release = publish(compile_recipe(recipe, root), model / "packages")
            plan = {"package": release.name, "reference_sha256": recipe["sources"]["reference"]["sha256"],
                    "tasks": {"test-eye": {"occluder": "visible-eye", "files": ["half.png", "closed.png"],
                                           "mode": "lid", "box": [8, 12, 16, 20], "size": [8, 8]}}}
            (model / "binding-plan.json").write_bytes(json_bytes(plan))
            incoming = parent / "incoming"
            incoming.mkdir()

            def submit(half_alpha):
                for name, opacity in (("half.png", half_alpha), ("closed.png", 255)):
                    Image.new("RGBA", (8, 8), (100, 80, 50, opacity)).save(incoming / name)
                fields = dict(producer="synthetic", source="test run", license="CC0-1.0",
                              sha256={p.name: digest(p.read_bytes()) for p in incoming.iterdir()})
                return import_bundle(model, incoming, fields)

            rejected = submit(255)
            self.assertFalse(read_json((rejected / "validation.json").read_bytes())["passed"])
            self.assertEqual((rejected / "original-delivery/half.png").read_bytes(), (incoming / "half.png").read_bytes())
            with self.assertRaisesRegex(ValueError, "coverage"):
                advance(model, rejected.name, "confirmed", "tester", "negative fixture")
            candidate = submit(127)
            self.assertNotEqual(rejected, candidate)
            self.assertTrue(read_json((candidate / "validation.json").read_bytes())["passed"])
            self.assertEqual(candidate, submit(127))
            with self.assertRaisesRegex(ValueError, "confirmed before"):
                advance(model, candidate.name, "frozen", "tester", "out of order")
            advance(model, candidate.name, "confirmed", "tester", "synthetic pixels reviewed")
            advance(model, candidate.name, "frozen", "tester", "synthetic candidate accepted")
            self.assertEqual(read_json((candidate / "02-frozen.json").read_bytes())["previous_sha256"],
                             digest((candidate / "01-confirmed.json").read_bytes()))
            self.assertEqual((model / "packages/current").resolve(), release.resolve())
