"""Pure profile and IPC preflight checks using only private fixture directories."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"local_app"))
import session
from aetheria_m0.wire import ProtocolError


class LocalProfileTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="a16-", dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ident = str(uuid4())

    def test_socket_bytes_including_chinese_and_spaces(self):
        prefix = self.root/"资料 "
        available = 103-len(os.fsencode(str(prefix)+"/host.sock"))
        good = Path(str(prefix)+"a"*available)
        self.assertEqual(good,session.canonical(good))
        with self.assertRaisesRegex(ValueError,"103"):
            session.canonical(str(good)+"鲸")
        self.assertFalse(good.exists())

    def test_canonical_domain_and_private_atomic_save(self):
        core = self.root/"Core"
        core.mkdir(mode=0o700)
        alias = self.root/"别名"
        alias.symlink_to(core)
        first = session.profile(self.root, core, "owned", self.ident)
        second = session.profile(self.root, alias, "attach", self.ident)
        self.assertEqual(first["ui"], second["ui"])
        self.assertEqual(first["core"], second["core"])
        self.assertEqual(first["id"], second["id"])
        for p in (first,second):
            session.save(self.root,p)
            self.assertEqual(session.load(self.root),p)
            self.assertEqual((self.root/"profile.json").stat().st_mode & 0o777, 0o600)
        path = self.root/"profile.json"
        path.write_text(json.dumps(dict(first, ui=str(self.root))))
        with self.assertRaisesRegex(ValueError,"损坏"):
            session.load(self.root)

    def test_attach_and_restore_do_not_create_database(self):
        missing = self.root/"missing"
        data = session.profile(self.root, missing, "attach", self.ident)
        with self.assertRaises(FileNotFoundError):
            session.preflight(data,False)
        self.assertFalse(missing.exists())
        data["mode"]="owned"
        with self.assertRaisesRegex(ValueError,"缺失"):
            session.preflight(data,True)
        self.assertFalse(missing.exists())
        missing.mkdir(mode=0o700)
        missing.chmod(0o755)
        with self.assertRaises(ProtocolError):
            session.preflight(data,False)
        self.assertEqual(missing.stat().st_mode & 0o777,0o755)
        self.assertFalse(list(missing.iterdir()))
