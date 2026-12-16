from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np

from studio.action_stage import ActionStage, encode, pixels, transfer, PREFIX
from studio.io import digest, json_bytes
from studio.model_edit import save


class TestActionStage(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pack = self.root / "fixture.json"
        self.rgb = np.array([[[80, 31, 120, 222], [10, 8, 6, 22]]], np.uint8)
        from base64 import b64decode
        tile = b64decode(encode(self.rgb)[len(PREFIX):])
        part = dict(id="pin", texture="layer", ownership="visible", occupied_pixels=2, bounds=[0, 0, 2, 1])
        files = {"layer": tile, "manifest.json": b"fixture", "geometry.json": json_bytes({"parts": [part]})}
        self.base = digest(files["manifest.json"])
        self.catalog = {self.base[:24]: dict(files=files)}
        self.variant = self.rgb.copy()
        self.variant[0, 0, :3] = [5, 110, 200]
        self.revision = dict(base=self.base, name="demo", selected="pin", format=1,
                             patches={"pin": encode(self.variant)[len(PREFIX):]})
        self.key = save(self.root / self.base, self.revision)
        self.map = {"pin": b64encode(np.array([[1, 0]], "<u4").tobytes()).decode()}
        padded = np.pad(self.rgb, ((1, 0), (1, 0), (0, 0)))
        rig = dict(model={"textures": {"pin": encode(padded)}}, left={"original": encode(self.rgb)})
        self.config = dict(format=1, rig=rig, slots={"pin": [1, 1]}, base=self.base, maps={"left": self.map})

    def build(self):
        self.pack.write_bytes(json_bytes(self.config))
        return ActionStage(self.pack, self.catalog)

    def test_saved_layer_and_registered_colour_delta(self):
        stage = self.build()
        result = stage.variant(self.root, self.key)
        np.testing.assert_array_equal(pixels(result["textures"]["pin"])[1:, 1:], self.variant)
        other = pixels(result["views"]["left"])
        np.testing.assert_array_equal(other[0, 1], [0, 87, 86, 22])
        np.testing.assert_array_equal(other[0, 0], self.rgb[0, 0])
        np.testing.assert_array_equal(pixels(stage.rig["left"]["original"]), self.rgb)

    def test_reject_wrong_model_or_stale_origin(self):
        self.config["slots"]["pin"] = [0, 0]
        with self.assertRaises(ValueError):
            self.build()
        self.config["base"] = "0"*64
        with self.assertRaises(ValueError):
            self.build()

    def test_unregistered_patch_cannot_silently_disappear(self):
        self.config["slots"] = {}
        with self.assertRaises(ValueError):
            self.build().variant(self.root, self.key)

    def test_invalid_coordinates_and_alpha_rejected(self):
        with self.assertRaises(ValueError):
            transfer(self.rgb[:, :1].copy(), self.map, {"pin": np.zeros((2, 3))})
        self.variant[0, 1, 3] = 0
        self.revision["patches"]["pin"] = encode(self.variant)[len(PREFIX):]
        key = save(self.root / self.base, self.revision)
        with self.assertRaises(ValueError):
            self.build().variant(self.root, key)
