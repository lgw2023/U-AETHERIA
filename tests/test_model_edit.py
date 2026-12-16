from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from PIL import Image

from studio.compiler import compile_recipe
from studio.io import digest, read_json
from studio.model_edit import resolve, save, load, versions
from studio.panel_preview import encode, decode


class ModelEdit(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / "fixtures" / "tall"
        cls.files = compile_recipe(read_json((root / "recipe.json").read_bytes()), root)
        cls.layer = next(p for p in read_json(cls.files["geometry.json"])["parts"]
                         if p["semantic"] == "iris")
        cls.key = cls.layer["id"]
        cls.source = np.asarray(Image.open(BytesIO(cls.files[cls.layer["texture"]])))
        cls.base = digest(cls.files["manifest.json"])

    def model(self, patch):
        return dict(format=1, base=self.base, name="Demo", selected=self.key,
                    patches={self.key: encode(patch)})

    def test_neutral_is_not_an_edit(self):
        self.assertEqual(resolve(self.files, self.model(self.source))["patches"], {})

    def test_mismatch_and_coverage(self):
        for invalid in (dict(base="wrong"), dict(selected="other"), dict(name=" "),
                        dict(patches={"foreign": "bad"}), dict(patches={self.key: "%%%"})):
            with self.assertRaises(ValueError):
                resolve(self.files, dict(self.model(self.source), **invalid))
        for image in (self.source[:-1], self.source * 0):
            with self.assertRaises(ValueError):
                resolve(self.files, self.model(image))

    def test_fitted_material_preserves_missing_pixels(self):
        patch = self.source.copy()
        patch[..., :3] = 255 - patch[..., :3]
        y, x = np.argwhere(patch[..., 3] > 0)[0]
        patch[y, x] = 0
        result = resolve(self.files, self.model(patch), fit=True)
        image = decode(result["patches"][self.key])
        np.testing.assert_array_equal(image[y, x], self.source[y, x])
        np.testing.assert_array_equal(image[..., 3], self.source[..., 3])
        self.assertTrue((image != self.source).any())

    def test_archive_dedup_and_integrity(self):
        patch = self.source.copy()
        patch[..., :3] = 255 - patch[..., :3]
        version = resolve(self.files, self.model(patch))
        with TemporaryDirectory() as root:
            folder = Path(root)
            key = save(folder, version)
            self.assertEqual(key, save(folder, version))
            self.assertEqual(load(folder, key), version)
            other = save(folder, dict(version, name="Next"))
            self.assertNotEqual(other, key)
            self.assertEqual(len(versions(folder)), 2)
            (folder / (key + ".json")).write_bytes(b"{}")
            with self.assertRaises(ValueError):
                load(folder, key)
            with self.assertRaises(ValueError):
                save(folder, version)
            self.assertEqual(len(versions(folder)), 1)
