"""No stage artwork or persistent signing credentials required."""
from pathlib import Path
import struct
import tempfile
import unittest

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec
import numpy as np

import compile_h10 as h


class HoldTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.planes, self.points = h.synthetic()
        self.data = h.encode(self.planes, self.points)
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.trust = h.issue(self.root, self.data, self.key)
        self.file = self.root/"H10.bin"
        self.sig = self.root/"H10.bin.sig"

    def test_roundtrip(self):
        report = h.verify(self.root, self.trust)
        self.assertLessEqual(report["rmse"], .35)
        self.assertLessEqual(report["tiles"], 888)
        self.assertLessEqual(report["bytes"], h.CAP)
        self.assertLessEqual(report["gpu"], h.CAP)
        self.assertLessEqual(self.sig.stat().st_size, 128)
        self.assertEqual(self.data, h.encode(self.planes, self.points))
        self.assertEqual(len(self.trust), 65)
        self.assertEqual(list(h.levels(16, 16))[-1], (1, 1))

    def test_signed_malformed(self):
        for label, offset, value in (("seat", 8, 0), ("magic", 0, 0), ("reserved", 132, 1),
                                     ("tile count", 74, 889), ("entries", 76, 3073),
                                     ("order", 160, 2), ("head", 82, 720),
                                     ("flags", 78, 1), ("alignment", 80, 1)):
            with self.subTest(label):
                altered = bytearray(self.data)
                struct.pack_into("<H", altered, offset, value)
                self.file.write_bytes(altered)
                self.sig.write_bytes(self.key.sign(bytes(altered), h.SIGN))
                with self.assertRaises(ValueError):
                    h.verify(self.root, self.trust)

    def test_tile_overflow(self):
        img = np.random.default_rng(8).integers(0, 256, (512, 512, 4), dtype=np.uint8)
        img[:2] = img[-2:] = img[:, :2] = img[:, -2:] = 0
        self.planes[0] = (0, 736, img)
        with self.assertRaisesRegex(ValueError, "atlas budget"):
            h.encode(self.planes, self.points)

    def test_registration(self):
        self.points[4, 1] += 3
        with self.assertRaisesRegex(ValueError, "RMSE"):
            h.encode(self.planes, self.points)

    def test_alpha(self):
        self.planes[0][2][1, 5, 3] = 1
        with self.assertRaisesRegex(ValueError, "alpha rim"):
            h.encode(self.planes, self.points)

    def test_one_byte(self):
        self.file.write_bytes(self.data[:-1]+bytes([self.data[-1] ^ 1]))
        with self.assertRaises(InvalidSignature):
            h.verify(self.root, self.trust)

    def test_missing_signature(self):
        self.sig.unlink()
        with self.assertRaises(FileNotFoundError):
            h.verify(self.root, self.trust)

    def test_untrusted(self):
        with self.assertRaisesRegex(ValueError, "pin"):
            h.verify(self.root, bytes(65))

    def test_nofollow(self):
        for path in (self.file, self.sig, self.root/"pin/6"):
            with self.subTest(path.name):
                target = path.rename(path.with_suffix(".copy"))
                path.symlink_to(target)
                with self.assertRaises(OSError):
                    h.verify(self.root, self.trust)
                path.unlink()
                target.rename(path)


if __name__ == "__main__":
    unittest.main()
