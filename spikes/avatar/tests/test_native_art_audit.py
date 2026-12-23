"""Test standalone artwork exclusions without a signing identity or real assets."""
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

NATIVE = Path(__file__).resolve().parents[1] / "native"


def load_release():
    spec = importlib.util.spec_from_file_location("native_release", NATIVE / "release.py")
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", [str(NATIVE), *sys.path]), patch.dict(sys.modules):
        sys.modules.pop("runtime", None)
        spec.loader.exec_module(module)
    return module


class NativeArtAudit(unittest.TestCase):
    def setUp(self):
        self.release = load_release()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name)
        self.icon = self.app / self.release.ICON
        self.icon.parent.mkdir(parents=True)
        self.icon.write_bytes(b"icns-fixture")
        self.digest = sha256(self.icon.read_bytes()).hexdigest()
        host = self.app / "Contents/MacOS/Aetheria"
        host.parent.mkdir()
        host.write_bytes(b"\xcf\xfa\xed\xfe")
        mock = patch.object(self.release, "output", return_value="fixture:")
        mock.start()
        self.addCleanup(mock.stop)

    def test_only_generated_icon(self):
        self.assertIn("Contents/MacOS/Aetheria", self.release.audit(self.app, self.digest))
        self.icon.write_bytes(b"icns-changed")
        with self.assertRaisesRegex(ValueError, "icon"):
            self.release.audit(self.app, self.digest)
        self.icon.unlink()
        with self.assertRaisesRegex(ValueError, "icon"):
            self.release.audit(self.app, self.digest)

    def test_copied_app_uses_original_icon_digest(self):
        manifest = self.icon.with_name("build.json")
        manifest.write_text(json.dumps({"icon_sha256": self.digest}))
        self.release.audit(self.app)
        self.icon.write_bytes(b"icns-changed")
        with self.assertRaisesRegex(ValueError, "icon"):
            self.release.audit(self.app)

    def test_sensitive_content_still_rejected(self):
        path = self.icon.with_name("data.txt")
        for data in (b"sk-" + b"a_b-" * 4, b"-----BEGIN " + b"EC PRIVATE KEY-----"):
            with self.subTest(data=data):
                path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "private content"):
                    self.release.audit(self.app, self.digest)

    def test_extra_resources_and_renamed_payloads(self):
        for name, data in [("copy.icns", b"icns-fixture"), ("idle.GIF", b""), ("work.BIN", b""), ("movie.MOV", b""), ("extra.avatar", b""),
                           ("pet.model3.json", b"{}"), ("pack.zip", b""), ("copy.dat", b"GIF89a"),
                           ("art.json", b"\x89PNG\r\n\x1a\n"), ("a", b"RIFF1234WEBP"),
                           ("b", b"C03METAL"), ("c", b"AVSTAGE2"), ("d", b"PK\x03\x04"),
                           ("e", b"PK\x05\x06"), ("f", b"HSTAGE1")]:
            with self.subTest(name=name):
                path = self.icon.parent / name
                path.write_bytes(data)
                with self.assertRaisesRegex(ValueError, "unexpected artwork"):
                    self.release.audit(self.app, self.digest)
                path.unlink()

    def test_companion_shader_inventory(self):
        res = self.icon.parent
        (res/"build.json").write_text(json.dumps({"icon_sha256": self.digest, "appearance": "qiguang-companion"}))
        for name, data in self.release.shaders("qiguang-companion").items():
            (res/name).write_bytes(data)
        self.release.audit(self.app)
        for name in ("Body.metal", "extra.metal"):
            path = res/name
            original = path.read_bytes() if path.exists() else None
            path.write_bytes(b"// unrelated")
            with self.assertRaisesRegex(ValueError, "unexpected shader"):
                self.release.audit(self.app)
            path.unlink()
            if original:
                path.write_bytes(original)
        (res/"Turn.metal").unlink()
        with self.assertRaisesRegex(ValueError, "missing companion"):
            self.release.audit(self.app)
