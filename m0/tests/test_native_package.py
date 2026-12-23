"""Local distribution gates. No network, user files, or signing identities."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


NATIVE = Path(__file__).resolve().parents[2] / "spikes/avatar/native"


@unittest.skipUnless(sys.platform == "darwin", "macOS distribution")
class NativePackageTests(unittest.TestCase):
    def test_native_desktop_geometry(self):
        with tempfile.TemporaryDirectory() as root:
            probe = Path(root) / "geometry"
            subprocess.run(["xcrun", "clang++", "-std=c++20", "-Wall", "-Werror",
                            "-fobjc-arc", "-framework", "Cocoa", NATIVE / "GeometrySmoke.mm",
                            "-o", probe], check=True)
            subprocess.run([probe], check=True)

    def test_import_and_reopen(self):
        with tempfile.TemporaryDirectory() as root:
            probe = Path(root) / "probe"
            subprocess.run(["xcrun", "clang++", "-std=c++20", "-Wall", "-Werror", "-Wno-unused-function",
                            "-fobjc-arc", "-framework", "Cocoa", "-framework", "Security",
                            NATIVE / "PackageSmoke.mm", "-o", probe], check=True)
            subprocess.run([probe, root], check=True)
            from spikes.avatar.native import release
            key = Path(root) / "Avatar.p256"
            pin = sha256(key.read_bytes()).hexdigest()
            trust = release.trust_root
            self.assertIsNone(trust(None, None, None, None)[0])
            self.assertEqual(trust(None, None, key, None)[1]["channel"], "acceptance")
            self.assertEqual(trust(key, pin, None, "signing")[1], {"channel": "release", "sha256": pin})
            for args in [(None, None, None, "signing"), (None, None, key, "signing"),
                         (key, None, None, None), (key, "0"*64, None, None), (key, pin, key, None)]:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    trust(*args)
            with patch.object(release, "ACCEPTANCE_SHA256", pin), self.assertRaises(ValueError):
                trust(key, pin, None, "signing")
            bad = bytes([4]) + bytes(64)
            key.write_bytes(bad)
            with self.assertRaises(ValueError):
                trust(key, sha256(bad).hexdigest(), None, None)


class EncoderPack(unittest.TestCase):
    def test_native_encoder_rejects_untrusted_archive_before_import(self):
        from aetheria_m0.memory_embedding import ARM64_SIZE, load_native_packages
        before = list(sys.path)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'arm64.zip'
            path.write_bytes(b'bad')
            with self.assertRaisesRegex(ValueError, 'encoder_package'):
                load_native_packages(path)
            with path.open('wb') as f:
                f.truncate(ARM64_SIZE)
            with self.assertRaisesRegex(ValueError, 'encoder_integrity'):
                load_native_packages(path)
        self.assertEqual(before, sys.path)
