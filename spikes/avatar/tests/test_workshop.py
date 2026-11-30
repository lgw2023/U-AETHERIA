import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workshop import CLIPS, IDLE, INDEX, read_workshop


class Workshop(unittest.TestCase):
    def test_walk_order_and_holds(self):
        clips = {name: (frames, durations) for name, frames, durations in CLIPS}
        self.assertEqual(clips["向左行走"], clips["向右行走"])
        self.assertEqual(clips["向下行走"][0][1::2], ("01_站立待机",) * 2)
        self.assertEqual(clips["向右行走"][1], (150,) * 8)
        self.assertEqual(clips["休闲"][1], (390, 390, 390, 3390))
        self.assertEqual(sum(clips["休闲"][1]), 4560)
        self.assertEqual(clips["等待确认"][1], (0,))

    def test_deepseek_leisure_timing_does_not_change_other_characters(self):
        names = ("GPT", "Gemini", "Claude", "DeepSeek", "Kimi", "Grok")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            index = root / INDEX
            index.parent.mkdir()
            records = []
            for name in names:
                (root / name).mkdir()
                for frame in range(1, 5):
                    path = f"{name}/{frame:02d}_休闲.png"
                    data = f"synthetic {name} leisure frame {frame}".encode()
                    (root / path).write_bytes(data)
                    records.append({
                        "models": [name], "path": path, "set": "工坊动作帧",
                        "sha256": hashlib.sha256(data).hexdigest(),
                    })
            raw = json.dumps({"records": records}).encode()
            index.write_bytes(raw)
            with patch("workshop.INDEX_HASH", hashlib.sha256(raw).hexdigest()):
                for name in names:
                    with self.subTest(character=name):
                        options, _ = read_workshop(name, root)
                        self.assertEqual([clip["name"] for clip in options["clips"]], ["休闲"])
                        expected = ((370, 360, 360, 3420) if name == "DeepSeek"
                                    else (390, 390, 390, 3390))
                        self.assertEqual(options["clips"][0]["ms"], expected)

    def test_deepseek_clips_match_the_audited_release_inventory(self):
        repository = Path(__file__).resolve().parents[3]
        audit_path = repository / "docs/quality/avatar-workshop-asset-rights-audit-2026-11-24.json"
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
        records = [record for record in audit["records"] if record["model"] == "DeepSeek"]

        from resource_diagnostics import REGISTRY
        self.assertEqual(len(REGISTRY["files"]), len(records))
        for row, source in zip(REGISTRY["files"], records, strict=True):
            self.assertEqual(row["path"], source["path"].split("/", 1)[1])
            self.assertEqual({k: row[k] for k in row if k != "path"},
                             {k: source[k] for k in row if k != "path"})
        self.assertEqual(REGISTRY["archive_bytes"], audit["archive"]["size"])
        action_records = [record for record in records if record["asset_type"] == "action_frame"]
        audited_stems = {Path(record["path"]).stem for record in action_records}
        configured_stems = {frame for _, frames, _ in CLIPS for frame in frames}
        self.assertTrue(configured_stems <= audited_stems)
        self.assertIn(IDLE, audited_stems)

        by_stem = {Path(record["path"]).stem: record for record in action_records}
        for stem in configured_stems:
            media = by_stem[stem]["media"]
            self.assertEqual(media["format"], "PNG", stem)
            self.assertTrue(media["alpha"], stem)
            self.assertEqual(media["frames"], 1, stem)
            side = 229 if stem.endswith("_工作") or stem == "04_等待确认" else 256
            self.assertEqual((media["width"], media["height"]), (side, side), stem)

        boards = [record for record in records if record["asset_type"] == "expression_board"]
        self.assertEqual(len(boards), 1)
        board = boards[0]
        self.assertEqual((board["media"]["format"], board["media"]["width"], board["media"]["height"]),
                         ("JPEG", 4000, 665))
        self.assertEqual(board["manifest"]["expressions"],
                         ["自然微笑", "平静", "惊讶", "害羞", "鼓腮", "闭眼轻笑", "认真", "委屈"])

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
