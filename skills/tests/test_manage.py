import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
SKILL = "q-avatar-onboard"


class Lifecycle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "repo"
        self.source = self.repo / "skills"
        shutil.copytree(SOURCE, self.source, ignore=shutil.ignore_patterns("__pycache__"))
        self.local = self.repo / ".agents" / "skills" / SKILL
        guard = Path("spikes/avatar/public_guard.py")
        (self.repo / guard).parent.mkdir(parents=True)
        shutil.copyfile(SOURCE.parent / guard, self.repo / guard)
        self.global_root = self.home / ".agents/skills"
        self.global_root.mkdir(parents=True)
        (self.global_root / "sentinel").write_text("unchanged")

    def tearDown(self):
        self.assertEqual([p.name for p in self.global_root.iterdir()], ["sentinel"])
        self.assertEqual((self.global_root / "sentinel").read_text(), "unchanged")
        self.assertFalse((self.home / ".codex").exists())

    def cli(self, *args, fail=False):
        result = subprocess.run(
            [sys.executable, "-B", self.source / "manage.py", *args],
            cwd=self.home,
            text=True,
            capture_output=True,
            env=dict(os.environ, HOME=str(self.home)),
        )
        self.assertEqual(result.returncode != 0, fail, result.stderr)
        return result.stderr if fail else result.stdout

    def test_opt_in(self):
        self.assertIn("disabled [default]", self.cli("list"))
        self.cli("verify", SKILL)
        self.cli("sync", "--all")
        self.assertFalse((self.repo / ".agents").exists())
        self.cli("enable", SKILL)
        self.assertIn("enabled", self.cli("status"))
        self.assertNotEqual(
            (self.local / "SKILL.md").stat().st_ino, (self.source / SKILL / "SKILL.md").stat().st_ino
        )
        with (self.source / SKILL / "SKILL.md").open("a") as stream:
            stream.write("revision")
        self.assertIn("outdated", self.cli("status"))
        self.cli("sync", SKILL)
        self.assertTrue((self.local / "SKILL.md").read_text().endswith("revision"))
        self.cli("disable", "--all")
        self.assertFalse((self.repo / ".agents").exists())

    def test_traversal(self):
        for arg in ("../outside", "/tmp", "..", ".", "unknown"):
            self.cli("enable", arg, fail=True)
        for alias in (self.repo / ".agents", self.local.parent, self.local):
            alias.parent.mkdir(parents=True, exist_ok=True)
            alias.symlink_to(self.global_root)
            for action in ("enable", "sync", "disable"):
                self.cli(action, "--all", fail=True)
            alias.unlink()

    def test_modified_or_linked_copy(self):
        self.cli("enable", "--all")
        file = self.local / "SKILL.md"
        file.write_text("retain")
        self.cli("disable", SKILL, fail=True)
        self.cli("sync", "--all", fail=True)
        self.assertEqual(file.read_text(), "retain")
        file.unlink()
        file.symlink_to(self.global_root / "sentinel")
        self.cli("disable", "--all", fail=True)

    def test_guard(self):
        file = self.source / SKILL / "extra.json"
        file.write_text(json.dumps({"FileReferences": {}}))
        self.assertIn("renamed model", self.cli("verify", fail=True))
        file.write_text("/" + "Volumes" + "/disk")
        self.cli("enable", SKILL, fail=True)
        file.unlink()
        file.symlink_to(self.global_root)
        self.cli("verify", fail=True)

    def test_embedded_global_checkout(self):
        copy = self.home / ".agents" / "checkout"
        shutil.copytree(self.repo, copy)
        self.source = copy / "skills"
        self.cli("enable", SKILL, fail=True)
        self.assertFalse((copy / ".agents").exists())

    def test_private_material(self):
        file = self.source / "key.md"
        file.write_text("-----BEGIN " + "EC PRIVATE KEY-----")
        self.cli("verify", fail=True)

    def test_wrong_type(self):
        ui = self.source / SKILL / "agents/openai.yaml"
        ui.write_text(ui.read_text().replace(": true", ': "true"'))
        self.cli("verify", fail=True)

    def test_metadata(self):
        for path in ["SKILL.md", "agents/openai.yaml"]:
            file = self.source / SKILL / path
            original = file.read_text()
            file.write_text("---\nname: invalid\n---\nbody")
            self.cli("verify", fail=True)
            file.write_text(original)
        self.cli("verify")
