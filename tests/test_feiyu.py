"""Asset-free constraints for the front rig."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from adapters.feiyu.rig import (
    BONES,
    CHANNELS,
    REGIONS,
    SIZE,
    STEP,
    axis,
    compile_front,
    skin,
)


class FeiyuTests(unittest.TestCase):
    def test_skin_is_convex_and_feet_are_fixed(self):
        bones = {name for name, _, _ in BONES}
        for x in range(0, SIZE[0], STEP):
            for y in range(0, SIZE[1], STEP):
                weights = skin(x, y)
                self.assertTrue(weights.keys() <= bones)
                self.assertGreater(min(weights.values()), 0)
                self.assertAlmostEqual(sum(weights.values()), 1)
                if y >= 1260:
                    self.assertEqual(weights, {"base": 1.0})

    def test_layer_bindings_and_shared_grid(self):
        bones = {name for name, _, _ in BONES}
        self.assertEqual(len(set(r[0] for r in REGIONS)), len(REGIONS))
        self.assertTrue(all(r[4] in bones for r in REGIONS))
        for effects in CHANNELS.values():
            for bone, _, gain in effects:
                self.assertIn(bone, bones)
                self.assertNotEqual(gain, 0)
        self.assertEqual(axis(361, 486, SIZE[0]), [324, 360, 396, 432, 468, 504])

    def test_rejects_unregistered_source_before_writing(self):
        with TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, "registered Feiyu"):
                compile_front(b"other", Path(temp))
            self.assertFalse(list(Path(temp).iterdir()))
