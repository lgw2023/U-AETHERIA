"""Pure profile and IPC preflight checks using only private fixture directories."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from uuid import uuid4
from unittest.mock import Mock, patch
import threading

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"local_app"))
import session
import credentials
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

    def test_interrupted_credential_journal_reads_current_generation(self):
        op = dict(id="new", previous="old", prior_stamp="earlier", operation="save")
        reconcile = credentials.reconciliation
        self.assertIn("完成", reconcile(op, "ok", "new", "new"))
        self.assertEqual("上次操作已完成", reconcile(op, "ok", "new", "later-unfinished"))
        self.assertIn("部分完成", reconcile(op, "ok", "old", "later-unfinished"))
        self.assertIn("部分完成", reconcile(op, "ok", "old", "new"))
        self.assertIn("部分完成", reconcile(op, "ok", "old", "earlier"))
        self.assertIn("替代", reconcile(op, "ok", "later", "later"))
        self.assertIn("不可读", reconcile(op, "denied", "", "new"))
        deletion = dict(op, operation="remove")
        self.assertEqual("上次操作已完成", reconcile(deletion, "missing", "", "new"))
        self.assertIn("替代", reconcile(deletion, "missing", "", "later"))

    def test_disconnected_lease_excludes_new_host_and_separates_namespaces(self):
        with credentials.disconnected(self.root):
            with self.assertRaisesRegex(ValueError, "运行中的 Host"), credentials.disconnected(self.root):
                pass
        normal, _ = credentials.mutation_stamp(self.root, "account", False)
        probe, _ = credentials.mutation_stamp(self.root, "account", True)
        self.assertNotEqual(probe, normal)
        session.save(self.root, dict(id="first"), normal)
        self.assertEqual(credentials.mutation_stamp(self.root, "account", False)[1], "first")
        self.assertEqual(credentials.mutation_stamp(self.root, "account", True)[1], "")

    def test_failed_stop_and_stale_generation_cannot_select_or_mutate(self):
        app = session.Session.__new__(session.Session)
        app.saved = {"ui":str(self.root), "core":str(self.root), "mode":"owned"}
        app.host_process = None
        app.runtime = Mock()
        with self.assertRaisesRegex(ValueError, "本应用当前启动"):
            app.current_review()
        selected = {"account":"test-account"}
        app.stop, app.thread = threading.Event(), Mock()
        app.thread.is_alive.return_value = True
        app.preview = ("token", "old-generation", selected)
        frozen = (selected, "new-generation", {"host_pid":1, "core_pid":2})
        with patch.object(app,"current_review",return_value=frozen):
            with self.assertRaisesRegex(ValueError, "重新连接"):
                app.manage(dict(action="credential_stop",token="token"))
            self.assertFalse(app.stop.is_set())
            app.preview = ("token", "new-generation", selected)
            with self.assertRaisesRegex(ValueError, "仍在退出"):
                app.manage(dict(action="credential_stop",token="token"))
            self.assertTrue(app.stop.is_set())
        self.assertTrue((self.root/"credential-draft.json").exists())
        self.assertFalse((self.root/"credential-selection.json").exists())

    def test_late_operation_target_and_tombstone_epoch(self):
        app = session.Session.__new__(session.Session)
        app.saved = {"ui":str(self.root), "core":str(self.root)}
        app.probe = True
        selected = {"account":"test-account"}
        command = dict(action="credential_begin",token="token",operation="save",previous="")
        with patch.object(credentials,"checked",return_value=selected), patch("session.emit") as emit:
            app.editor = ("token", selected, "")
            with patch.object(credentials,"selection",return_value={"account":"changed"}):
                with self.assertRaisesRegex(ValueError,"重新连接"):
                    app.manage(command)
            emit.assert_not_called()
            with patch.object(credentials,"selection",return_value=selected):
                app.editor = ("token", selected, "")
                app.manage(command)
                stamp = credentials.mutation_stamp(self.root,selected["account"],True)[1]
                self.assertEqual(emit.call_args.kwargs["id"],stamp)
                with self.assertRaisesRegex(ValueError,"重新连接"):
                    app.manage(command)
                # Item could be missing again after another save/remove. The old editor is stale.
                app.editor = ("token", selected, "")
                with self.assertRaisesRegex(ValueError,"后续操作"):
                    app.manage(command)
                self.assertEqual(credentials.mutation_stamp(self.root,selected["account"],True)[1],stamp)
                emit.assert_called_once()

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
