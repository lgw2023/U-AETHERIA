from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pet.workshop_inputs import (REPOSITORY, asset_provenance, load_inputs,
                                 prepare_output, review_scenes)
from pet.workshop_visual_gallery import gallery
from workshop import CLIPS


class VisualInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.options, cls.media = load_inputs(synthetic=True)

    def test_fixture_has_distinct_frame_identities_and_native_source_sizes(self):
        stems = {step for _, steps, _ in CLIPS for step in steps}
        frames = {route: data for route, (data, _) in self.media.items()
                  if route.startswith("workshop/frame-")}
        self.assertEqual(len(frames), len(stems))
        self.assertEqual(len({sha256(data).hexdigest() for data in frames.values()}), len(stems))
        for route, data in frames.items():
            self.assertEqual(route, "workshop/frame-" + sha256(data).hexdigest())
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertIn(struct.unpack(">II", data[16:24]), ((229, 229), (256, 256)))
        self.assertEqual(struct.unpack(">II", self.media["workshop/expressions"][0][16:24]), (4000, 665))

    def test_scene_inventory_preserves_each_pose_duration_and_mirror(self):
        scenes = review_scenes(self.options)
        self.assertEqual(len(scenes), 41)
        self.assertEqual(len({row["id"] for row in scenes}), 41)
        self.assertEqual([row["name"] for row in scenes if row["kind"] == "expression"], self.options["expressions"])
        eating = [row for row in scenes if row.get("clip") == "休闲"]
        self.assertEqual([row["duration_ms"] for row in eating], [370, 360, 360, 3420])
        left = [row for row in scenes if row.get("clip") == "向左行走"]
        right = [row for row in scenes if row.get("clip") == "向右行走"]
        self.assertEqual([row["route"] for row in left], [row["route"] for row in right])
        self.assertTrue(all(row["mirror"] for row in left))
        self.assertFalse(any(row["mirror"] for row in right))

    def test_synthetic_review_uses_the_current_deepseek_presentation_profile(self):
        self.assertEqual(self.options["expression_crop"], [16, 82, 468, 552])
        rear = next(clip for clip in self.options["clips"] if clip["name"] == "向上行走")
        self.assertEqual(self.options["frame_drop_fraction"], {rear["frames"][1]: 20 / 256})
        self.assertEqual(rear["frames"][1], rear["frames"][3])

    def test_pack_is_explicit_and_incomplete_inputs_cannot_be_accepted(self):
        for args in ({}, {"pack": Path("unused"), "synthetic": True}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                load_inputs(**args)
        for fault in ("portrait", "board", "clip", "route", "timing", "mirror"):
            options, media = deepcopy(self.options), dict(self.media)
            portrait = media.pop("portrait")
            if fault == "portrait":
                portrait = None
            elif fault == "board":
                del media["workshop/expressions"]
            elif fault == "clip":
                options["clips"].pop()
            elif fault == "route":
                options["clips"][0]["frames"][0] = "missing"
            elif fault == "timing":
                options["clips"][0]["ms"] = [1]
            else:
                options["clips"][0]["mirror"] = not options["clips"][0]["mirror"]
            with self.subTest(fault=fault), patch("pet.workshop_inputs.read_portrait", return_value=portrait), \
                 patch("pet.workshop_inputs.read_workshop", return_value=(options, media)), \
                 self.assertRaises(ValueError):
                load_inputs(Path("audited-pack"))

    def test_provenance_has_hashes_and_no_source_filesystem_paths(self):
        evidence = asset_provenance(self.media)
        self.assertEqual(len(evidence), len(self.media))
        for row in evidence:
            self.assertEqual(set(row), {"route", "sha256", "size_bytes", "mime"})
            data, mime = self.media[row["route"]]
            self.assertEqual((row["sha256"], row["size_bytes"], row["mime"]),
                             (sha256(data).hexdigest(), len(data), mime))

    def test_output_reserves_a_private_new_directory_outside_repository(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            prepare_output(REPOSITORY / "review-output")
        with TemporaryDirectory(dir=REPOSITORY.parent) as temporary:
            output = prepare_output(Path(temporary) / "review")
            self.assertEqual(output.stat().st_mode & 0o777, 0o700)
            with self.assertRaises(FileExistsError):
                prepare_output(output)


class ReviewGallery(unittest.TestCase):
    def manifest(self):
        return {"source_kind": "synthetic", "generated_at": "2026-11-25T00:00:00+00:00",
                "assets": [], "scenes": [{"id": "idle", "kind": "idle", "name": "角色",
                "images": [{"file": "idle-1x-light.png", "render_scale": 1,
                            "background": "light", "width_px": 186, "height_px": 248}]}]}

    def test_generated_gallery_keeps_visual_review_pending_and_identifies_synthetic(self):
        page = gallery(self.manifest())
        self.assertIn("合成夹具", page)
        self.assertIn("离屏", page)
        payload = page.split('<script id="review-data" type="application/json">', 1)[1].split("</script>", 1)[0]
        review = json.loads(payload)
        self.assertEqual(review["visual_status"], "pending")
        self.assertEqual(review["scenes"][0]["status"], "pending")
        self.assertNotIn("https://", page)

    def test_labels_cannot_break_out_of_html_or_embedded_json(self):
        manifest = self.manifest()
        manifest["scenes"][0]["name"] = '</script><img src=x onerror="alert(1)">'
        page = gallery(manifest)
        self.assertNotIn('</script><img src=x', page)
        payload = page.split('<script id="review-data" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(payload)["scenes"][0]["name"], manifest["scenes"][0]["name"])

    def test_gallery_rejects_paths_and_non_png_filenames(self):
        for filename in ("../private.png", "/tmp/image.png", "image.svg", 'a.png" onerror="x'):
            manifest = self.manifest()
            manifest["scenes"][0]["images"][0]["file"] = filename
            with self.subTest(filename=filename), self.assertRaises(ValueError):
                gallery(manifest)


if __name__ == "__main__":
    unittest.main()
