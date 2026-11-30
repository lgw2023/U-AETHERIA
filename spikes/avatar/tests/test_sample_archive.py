"""Offline regressions for the native outfit import container boundary."""
from io import BytesIO
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock
import zipfile

from pet import qiguang_sample as base
import sample_archive as archive


class ArchiveTests(unittest.TestCase):
    def test_member_preflight(self):
        def member(name, **attrs):
            info = zipfile.ZipInfo(name)
            for key, value in attrs.items():
                setattr(info, key, value)
            return info

        bad = [[member(name)] for name in ("/foo", "../foo", "foo/../bar", "C:/foo", "foo\\bar", "a//b")]
        bad += [[member("a"), member("a")], [member("a"), member("a/b")], [member("a/"), member("a")],
                [member("Images/a"), member("images/b")], [member("é/a"), member("e\u0301/b")],
                [member("a", flag_bits=1)], [member("a", external_attr=stat.S_IFLNK << 16)],
                [member("a", external_attr=stat.S_IFIFO << 16)], [member("a/", file_size=1)],
                [member("a", file_size=archive.MAX_ITEM + 1)],
                [member(str(i)) for i in range(65)],
                [member(str(i), file_size=archive.MAX_ITEM) for i in range(33)]]
        for group in bad:
            with self.subTest(names=[i.filename for i in group]), self.assertRaises(ValueError):
                archive.members(Mock(infolist=lambda: group))

    def test_entry_is_root_or_one_wrapper(self):
        self.assertEqual(archive.entry_path({"sample.json", "motion/sample.json"}), "sample.json")
        self.assertEqual(archive.entry_path({"套装/sample.json", "套装/motion/sample.json"}), "套装/sample.json")
        for names in ({"image.png"}, {"a/sample.json", "b/sample.json"}, {"a/b/sample.json"}):
            with self.assertRaises(ValueError):
                archive.entry_path(names)

    def test_closed_archive_and_staging_lifetime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sample = base.prepare_sample(root / "base", synthetic=True)
            target = root / "source.ZIP"
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("C03/", b"")
                for p in sample.parent.rglob("*"):
                    z.write(p, "C03/" + str(p.relative_to(sample.parent)))
            receipts = {}
            with archive.sample_input(target, "base", receipts.update, lambda: None) as staged:
                self.assertEqual(base.verify_sample(staged), base.verify_sample(sample))
                self.assertEqual(receipts["entry"], "C03/sample.json")
            self.assertFalse(staged.parent.exists())
            with zipfile.ZipFile(target, "a") as z:
                z.writestr("attachment.txt", b"irrelevant")
            with self.assertRaisesRegex(ValueError, "清单"):
                with archive.sample_input(target, "base", receipts.update, lambda: None):
                    self.fail("extra root attachment admitted")

    def test_actual_bytes_and_crc_checked(self):
        for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            stream = BytesIO()
            with zipfile.ZipFile(stream, "w", method) as z:
                z.writestr("a", b"abcd" * 40000)
            with zipfile.ZipFile(stream) as z:
                info = z.getinfo("a")
                with self.assertRaisesRegex(ValueError, "超限"):
                    archive.transfer(z, stream, info, BytesIO(), lambda: None, archive.MAX_TOTAL)
                info.CRC ^= 1
                with self.assertRaisesRegex(ValueError, "CRC"):
                    archive.transfer(z, stream, info, BytesIO(), lambda: None, 0)
                info.file_size -= 1
                with self.assertRaisesRegex(ValueError, "超限"):
                    archive.transfer(z, stream, info, BytesIO(), lambda: None, 0)
