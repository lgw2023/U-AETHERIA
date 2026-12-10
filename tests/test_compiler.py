from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
from unittest import TestCase
from zipfile import ZipFile

import numpy as np
from PIL import Image
from psd_tools import PSDImage

from studio.compiler import compile_recipe, publish
from studio.io import digest, json_bytes, read_json
from studio.pose import pose_frame, transforms
from studio.recipe import validate


ROOT = Path(__file__).resolve().parents[1]


def fixture(name="tall"):
    path = ROOT / "fixtures" / name
    return read_json((path / "recipe.json").read_bytes()), path


class CompilerChecks(TestCase):
    def test_contract_rejections(self):
        original, root = fixture()
        def set_part(r, key, value):
            r["parts"][1][key] = value
        mutations = {
            "nonexistent parent": lambda r: set_part(r, "parent", "no-parent"),
            "undefined behavior": lambda r: set_part(r, "behavior", "undefined"),
            "neutral opacity > 1": lambda r: set_part(r, "neutral_opacity", 4),
            "missing neckPivot": lambda r: r["anchors"].pop("neckPivot"),
            "unsupported schema": lambda r: r.update(schema_version=999),
            "false declaration": lambda r: r["declared_capabilities"].append("embodied"),
            "parent cycle": lambda r: r["joints"]["root"].update(parent="head"),
            "invalid anatomy side": lambda r: set_part(r, "side", "viewer-left"),
            "illegal weights": lambda r: set_part(r, "weights", {"head": 1.1, "root": -0.1}),
            "weights not normalized": lambda r: set_part(r, "weights", {"head": 0.6, "root": 0.2}),
            "nonfinite value": lambda r: r["parameters"]["turn"]["effects"][0].update(gain=float("nan")),
            "infinite value": lambda r: r["anchors"]["neckPivot"].update(point=[1, float("inf")]),
            "ambiguous draw order": lambda r: set_part(r, "z", r["parts"][0]["z"]),
            "mapping target invalid": lambda r: r["renderer_mappings"].update(
                langcore=dict(adapter_version="v1", status="candidate", channels={"undefined": "Angle"}, entrypoints={})),
            "mapping ambiguous": lambda r: r["renderer_mappings"].update(
                langcore=dict(adapter_version="v1", status="candidate",
                              channels={"turn": "Angle", "gaze": "Angle"}, entrypoints={})),
            "hidden source unconfirmed": lambda r: r["parts"][-1].update(hidden_source="unknown"),
            "occlusion cycle / order": lambda r: set_part(r, "occluded_by", ["coat"]),
            "no-op declared blink": lambda r: r["parameters"]["blink"].update(effects=[
                dict(target="coat", channel="x", gain=1)]),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                recipe = deepcopy(original)
                mutate(recipe)
                with self.assertRaises(ValueError):
                    compile_recipe(recipe, root)

    def test_strict_json(self):
        for invalid in (b'{"a": 1, "a": 2}', b'{"a": NaN}', b'{"a": Infinity}'):
            with self.assertRaises(ValueError):
                read_json(invalid)

    def test_bad_sidecar_and_source(self):
        recipe, source = fixture("wide")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for file in source.iterdir():
                (root / file.name).write_bytes(file.read_bytes())
            for payload in (b"broken", b"x\x9c\x03\x00\x00\x00\x00\x01"):
                (root / "alpha.bin").write_bytes(payload)
                recipe["sources"]["alpha"] = dict(recipe["sources"]["reference"], file="alpha.bin",
                                                   sha256=digest(payload))
                recipe["transparent_rgb"] = "alpha"
                with self.assertRaisesRegex(ValueError, "transparent RGB"):
                    compile_recipe(recipe, root)
            recipe.pop("transparent_rgb")
            recipe["sources"].pop("alpha")
            (root / "WideBody.png").write_bytes(b"broken")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                compile_recipe(recipe, root)

    def test_visible_ownership_collision(self):
        recipe, root = fixture("wide")
        for part in recipe["parts"]:
            part["ownership"] = "exclusive"
        with self.assertRaisesRegex(ValueError, "duplicate visible ownership"):
            compile_recipe(recipe, root)

    def test_zip_ingest_same_crops_and_path_rejection(self):
        recipe, source = fixture("wide")
        baseline = compile_recipe(recipe, source)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "textures.zip"
            with ZipFile(archive, "w") as z:
                for item in recipe["sources"].values():
                    z.writestr(item["file"], (source / item["file"]).read_bytes())
            def use_zip():
                checksum = digest(archive.read_bytes())
                for item in recipe["sources"].values():
                    member = item.get("member", item["file"])
                    item.update(file=archive.name, member=member,
                                sha256=checksum, member_sha256=digest((source / member).read_bytes()))
            use_zip()
            compiled = compile_recipe(recipe, root)
            for name, data in baseline.items():
                if name.endswith(".png"):
                    self.assertEqual(data, compiled[name], name)
            with ZipFile(archive, "a") as z:
                z.writestr("../escape.png", b"bad")
            use_zip()
            with self.assertRaisesRegex(ValueError, "unsafe relative path"):
                compile_recipe(recipe, root)

    def test_psd_ingest_same_crop(self):
        recipe, root = fixture("wide")
        baseline = compile_recipe(recipe, root)
        source = recipe["sources"]["WideBody"]
        with TemporaryDirectory() as directory:
            target = Path(directory)
            for file in root.iterdir():
                (target / file.name).write_bytes(file.read_bytes())
            with Image.open(root / source["file"]) as layer_image:
                doc = PSDImage.new("RGBA", (216, 96))
                x, y = source["offset"]
                doc.create_pixel_layer(layer_image, name="body pixels", left=x, top=y)
                file = target / "layered.psd"
                doc.save(file)
                source.update(file=file.name, sha256=digest(file.read_bytes()), layer="body pixels",
                              rgba_sha256=digest(layer_image.tobytes()))
            compiled = compile_recipe(recipe, target)
            self.assertEqual(baseline["layers/WideBody.png"], compiled["layers/WideBody.png"])

    def test_fk_and_weights_affect_evaluation(self):
        recipe, root = fixture()
        packed = compile_recipe(recipe, root)
        parts = read_json(packed["geometry.json"])["parts"]
        head = next(i for i, part in enumerate(parts) if part["id"] == "face")
        chain = next(i for i, part in enumerate(parts) if part["id"] == "chain")
        baseline = list(transforms(recipe, validate(recipe), parts, {"turn": 1}))
        recipe["joints"]["pendant"]["parent"] = "root"
        reparented = list(transforms(recipe, validate(recipe), parts, {"turn": 1}))
        self.assertFalse(np.allclose(baseline[chain][0], reparented[chain][0]))
        recipe["parts"][head]["weights"] = {"head": 1}
        changed_pack = compile_recipe(recipe, root)
        self.assertNotEqual(packed["poses/head-tilt.png"], changed_pack["poses/head-tilt.png"])

    def test_preserve_transparent_rgb(self):
        recipe, orig = fixture("wide")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for file in orig.iterdir():
                (root / file.name).write_bytes(file.read_bytes())
            file = root / "reference.png"
            with Image.open(file) as image:
                ref = image.copy()
            ref.putpixel((0, 0), (83, 119, 203, 0))
            ref.save(file)
            recipe["sources"]["reference"]["sha256"] = digest(file.read_bytes())
            compiled = compile_recipe(recipe, root)
            with Image.open(BytesIO(compiled["neutral.png"])) as output:
                self.assertEqual(output.getpixel((0, 0)), (83, 119, 203, 0))

    def test_determinism_and_publication_interruption(self):
        recipe, root = fixture("wide")
        with TemporaryDirectory() as left, TemporaryDirectory() as right:
            first = compile_recipe(recipe, root)
            second = compile_recipe(read_json(json_bytes(recipe)), root)
            self.assertEqual(first, second)
            a = publish(first, left)
            b = publish(second, right)
            self.assertEqual(a.name, b.name)
            self.assertEqual((Path(left) / "current").resolve(), a.resolve())
            recipe["package_version"] = "1.0.1"
            altered = compile_recipe(recipe, root)
            def interrupt():
                raise InterruptedError("publication stopped before switch")
            with self.assertRaises(InterruptedError):
                publish(altered, left, before_switch=interrupt)
            self.assertEqual((Path(left) / "current").resolve(), a.resolve())
            new = publish(altered, left)
            self.assertEqual((Path(left) / "current").resolve(), new.resolve())
            (new / "report.json").write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "published package damaged"):
                publish(altered, left)

    def test_hard_exit_keeps_last_complete_release(self):
        recipe, source = fixture("wide")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            prior = publish(compile_recipe(recipe, source), root)
            command = """
import os, sys
from pathlib import Path
from studio.compiler import compile_recipe, publish
from studio.io import read_json
source = Path(sys.argv[1])
recipe = read_json((source / "recipe.json").read_bytes())
recipe["package_version"] = "2.0.0"
publish(compile_recipe(recipe, source), sys.argv[2], before_switch=lambda: os._exit(71))
"""
            result = subprocess.run([sys.executable, "-c", command, str(source), str(root)], cwd=ROOT)
            self.assertEqual(result.returncode, 71)
            self.assertEqual((root / "current").resolve(), prior.resolve())
            recipe["package_version"] = "2.0.0"
            retry = publish(compile_recipe(recipe, source), root)
            self.assertEqual((root / "current").resolve(), retry.resolve())

    def test_zero_diff_both_proportions(self):
        for name in ("wide", "tall"):
            with self.subTest(body=name):
                recipe, root = fixture(name)
                report = read_json(compile_recipe(recipe, root)["report.json"])
                self.assertEqual(report["comparison"]["rgba_different"], 0)
                self.assertEqual(report["comparison"]["unowned_reference"], 0)
                self.assertEqual(set(report["proven_capabilities"]), set(recipe["declared_capabilities"]))


