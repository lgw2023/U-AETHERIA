import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from portraits import DEFAULT, PORTRAITS, read_portrait


class Portraits(unittest.TestCase):
    def test_default_and_selection(self):
        self.assertEqual(DEFAULT, "DeepSeek")
        self.assertEqual(set(PORTRAITS), {"GPT", "Gemini", "Claude", "DeepSeek",
                                         "Kimi", "Qwen", "GLM", "Grok"})
        from aetheria_m0.outfits import package
        binding = package("default")
        self.assertEqual(PORTRAITS[DEFAULT], (binding["entry_route"], binding["digest"]))
        self.assertIn("/DeepSeek/待机/", PORTRAITS[DEFAULT][0])

    def test_only_verified_bytes_are_served(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = b"synthetic fixture"
            for suffix, mime in (("png", "image/png"), ("jpg", "image/jpeg")):
                name = f"portrait.{suffix}"
                digest = hashlib.sha256(data).hexdigest()
                with patch.dict(PORTRAITS, {"fixture": (name, digest)}):
                    self.assertIsNone(read_portrait("fixture", root))
                    (root / name).write_bytes(data)
                    self.assertEqual(read_portrait("fixture", root), (data, mime))
                    (root / name).write_bytes(b"changed")
                    self.assertIsNone(read_portrait("fixture", root))

    def test_unsafe_local_member_degrades_to_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "target.png"
            target.write_bytes(b"synthetic fixture")
            (root / "portrait.png").symlink_to(target)
            digest = hashlib.sha256(b"synthetic fixture").hexdigest()
            with patch.dict(PORTRAITS, {"fixture": ("portrait.png", digest)}):
                self.assertIsNone(read_portrait("fixture", root))
