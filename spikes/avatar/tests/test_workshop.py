import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workshop import CLIPS, INDEX, read_workshop


class Workshop(unittest.TestCase):
    def test_walk_order_and_holds(self):
        clips = {name: (frames, durations) for name, frames, durations in CLIPS}
        self.assertEqual(clips["向左行走"], clips["向右行走"])
        self.assertEqual(clips["向下行走"][0][1::2], ("01_站立待机",) * 2)
        self.assertEqual(clips["向右行走"][1], (150,) * 8)
        self.assertEqual(clips["休闲"][1], (370, 360, 360, 3420))\n        self.assertEqual(sum(clips["休闲"][1]), 4510)
        self.assertEqual(clips["等待确认"][1], (0,))

    def test_partial_pack_integrity_and_character_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(read_workshop("DeepSeek", root), ({}, {}))
            index = root / INDEX
            index.parent.mkdir()
            records = []
            for name, kind, file in (
                ("DeepSeek", "工坊动作帧", "01_工作.png"),
                ("DeepSeek", "工坊动作帧", "04_等待确认.png"),
                ("DeepSeek", "表情板", "expressions.jpg"),
                ("GPT", "工坊动作帧", "02_工作.png"),
            ):
                data = file.encode()
                (root / file).write_bytes(data)
                records.append({"models": [name], "path": file, "set": kind,
                                "sha256": hashlib.sha256(data).hexdigest(),
                                "expressions": ["表情"]})
            raw = json.dumps({"records": records}).encode()
            index.write_bytes(raw)
            with patch("workshop.INDEX_HASH", hashlib.sha256(raw).hexdigest()):
                options, media = read_workshop("DeepSeek", root)
                self.assertEqual([c["name"] for c in options["clips"]], ["等待确认"])
                self.assertEqual(options["expressions"], ["表情"])
                self.assertEqual(len(media), 3)
                (root / "expressions.jpg").write_bytes(b"changed")
                (root / "04_等待确认.png").unlink()
                with self.assertLogs(level="WARNING"):
                    options, media = read_workshop("DeepSeek", root)
                self.assertEqual(options, {"clips": [], "expressions": []})
                self.assertNotIn("workshop/expressions", media)
                index.write_bytes(b"changed")
                with self.assertLogs(level="WARNING"):
                    self.assertEqual(read_workshop("DeepSeek", root), ({}, {}))

    def test_unsafe_member_is_skipped_without_aborting(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            index = root / INDEX
            index.parent.mkdir()
            target = root / "target.png"
            target.write_bytes(b"synthetic frame")
            (root / "04_等待确认.png").symlink_to(target)
            record = {
                "models": ["DeepSeek"],
                "path": "04_等待确认.png",
                "set": "工坊动作帧",
                "sha256": hashlib.sha256(b"synthetic frame").hexdigest(),
            }
            raw = json.dumps({"records": [record]}).encode()
            index.write_bytes(raw)
            with patch("workshop.INDEX_HASH", hashlib.sha256(raw).hexdigest()):
                with self.assertLogs(level="WARNING"):
                    options, media = read_workshop("DeepSeek", root)
            self.assertEqual(options, {"clips": [], "expressions": []})
            self.assertEqual(media, {})