class SemanticChecks(TestCase):
    def test_remote_false_positives(self):
        original, root = fixture()
        cases = [
            ("blink", [("lid-l", "x", 3), ("lid-r", "x", 3), ("coat", "x", 3)], "blink"),
            ("gaze", [("root", "x", 3)], "gaze"),
            ("breath", [("coat", "scale_x", -1)], "singular or folded"),
            ("blink", [("lid-l", "opacity", 1), ("lid-r", "x", 3)], "blink"),
        ]
        for parameter, effects, error in cases:
            with self.subTest(parameter=parameter, effects=effects):
                recipe = deepcopy(original)
                recipe["parameters"][parameter]["effects"] = [
                    dict(target=target, channel=channel, gain=gain) for target, channel, gain in effects
                ]
                with self.assertRaisesRegex(ValueError, error):
                    compile_recipe(recipe, root)

    def test_out_of_aperture_and_invisible_target(self):
        recipe, root = fixture()
        for effect in recipe["parameters"]["gaze"]["effects"]:
            effect["gain"] = 16
        with self.assertRaisesRegex(ValueError, "gaze"):
            compile_recipe(recipe, root)
        recipe, root = fixture()
        for i, part in enumerate(recipe["parts"]):
            if part["semantic"] == "lid":
                part["z"] = -20 + i
        with self.assertRaisesRegex(ValueError, "blink"):
            compile_recipe(recipe, root)

    def test_combined_and_weighted_folds(self):
        recipe, root = fixture()
        recipe["parameters"]["compression"] = dict(range=[0, 1],
                                                   effects=[dict(target="coat", channel="scale_x", gain=-.98)])
        with self.assertRaisesRegex(ValueError, "parameter envelope"):
            compile_recipe(recipe, root)
        recipe, root = fixture()
        recipe["parts"][1]["weights"] = {"root": .5, "head": .5}
        recipe["parameters"]["turn"]["effects"][0]["gain"] = 360
        with self.assertRaisesRegex(ValueError, "singular or folded transform: face"):
            compile_recipe(recipe, root)

    def test_runtime_contract_and_generation(self):
        from studio.realtime import FrameGate, Timeline

        recipe, root = fixture()
        geometry = read_json(compile_recipe(recipe, root)["geometry.json"])
        time = .173
        timeline = Timeline(recipe, geometry, {"turn": [(0, 0), (.25, .8)],
                                               "blink-left": [(0, 0), (.4, 1)],
                                               "gaze-right": [(0, 0), (.4, -1)]})
        self.assertEqual(timeline.sample(time, mesh_targets=True), timeline.sample(time, mesh_targets=True))
        for invalid in (float("nan"), float("inf"), -1, True):
            with self.assertRaises(ValueError):
                timeline.sample(invalid)
        for inputs in ({"turn": float("nan")}, {"turn": float("inf")}, {"turn": True}, {"unknown": 0}):
            with self.assertRaises(ValueError):
                list(transforms(recipe, geometry["joint_order"], geometry["parts"], inputs))
        neutral = {p["id"]: p for p in timeline.sample(0, mesh_targets=True)["parts"]}
        frame = {p["id"]: p for p in timeline.sample(time, mesh_targets=True)["parts"]}
        self.assertNotEqual(frame["chain"]["vertices"], neutral["chain"]["vertices"])
        self.assertGreater(frame["lid-l"]["opacity"], 0)
        self.assertEqual(frame["lid-r"]["opacity"], 0)
        gate = FrameGate()
        gate.start()
        old = gate.issue()
        current = gate.issue()
        self.assertFalse(gate.accept(old))
        self.assertTrue(gate.accept(current))
        self.assertFalse(gate.accept(current))
        stopped = gate.issue()
        gate.stop()
        self.assertIsNone(gate.issue())
        self.assertFalse(gate.accept(stopped))
        gate.start()
        self.assertFalse(gate.accept(stopped))
        self.assertTrue(gate.accept(gate.issue()))

    def test_sparse_deformation_compiles_and_keeps_neutral(self):
        recipe, root = fixture()
        baseline = compile_recipe(recipe, root)
        part = next(part for part in recipe["parts"] if part["id"] == "chain")
        part["mesh"] = [2, 2]
        part["deformation"] = dict(version=1, max_offset_px=4,
                                   controls={"bend": [dict(vertex=3, offset=[3, 0])]})
        recipe["parameters"]["bend"] = dict(range=[-2, 2], effects=[])
        files = compile_recipe(recipe, root)
        self.assertEqual(files["neutral.png"], baseline["neutral.png"])
        self.assertEqual(files["layers/chain.png"], baseline["layers/chain.png"])
        geo = read_json(files["geometry.json"])
        before = pose_frame(recipe, geo["joint_order"], geo["parts"], {})
        after = pose_frame(recipe, geo["joint_order"], geo["parts"], {"bend": 1})
        neutral = next(p for p in before["parts"] if p["id"] == "chain")
        bent = next(p for p in after["parts"] if p["id"] == "chain")
        self.assertEqual(neutral["matrix"], bent["matrix"])
        self.assertEqual(neutral["vertices"][:3], bent["vertices"][:3])
        self.assertAlmostEqual(bent["vertices"][3][0] - neutral["vertices"][3][0], 3)
        with self.assertRaisesRegex(ValueError, "mesh exceeds displacement limit"):
            pose_frame(recipe, geo["joint_order"], geo["parts"], {"bend": 2})
