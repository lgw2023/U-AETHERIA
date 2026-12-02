"""Isolated package integrity, repair and failure behavior with synthetic bytes."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import natural_idle as idle
from static_outfits import StaticPackages


class NaturalIdleTests(unittest.TestCase):
    def test_install_preserves_live_package_on_error_and_repairs_corruption(self):
        eyes = {"B01": b"transition", "B02": b"closed"}
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("session/review/E02.png", b"neutral")
            for code, data in eyes.items():
                archive.writestr(f"session/review/blink-{code}.png", data)
        zip_bytes = buffer.getvalue()
        spec = dict(idle.SPEC, source=sha256(zip_bytes).hexdigest(),
                    dependency=sha256(b"neutral").hexdigest(),
                    images={k: sha256(v).hexdigest() for k, v in eyes.items()})
        with TemporaryDirectory() as tmp, patch.object(idle, "SPEC", spec), patch.object(idle, "ARCHIVE", spec["source"]):
            root = Path(tmp)
            package = idle.NaturalIdlePackage(StaticPackages(root / "installed"))
            self.assertEqual(package.status(), "missing")
            full = root / "frozen.zip"
            full.write_bytes(zip_bytes)
            derived = idle.derive(zip_bytes)
            self.assertEqual(plistlib.loads(derived), {"images": eyes, "spec": spec})
            with patch.object(idle, "RUNTIME_DIGEST", sha256(derived).hexdigest()):
                first = package.install(full)
                self.assertEqual(package.read(), derived)
                minimal = root / idle.NAME
                minimal.write_bytes(b"invalid")
                with self.assertRaises(ValueError):
                    package.install(minimal)
                self.assertEqual(package.status(), first)
                self.assertEqual(package.read(), derived)
                package.path.write_bytes(b"damage")
                with self.assertRaises(ValueError):
                    package.read()
                minimal.write_bytes(derived)
                self.assertNotEqual(package.install(minimal), first)
                self.assertEqual(package.read(), derived)
            with patch.dict(spec["images"], B02=sha256(b"other").hexdigest()), self.assertRaises(ValueError):
                idle.derive(zip_bytes)
        with self.assertRaises(ValueError):
            idle.derive(b"wrong archive")

