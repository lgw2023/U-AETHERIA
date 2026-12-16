from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    ParamSpec,
    SqliteStore,
    ToolRequest,
    ToolRuntime,
)


class DurableRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self._original_cwd = os.getcwd()
        self.addCleanup(os.chdir, self._original_cwd)

    def test_store_binds_absolute_path_and_rejects_uri_or_nul_inputs(self) -> None:
        invalid_paths = [
            ("file_memory_uri", "file::memory:?cache=shared"),
            ("file_mode_memory", "file:other.sqlite3?mode=memory"),
            ("file_upper_uri", "FILE:other.sqlite3?mode=ro"),
            ("memory_name", ":memory:"),
            ("memory_upper", ":MEMORY:"),
            ("memory_padded", " :memory: "),
            ("nul_middle", "bad\x00name.sqlite3"),
            ("nul_tail", "bad.sqlite3\x00"),
            ("empty", ""),
            ("whitespace", "   "),
            ("bytes_path", b"bytes.sqlite3"),
        ]
        for name, raw_path in invalid_paths:
            with self.subTest(path_case=name):
                with self.assertRaises(ValueError):
                    SqliteStore(raw_path)  # type: ignore[arg-type]

        dir_a = self.tmp / "dir a"
        dir_b = self.tmp / "dir b"
        dir_a.mkdir()
        dir_b.mkdir()
        os.chdir(dir_a)
        store = SqliteStore("relative store.sqlite3")
        expected_path = Path(os.getcwd()) / "relative store.sqlite3"
        self.assertTrue(os.path.isabs(store.path))
        self.assertEqual(Path(store.path), expected_path)

        calls: list[int] = []
        runtime = ToolRuntime(store=store)
        start_plugin(
            runtime,
            make_spec(
                handler=lambda args, ctx: calls.append(args["value"])
                or {"value": args["value"]}
            ),
        )
        os.chdir(dir_b)
        receipt = runtime.invoke(
            ToolRequest("req-path", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual((receipt.status, receipt.code), ("ok", "OK"))
        self.assertEqual(calls, [1])
        self.assertTrue(expected_path.exists())
        self.assertFalse((dir_b / "relative store.sqlite3").exists())

        query = runtime.query_receipt("req-path", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code), ("terminal", "ok", "OK")
        )
        second = ToolRuntime(store=SqliteStore("../dir a/relative store.sqlite3"))
        start_plugin(
            second,
            make_spec(
                handler=lambda args, ctx: (_ for _ in ()).throw(
                    AssertionError("handler must not run")
                )
            ),
        )
        replay = second.invoke(
            ToolRequest("req-path", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (replay.status, replay.code), ("terminal_summary", "OK")
        )

    def test_schema_rejects_extra_objects_previously_hidden_by_like_wildcard(self) -> None:
        extra_objects = [
            (
                "trigger",
                "CREATE TRIGGER sqliteX_trap AFTER INSERT ON tool_requests "
                "BEGIN SELECT 1; END",
            ),
            ("table", "CREATE TABLE sqliteX_table (x INTEGER)"),
            ("index", "CREATE INDEX sqliteX_index ON tool_requests(tool_id)"),
            ("view", "CREATE VIEW sqliteX_view AS SELECT 1"),
        ]
        for name, ddl in extra_objects:
            with self.subTest(extra_object=name):
                db = self.tmp / f"extra-{name}.sqlite3"
                runtime = ToolRuntime(store=SqliteStore(db))
                start_plugin(
                    runtime,
                    make_spec(handler=lambda args, ctx: {"value": args["value"]}),
                )
                self.assertEqual(
                    runtime.invoke(
                        ToolRequest("req-init", "demo.count", {"value": 1}), AUTH
                    ).code,
                    "OK",
                )
                conn = sqlite3.connect(db)
                try:
                    conn.execute(ddl)
                    conn.commit()
                finally:
                    conn.close()

                calls: list[int] = []
                reopened = ToolRuntime(store=SqliteStore(db))
                start_plugin(
                    reopened,
                    make_spec(
                        handler=lambda args, ctx: calls.append(args["value"])
                        or {"value": args["value"]}
                    ),
                )
                refused = reopened.invoke(
                    ToolRequest("req-extra", "demo.count", {"value": 2}), AUTH
                )
                self.assertEqual(
                    (refused.status, refused.code),
                    ("storage_error", "STORE_UNTRUSTED"),
                )
                self.assertEqual(calls, [])
                query = reopened.query_receipt("req-init", "demo.count", AUTH)
                self.assertEqual(
                    (query.state, query.code),
                    ("storage_error", "STORE_UNTRUSTED"),
                )

    def test_lone_surrogates_fail_before_claim_without_blocking_same_id(self) -> None:
        parameters = {
            "text": ParamSpec("string", min_length=1),
            "tags": ParamSpec(
                "array",
                required=False,
                items=ParamSpec("string"),
            ),
            "meta": ParamSpec(
                "object",
                required=False,
                fields={"note": ParamSpec("string")},
            ),
        }
        bad = json.loads('"\\ud800"')
        calls: list[dict[str, Any]] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, bool]:
            calls.append(arguments)
            return {"ok": True}

        db = self.tmp / "encoding.sqlite3"
        runtime = ToolRuntime(store=SqliteStore(db))
        start_plugin(
            runtime,
            make_spec(handler=handler, parameters=parameters),
        )
        invalid_arguments = [
            ("top_level", {"text": bad}),
            ("nested_array", {"text": "ok", "tags": ["ok", bad]}),
            ("nested_object", {"text": "ok", "meta": {"note": bad}}),
        ]
        for name, arguments in invalid_arguments:
            with self.subTest(invalid_unicode=name):
                receipt = runtime.invoke(
                    ToolRequest("req-encoding", "demo.count", arguments), AUTH
                )
                self.assertEqual(
                    (receipt.status, receipt.code, receipt.result),
                    ("invalid", "INVALID_ARGUMENTS", None),
                )
                self.assertEqual(calls, [])
                self.assertFalse(db.exists())

        valid_arguments = {
            "text": "你好 café",
            "tags": ["🙂", "é"],
            "meta": {"note": "中文"},
        }
        ok = runtime.invoke(
            ToolRequest("req-encoding", "demo.count", valid_arguments), AUTH
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(calls, [valid_arguments])
        self.assertTrue(
            runtime.query_receipt("req-encoding", "demo.count", AUTH).state
            == "terminal"
        )
        retry = runtime.invoke(
            ToolRequest("req-encoding", "demo.count", valid_arguments), AUTH
        )
        self.assertEqual((retry.status, retry.code), ("ok", "OK"))
        self.assertEqual(len(calls), 1)

        ascii_ok = runtime.invoke(
            ToolRequest("req-ascii", "demo.count", {"text": "plain"}), AUTH
        )
        self.assertEqual(ascii_ok.code, "OK")
        conn = sqlite3.connect(db)
        try:
            rows = dict(
                conn.execute(
                    "SELECT request_id, fingerprint FROM tool_requests"
                ).fetchall()
            )
        finally:
            conn.close()
        expected_non_ascii = (
            '{"meta":{"note":"中文"},"tags":["🙂","é"],"text":"你好 café"}'
        )
        self.assertEqual(
            rows["req-encoding"],
            hashlib.sha256(expected_non_ascii.encode("utf-8")).hexdigest(),
        )
        self.assertEqual(
            rows["req-ascii"],
            hashlib.sha256(b'{"text":"plain"}').hexdigest(),
        )

        memory_calls: list[dict[str, Any]] = []
        memory = ToolRuntime()
        start_plugin(
            memory,
            make_spec(
                handler=lambda args, ctx: memory_calls.append(args) or {"ok": True},
                parameters=parameters,
            ),
        )
        memory_bad = memory.invoke(
            ToolRequest("req-memory-bad", "demo.count", {"text": bad}), AUTH
        )
        self.assertEqual(memory_bad.code, "INVALID_ARGUMENTS")
        self.assertEqual(memory_calls, [])


if __name__ == "__main__":
    unittest.main()
