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
        self.idle = self.app / self.release.IDLE
        self.idle.parent.mkdir()
        self.idle.write_bytes(host.read_bytes())
        self.idle.chmod(0o700)
        mock = patch.object(self.release, "output", return_value="fixture:")
        mock.start()
        self.addCleanup(mock.stop)

        compiler = patch.object(self.release, "compile_library", side_effect=lambda name, src: b"MTLB"+src)
        compiler.start()
        self.addCleanup(compiler.stop)
        self.install_shaders()

    def install_shaders(self, appearance=None):
        res = self.icon.parent
        for name, data in self.release.shaders(appearance).items():
            (res/name).write_bytes(data)
            (res/(name+"lib")).write_bytes(self.release.compile_library(name, data))
        (res/"build.json").write_text(json.dumps(dict(icon_sha256=self.digest, appearance=appearance,
                                                       metallib_sha256=self.release.library_hashes(appearance))))

    def test_profile_runtime_passes_content_guard(self):
        runtime = self.icon.parent/"Runtime"
        self.release.sources(runtime)
        module = runtime/"spikes/avatar/profile_backup.py"
        self.assertEqual(module.read_bytes(), (NATIVE.parent/"profile_backup.py").read_bytes())
        sbx = runtime/"spikes/avatar/tool_sandbox/process_executor.py"
        self.assertEqual(sbx.read_bytes(), (NATIVE.parent/"tool_sandbox/process_executor.py").read_bytes())
        self.release.audit(self.app)
        module.write_bytes(b"-----BEGIN " + b"PRIVATE KEY-----")
        with self.assertRaisesRegex(ValueError, "private content"):
            self.release.audit(self.app)

    def test_required_idle_helper(self):
        self.assertIn(self.release.IDLE, self.release.audit(self.app))
        self.idle.chmod(0o600)
        with self.assertRaisesRegex(ValueError, "missing idle helper"):
            self.release.audit(self.app)
        self.idle.unlink()
        with self.assertRaisesRegex(ValueError, "missing idle helper"):
            self.release.audit(self.app)

    def test_only_generated_icon(self):
        self.assertIn("Contents/MacOS/Aetheria", self.release.audit(self.app, self.digest))
        self.icon.write_bytes(b"icns-changed")
        with self.assertRaisesRegex(ValueError, "icon"):
            self.release.audit(self.app, self.digest)
        self.icon.unlink()
        with self.assertRaisesRegex(ValueError, "icon"):
            self.release.audit(self.app, self.digest)

    def test_copied_app_uses_original_icon_digest(self):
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
        self.install_shaders("qiguang-companion")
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
        with self.assertRaisesRegex(ValueError, "missing shaders"):
            self.release.audit(self.app)

    def test_metallib_cannot_authorize_itself(self):
        res = self.icon.parent
        for appearance in (None, "qiguang-h01", "qiguang-companion"):
            self.install_shaders(appearance)
            self.release.audit(self.app)
            binary = res/"Audit.metallib"
            for name in ("extra.metallib", "renamed.dat", "Audit.metallib"):
                path = res/name
                path.write_bytes(b"MTLBchanged")
                with self.assertRaisesRegex(ValueError, "unexpected Metal library"):
                    self.release.audit(self.app)
                path.unlink()
            with self.assertRaisesRegex(ValueError, "missing shaders"):
                self.release.audit(self.app)
            binary.write_bytes(b"MTLBchanged")
            record = res/"build.json"
            manifest = json.loads(record.read_text())
            manifest["metallib_sha256"][binary.name] = sha256(binary.read_bytes()).hexdigest()
            record.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "inventory"):
                self.release.audit(self.app)
