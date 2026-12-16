from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    Authorization,
    ParamSpec,
    SqliteStore,
    ToolRequest,
    ToolRuntime,
)


class DurableQueryAndStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "runtime.sqlite3"

    def _runtime(self, path: Path | None = None) -> ToolRuntime:
        return ToolRuntime(store=SqliteStore(path or self.db))

    def test_query_checks_tool_availability_permissions_and_tool_isolation(self) -> None:
        alpha_calls: list[str] = []
        beta_calls: list[str] = []
        auth_alpha = Authorization.of("alpha.run")
        auth_beta = Authorization.of("beta.run")
        alpha_spec = make_spec(
            "alpha",
            "alpha.count",
            permission="alpha.run",
            parameters={},
            handler=lambda args, context: alpha_calls.append("call") or {"alpha": True},
        )
        beta_spec = make_spec(
            "beta",
            "beta.count",
            permission="beta.run",
            parameters={},
            handler=lambda args, context: beta_calls.append("call") or {"beta": True},
        )

        runtime1 = self._runtime()
        start_plugin(runtime1, alpha_spec)
        start_plugin(runtime1, beta_spec)
        ok = runtime1.invoke(
            ToolRequest("req-alpha", "alpha.count", {}), auth_alpha
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(alpha_calls, ["call"])

        store2 = SqliteStore(self.db)
        runtime2 = ToolRuntime(store=store2)
        with mock.patch.object(
            store2, "lookup", side_effect=AssertionError("lookup must not run")
        ):
            no_tool = runtime2.query_receipt(
                "req-alpha", "alpha.count", auth_alpha
            )
            self.assertEqual(no_tool.state, "tool_not_found")

        calls2_alpha: list[str] = []
        calls2_beta: list[str] = []
        start_plugin(
            runtime2,
            make_spec(
                "alpha",
                "alpha.count",
                permission="alpha.run",
                parameters={},
                handler=lambda args, context: calls2_alpha.append("call")
                or {"alpha": True},
            ),
        )
        start_plugin(
            runtime2,
            make_spec(
                "beta",
                "beta.count",
                permission="beta.run",
                parameters={},
                handler=lambda args, context: calls2_beta.append("call")
                or {"beta": True},
            ),
        )

        with mock.patch.object(
            store2, "lookup", side_effect=AssertionError("lookup must not run")
        ):
            denied_empty = runtime2.query_receipt(
                "req-alpha", "alpha.count", Authorization()
            )
            denied_malformed = runtime2.query_receipt(
                "req-alpha",
                "alpha.count",
                Authorization({"alpha.run": False}),  # type: ignore[arg-type]
            )
            denied_wrong = runtime2.query_receipt(
                "req-alpha", "alpha.count", auth_beta
            )
            beta_denied = runtime2.query_receipt(
                "req-alpha", "beta.count", auth_alpha
            )
            missing_tool = runtime2.query_receipt(
                "req-alpha", "missing.tool", auth_alpha
            )
            invalid_req = runtime2.query_receipt("bad id", "alpha.count", auth_alpha)
            invalid_tool = runtime2.query_receipt("req-alpha", "bad id", auth_alpha)
        for result in (
            denied_empty,
            denied_malformed,
            denied_wrong,
            beta_denied,
        ):
            self.assertEqual(
                (result.state, result.status, result.code, result.result_available),
                ("denied", "denied", "PERMISSION_DENIED", False),
            )
            self.assertEqual(result.to_dict()["state"], "denied")
            self.assertNotIn('"status": "ok"', json.dumps(result.to_dict()))
        self.assertEqual(missing_tool.state, "tool_not_found")
        self.assertEqual(missing_tool.code, "TOOL_NOT_FOUND")
        self.assertEqual(invalid_req.state, "invalid_request")
        self.assertEqual(invalid_tool.state, "invalid_request")

        alpha_query = runtime2.query_receipt(
            "req-alpha", "alpha.count", auth_alpha
        )
        self.assertEqual(
            (
                alpha_query.state,
                alpha_query.status,
                alpha_query.code,
                alpha_query.result_available,
            ),
            ("terminal", "ok", "OK", False),
        )
        self.assertEqual(
            set(alpha_query.to_dict()),
            {
                "request_id",
                "tool_id",
                "state",
                "status",
                "code",
                "message",
                "result_available",
            },
        )
        self.assertNotIn("result", alpha_query.to_dict())
        self.assertNotIn("true", json.dumps(alpha_query.to_dict()))

        other_tool = runtime2.query_receipt(
            "req-alpha", "beta.count", auth_beta
        )
        self.assertEqual(
            (
                other_tool.state,
                other_tool.status,
                other_tool.code,
                other_tool.result_available,
            ),
            ("not_found", "not_found", "REQUEST_NOT_FOUND", False),
        )
        self.assertNotIn("OK", json.dumps(other_tool.to_dict()))

        with mock.patch.object(
            store2, "claim", side_effect=AssertionError("claim must not run")
        ):
            for auth, label in (
                (Authorization(), "empty"),
                (Authorization({"alpha.run": False}), "malformed"),  # type: ignore[arg-type]
                (auth_beta, "wrong"),
            ):
                with self.subTest(auth=label):
                    denied = runtime2.invoke(
                        ToolRequest("req-alpha", "alpha.count", {}),
                        auth,
                    )
                    self.assertEqual(
                        (denied.status, denied.code),
                        ("denied", "PERMISSION_DENIED"),
                    )
                    self.assertIsNone(denied.result)
        self.assertEqual(calls2_alpha, [])

        replayed = runtime2.invoke(
            ToolRequest("req-alpha", "alpha.count", {}), auth_alpha
        )
        self.assertEqual(
            (replayed.status, replayed.code, replayed.result),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(calls2_alpha, [])

        cross_tool = runtime2.invoke(
            ToolRequest("req-alpha", "beta.count", {}), auth_beta
        )
        self.assertEqual(
            (cross_tool.status, cross_tool.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertEqual(calls2_beta, [])

        disabled = runtime2.disable_plugin("alpha")
        self.assertEqual(disabled.code, "DISABLED")
        with mock.patch.object(
            store2, "lookup", side_effect=AssertionError("lookup must not run")
        ):
            unavailable = runtime2.query_receipt(
                "req-alpha", "alpha.count", auth_alpha
            )
        self.assertEqual(
            (unavailable.state, unavailable.status, unavailable.code),
            ("tool_unavailable", "unavailable", "TOOL_UNAVAILABLE"),
        )
        removed = runtime2.uninstall_plugin("alpha")
        self.assertEqual(removed.code, "UNINSTALLED")
        with mock.patch.object(
            store2, "lookup", side_effect=AssertionError("lookup must not run")
        ):
            gone = runtime2.query_receipt(
                "req-alpha", "alpha.count", auth_alpha
            )
        self.assertEqual(
            (gone.state, gone.status, gone.code),
            ("tool_not_found", "not_found", "TOOL_NOT_FOUND"),
        )

    def test_rejections_and_conflicts_do_not_claim_or_leak(self) -> None:
        count_path = self.tmp / "count.log"
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, int]:
            with open(count_path, "a", encoding="utf-8") as stream:
                stream.write("x\n")
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        store = SqliteStore(self.db)
        runtime = ToolRuntime(store=store)
        start_plugin(runtime, make_spec(handler=handler))

        with mock.patch.object(
            store, "claim", side_effect=AssertionError("claim must not run")
        ):
            denied = runtime.invoke(
                ToolRequest("req-reject", "demo.count", {"value": 1}),
                Authorization(),
            )
            invalid = runtime.invoke(
                ToolRequest("req-reject", "demo.count", {"value": "bad"}),
                AUTH,
            )
            missing = runtime.invoke(
                ToolRequest("req-reject", "missing.tool", {"value": 1}), AUTH
            )
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        self.assertEqual(invalid.code, "INVALID_ARGUMENTS")
        self.assertEqual(missing.code, "TOOL_NOT_FOUND")
        self.assertEqual(calls, [])
        self.assertFalse(count_path.exists())
        self.assertFalse(self.db.exists())

        not_claimed = runtime.query_receipt("req-reject", "demo.count", AUTH)
        self.assertEqual(not_claimed.state, "not_found")
        self.assertFalse(self.db.exists())

        ok = runtime.invoke(
            ToolRequest("req-reject", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(calls, [1])
        conflict = runtime.invoke(
            ToolRequest("req-reject", "demo.count", {"value": 2}), AUTH
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1])

        other_store = SqliteStore(self.db)
        other_runtime = ToolRuntime(store=other_store)
        other_calls: list[int] = []
        start_plugin(
            other_runtime,
            make_spec(
                "other",
                "other.count",
                permission="other.run",
                handler=lambda args, ctx: other_calls.append(args["value"])
                or {"other": True},
            ),
        )
        auth_other = Authorization.of("other.run")
        cross_tool = other_runtime.invoke(
            ToolRequest("req-reject", "other.count", {"value": 1}), auth_other
        )
        self.assertEqual(cross_tool.code, "REQUEST_CONFLICT")
        self.assertEqual(other_calls, [])
        leaked = other_runtime.query_receipt(
            "req-reject", "other.count", auth_other
        )
        self.assertEqual(leaked.state, "not_found")
        self.assertNotIn("OK", json.dumps(leaked.to_dict()))

    def test_storage_unavailable_refuses_then_recovers_without_memory_fallback(self) -> None:
        missing_db = self.tmp / "missing" / "sub" / "runtime.sqlite3"
        calls: list[int] = []
        runtime = self._runtime(missing_db)
        start_plugin(
            runtime,
            make_spec(handler=lambda args, ctx: calls.append(args["value"]) or {}),
        )
        request = ToolRequest("req-recover", "demo.count", {"value": 3})
        unavailable = runtime.invoke(request, AUTH)
        self.assertEqual(
            (unavailable.status, unavailable.code, unavailable.result),
            ("storage_error", "STORAGE_UNAVAILABLE", None),
        )
        self.assertEqual(calls, [])
        query = runtime.query_receipt("req-recover", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code, query.result_available),
            ("storage_error", "storage_error", "STORAGE_UNAVAILABLE", False),
        )

        missing_db.parent.mkdir(parents=True)
        recovered = runtime.invoke(request, AUTH)
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [3])
        self.assertEqual(
            runtime.query_receipt("req-recover", "demo.count", AUTH).state,
            "terminal",
        )

        readonly_db = self.tmp / "readonly.sqlite3"
        readonly_runtime = self._runtime(readonly_db)
        readonly_calls: list[int] = []
        start_plugin(
            readonly_runtime,
            make_spec(
                handler=lambda args, ctx: readonly_calls.append(args["value"]) or {}
            ),
        )
        self.assertEqual(
            readonly_runtime.invoke(
                ToolRequest("req-ready", "demo.count", {"value": 1}), AUTH
            ).code,
            "OK",
        )
        os.chmod(readonly_db, 0o444)
        self.addCleanup(lambda: os.chmod(readonly_db, 0o644))
        ro_reader = self._runtime(readonly_db)
        ro_calls: list[int] = []
        start_plugin(
            ro_reader,
            make_spec(handler=lambda args, ctx: ro_calls.append(args["value"]) or {}),
        )
        refused = ro_reader.invoke(
            ToolRequest("req-readonly", "demo.count", {"value": 2}), AUTH
        )
        self.assertEqual(
            (refused.status, refused.code), ("storage_error", "STORAGE_UNAVAILABLE")
        )
        self.assertEqual(ro_calls, [])
        self.assertEqual(
            ro_reader.query_receipt("req-ready", "demo.count", AUTH).state,
            "terminal",
        )
        self.assertEqual(
            ro_reader.query_receipt("req-readonly", "demo.count", AUTH).state,
            "not_found",
        )

    def test_untrusted_corrupt_schema_and_row_refuse_execution(self) -> None:
        corrupt_db = self.tmp / "corrupt.sqlite3"
        corrupt_db.write_bytes(b"not a sqlite database")
        calls: list[int] = []
        runtime = self._runtime(corrupt_db)
        start_plugin(
            runtime,
            make_spec(handler=lambda args, ctx: calls.append(args["value"]) or {}),
        )
        corrupt = runtime.invoke(
            ToolRequest("req-corrupt", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (corrupt.status, corrupt.code), ("storage_error", "STORE_UNTRUSTED")
        )
        self.assertEqual(calls, [])
        corrupt_query = runtime.query_receipt(
            "req-corrupt", "demo.count", AUTH
        )
        self.assertEqual(
            (corrupt_query.state, corrupt_query.code, corrupt_query.result_available),
            ("storage_error", "STORE_UNTRUSTED", False),
        )

        wrong_db = self.tmp / "wrong-schema.sqlite3"
        conn = sqlite3.connect(wrong_db)
        try:
            conn.execute("CREATE TABLE tool_requests (request_id TEXT PRIMARY KEY)")
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
        finally:
            conn.close()
        wrong_runtime = self._runtime(wrong_db)
        start_plugin(
            wrong_runtime,
            make_spec(handler=lambda args, ctx: calls.append(args["value"]) or {}),
        )
        wrong = wrong_runtime.invoke(
            ToolRequest("req-wrong", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (wrong.status, wrong.code), ("storage_error", "STORE_UNTRUSTED")
        )
        self.assertEqual(calls, [])
        self.assertEqual(
            wrong_runtime.query_receipt("req-wrong", "demo.count", AUTH).code,
            "STORE_UNTRUSTED",
        )

        tamper_store = SqliteStore(self.db)
        tamper_runtime = ToolRuntime(store=tamper_store)
        tamper_calls: list[int] = []
        start_plugin(
            tamper_runtime,
            make_spec(
                handler=lambda args, ctx: tamper_calls.append(args["value"]) or {}
            ),
        )
        self.assertEqual(
            tamper_runtime.invoke(
                ToolRequest("req-tamper", "demo.count", {"value": 1}), AUTH
            ).code,
            "OK",
        )
        conn = sqlite3.connect(self.db)
        try:
            conn.execute(
                "UPDATE tool_requests SET fingerprint = ? WHERE request_id = ?",
                ("z" * 64, "req-tamper"),
            )
            conn.commit()
        finally:
            conn.close()
        after_calls: list[int] = []
        after_runtime = self._runtime()
        start_plugin(
            after_runtime,
            make_spec(handler=lambda args, ctx: after_calls.append(args["value"]) or {}),
        )
        tampered = after_runtime.invoke(
            ToolRequest("req-tamper", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (tampered.status, tampered.code), ("storage_error", "STORE_UNTRUSTED")
        )
        self.assertEqual(after_calls, [])
        tampered_query = after_runtime.query_receipt(
            "req-tamper", "demo.count", AUTH
        )
        self.assertEqual(
            (tampered_query.state, tampered_query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )

    def test_minimal_storage_redaction_and_no_result_body_persisted(self) -> None:
        arg_secret = "SYNTHETIC_ARG_SECRET_a1b2"
        result_secret = "SYNTHETIC_RESULT_SECRET_44ce"
        error_secret = "SYNTHETIC_ERROR_SECRET_91bd"
        auth = Authorization.of("secret.run")

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            if arguments["value"].startswith("fail"):
                raise RuntimeError(error_secret)
            return {"body": result_secret}

        spec = make_spec(
            "secret",
            "secret.tool",
            permission="secret.run",
            parameters={"value": ParamSpec("string")},
            handler=handler,
        )
        runtime1 = self._runtime()
        start_plugin(runtime1, spec)
        ok = runtime1.invoke(
            ToolRequest("req-secret-ok", "secret.tool", {"value": arg_secret}),
            auth,
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        failed = runtime1.invoke(
            ToolRequest(
                "req-secret-fail",
                "secret.tool",
                {"value": "fail" + arg_secret},
            ),
            auth,
        )
        self.assertEqual((failed.status, failed.code), ("failed", "TOOL_FAILED"))

        conn = sqlite3.connect(self.db)
        try:
            columns = [
                row[1]
                for row in conn.execute("PRAGMA table_info(tool_requests)")
            ]
            rows = conn.execute(
                "SELECT request_id, tool_id, fingerprint, phase, outcome_code "
                "FROM tool_requests ORDER BY request_id"
            ).fetchall()
            ownerships = [
                row[0]
                for row in conn.execute(
                    "SELECT ownership FROM tool_requests ORDER BY request_id"
                )
            ]
        finally:
            conn.close()
        self.assertEqual(
            columns,
            [
                "request_id",
                "tool_id",
                "fingerprint",
                "phase",
                "outcome_code",
                "ownership",
            ],
        )
        self.assertEqual(ownerships, ["unmanaged", "unmanaged"])
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(row[2][0:64], row[2])
            self.assertEqual(len(row[2]), 64)
            self.assertIn(row[3], {"claimed", "terminal"})
            if row[3] == "terminal":
                self.assertIn(row[4], {"OK", "TOOL_FAILED", "TIMEOUT", "CANCELLED", "PLUGIN_STOPPED"})
        self.assertEqual({row[4] for row in rows}, {"OK", "TOOL_FAILED"})
        serialized_rows = repr(rows)
        for secret in (arg_secret, result_secret, error_secret, "secret.run"):
            self.assertNotIn(secret, serialized_rows)
        raw_db = self.db.read_bytes()
        for secret in (arg_secret, result_secret, error_secret, "secret.run"):
            self.assertNotIn(secret.encode("utf-8"), raw_db)

        runtime2 = self._runtime()
        start_plugin(
            runtime2,
            make_spec(
                "secret",
                "secret.tool",
                permission="secret.run",
                parameters={"value": ParamSpec("string")},
                handler=lambda args, ctx: (_ for _ in ()).throw(
                    AssertionError("handler must not run")
                ),
            ),
        )
        query = runtime2.query_receipt("req-secret-ok", "secret.tool", auth)
        self.assertEqual(
            (query.state, query.status, query.code, query.result_available),
            ("terminal", "ok", "OK", False),
        )
        replayed = runtime2.invoke(
            ToolRequest("req-secret-ok", "secret.tool", {"value": arg_secret}),
            auth,
        )
        self.assertEqual(
            (replayed.status, replayed.code, replayed.result),
            ("terminal_summary", "OK", None),
        )
        failed_query = runtime2.query_receipt(
            "req-secret-fail", "secret.tool", auth
        )
        self.assertEqual((failed_query.status, failed_query.code), ("failed", "TOOL_FAILED"))
        for payload in (
            query.to_dict(),
            replayed.to_dict(),
            failed_query.to_dict(),
        ):
            serialized = json.dumps(payload)
            for secret in (arg_secret, result_secret, error_secret):
                self.assertNotIn(secret, serialized)

    def test_memory_query_is_read_only_summary_only_without_disk(self) -> None:
        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(handler=lambda args, ctx: {"body": "MEMORY_RESULT_BODY"}),
        )
        self.assertEqual(
            runtime.query_receipt("req-mem", "demo.count", AUTH).state,
            "not_found",
        )
        ok = runtime.invoke(
            ToolRequest("req-mem", "demo.count", {"value": 4}), AUTH
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        query = runtime.query_receipt("req-mem", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code, query.result_available),
            ("terminal", "ok", "OK", False),
        )
        self.assertNotIn("MEMORY_RESULT_BODY", json.dumps(query.to_dict()))
        self.assertEqual(
            runtime.query_receipt("req-mem", "demo.count", Authorization()).state,
            "denied",
        )
        self.assertEqual(
            runtime.query_receipt("req-mem", "other.tool", AUTH).state,
            "tool_not_found",
        )
        self.assertEqual(list(self.tmp.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
