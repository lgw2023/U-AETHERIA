#!/usr/bin/env python3
"""D14 Core 数据工程接口合同测试：版本/操作/作用域/字段/权限/错误映射/脱敏。"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import contract_drill as d14  # noqa: E402


class ContractDrillTests(unittest.TestCase):
    def make_adapter(self) -> d14.SyntheticCoreAdapter:
        adapter = d14.SyntheticCoreAdapter.create()
        self.addCleanup(
            lambda: adapter.close()
            if not adapter.closed and os.path.lexists(adapter.ws.root)
            else None
        )
        return adapter

    def ctx(self, **overrides):
        value = d14._base_context()
        value.update(overrides)
        return value

    def test_capabilities_manifest_and_version_strictness(self) -> None:
        adapter = self.make_adapter()
        ctx = self.ctx()
        response = adapter.invoke(
            ctx,
            {
                "contract_version": d14.CONTRACT_VERSION,
                "operation": "capabilities.describe",
            },
        )
        self.assertTrue(response["ok"])
        self.assertEqual(response["format"], d14.RESPONSE_FORMAT)
        self.assertEqual(response["format_version"], 1)
        self.assertEqual(response["contract_version"], 1)
        self.assertRegex(response["request_id"], r"^req-d14-[0-9]{4}$")
        self.assertIsNone(response["error"])
        manifest = response["result"]
        self.assertEqual(manifest["contract_name"], d14.CONTRACT_NAME)
        self.assertEqual(manifest["contract_version"], 1)
        self.assertEqual(tuple(manifest["supported_operations"]), d14.OPERATIONS)
        self.assertIs(manifest["read_only"], True)
        self.assertIs(manifest["activation_supported"], False)
        self.assertIs(manifest["offline_activation_allowed"], False)
        self.assertEqual(manifest["boundaries"], d14.CAPABILITY_BOUNDARIES)
        self.assertEqual(tuple(manifest["capabilities"]), d14.READ_CAPABILITIES)
        self.assertEqual(
            manifest["field_whitelist"],
            {
                "data.scope_summary": list(d14.SUMMARY_FIELDS),
                "migration.preflight": list(d14.PREFLIGHT_FIELDS),
            },
        )
        self.assertEqual(tuple(manifest["error_codes"]), tuple(sorted(d14.ERROR_MAPPINGS)))
        for bad in (True, False, 1.0, "1", None, [], {}):
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(
                        ctx,
                        {"contract_version": bad, "operation": "capabilities.describe"},
                    ),
                    "schema_validation_failed",
                ),
                bad,
            )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(
                    ctx, {"contract_version": 2, "operation": "capabilities.describe"}
                ),
                "unsupported_contract_version",
            )
        )
        unknown = adapter.invoke(
            ctx, {"contract_version": 1, "operation": "data.write"}
        )
        self.assertTrue(d14._is_error(unknown, "unsupported_operation"))
        self.assertEqual(unknown["operation"], "invalid")
        self.assertTrue(
            d14._is_error(adapter.invoke(ctx, ["bad-request"]), "schema_validation_failed")
        )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(ctx, {"contract_version": 1}), "schema_validation_failed"
            )
        )
        for payload in (
            '{"contract_version":1,"operation":"capabilities.describe",'
            '"operation":"capabilities.describe"}',
            '{"contract_version":1,"operation":"capabilities.describe","x":NaN}',
            '{"contract_version":1,"operation":"capabilities.describe","x":Infinity}',
            '{"contract_version":1,"operation":"capabilities.describe","x":1e999}',
        ):
            self.assertTrue(
                d14._is_error(
                    adapter.handle_json(json.dumps(ctx), payload),
                    "schema_validation_failed",
                ),
                payload,
            )
        self.assertTrue(adapter._source_unchanged())

    def test_field_whitelist_and_strict_types(self) -> None:
        adapter = self.make_adapter()
        ctx = self.ctx()
        for fields in (
            [],
            "active_count",
            ["active_count", "active_count"],
            ["active_count", 1],
            None,
        ):
            request = d14._summary_request()
            request["fields"] = fields
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(ctx, request),
                    "schema_validation_failed",
                ),
                fields,
            )
        for field in ("content", "path", "sql", "command", "secret", "raw_content"):
            response = adapter.invoke(ctx, d14._summary_request(fields=[field]))
            self.assertTrue(d14._is_error(response, "field_not_allowed"), field)
            self.assertNotIn(field, json.dumps(response, ensure_ascii=False))
        request = d14._summary_request()
        request["path"] = "/Volumes/SSD1/private.sqlite3"
        request["force"] = True
        request["owner_id"] = "owner-beta"
        response = adapter.invoke(ctx, request)
        self.assertTrue(d14._is_error(response, "field_not_allowed"))
        self.assertNotIn("/Volumes", json.dumps(response))
        bad_scope = d14._summary_request()
        bad_scope["scope"]["owner_id"] = True
        self.assertTrue(
            d14._is_error(
                adapter.invoke(ctx, bad_scope), "schema_validation_failed"
            )
        )
        extra_scope = d14._summary_request()
        extra_scope["scope"]["secret"] = "x"
        self.assertTrue(
            d14._is_error(
                adapter.invoke(ctx, extra_scope), "field_not_allowed"
            )
        )
        for expected in (True, False, 1.0, "1", -1):
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(ctx, d14._summary_request(expected_version=expected)),
                    "schema_validation_failed",
                ),
                expected,
            )
        preflight = d14._preflight_request(23, 25, fields=["eligible", "path"])
        self.assertTrue(
            d14._is_error(adapter.invoke(ctx, preflight), "field_not_allowed")
        )
        bad_params = d14._preflight_request(23, 25)
        bad_params["params"]["sql"] = "DROP TABLE items"
        self.assertTrue(
            d14._is_error(adapter.invoke(ctx, bad_params), "field_not_allowed")
        )
        missing_params = d14._preflight_request(23, 25)
        missing_params["params"].pop("to_version")
        self.assertTrue(
            d14._is_error(
                adapter.invoke(ctx, missing_params), "schema_validation_failed"
            )
        )
        for value in (True, 23.0, "23"):
            params = d14._preflight_request(23, 25)
            params["params"]["from_version"] = value
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(ctx, params), "schema_validation_failed"
                ),
                value,
            )
        self.assertTrue(adapter._source_unchanged())

    def test_permissions_scope_and_context_validation(self) -> None:
        adapter = self.make_adapter()
        base = self.ctx()
        for permission, request in (
            ("data.contract.describe", {"contract_version": 1, "operation": "capabilities.describe"}),
            ("data.inspect", d14._summary_request()),
            ("data.migration.preflight", d14._preflight_request()),
            ("data.activation", d14._activation_request()),
        ):
            ctx = self.ctx(permissions=[p for p in d14.KNOWN_PERMISSIONS if p != permission])
            self.assertTrue(
                d14._is_error(adapter.invoke(ctx, request), "permission_denied"),
                permission,
            )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(
                    self.ctx(permissions=["data.inspect", "data.superuser"]),
                    d14._summary_request(),
                ),
                "schema_validation_failed",
            )
        )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(
                    self.ctx(permissions=["data.inspect", "data.inspect"]),
                    d14._summary_request(),
                ),
                "schema_validation_failed",
            )
        )
        self.assertTrue(
            d14._is_error(
                adapter.invoke({**base, "extra": "x"}, d14._summary_request()),
                "field_not_allowed",
            )
        )
        incomplete = dict(base)
        incomplete.pop("principal_id")
        self.assertTrue(
            d14._is_error(
                adapter.invoke(incomplete, d14._summary_request()),
                "field_not_allowed",
            )
        )
        for field, bad in (
            ("principal_id", "/tmp/x"),
            ("owner_id", True),
            ("character_ids", []),
            ("character_ids", ["char-alpha", "char-alpha"]),
            ("permission_version", True),
            ("permission_version", 0),
            ("permission_version", 1.0),
            ("session_mode", "offline-claim"),
            ("authority_verified", 1),
        ):
            ctx = self.ctx()
            ctx[field] = bad
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(ctx, d14._summary_request()),
                    "schema_validation_failed",
                ),
                (field, bad),
            )
        cross_owner = self.ctx(owner_id="owner-beta")
        self.assertTrue(
            d14._is_error(
                adapter.invoke(cross_owner, d14._summary_request()), "not_found"
            )
        )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(
                    base,
                    d14._summary_request(
                        scope={"owner_id": "owner-alpha", "character_id": "char-beta"}
                    ),
                ),
                "permission_denied",
            )
        )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(
                    cross_owner, d14._preflight_request(23, 25)
                ),
                "not_found",
            )
        )
        self.assertTrue(
            d14._is_error(
                adapter.invoke(
                    base,
                    d14._preflight_request(23, 25)
                    | {"scope": {"owner_id": "owner-alpha", "character_id": "char-beta"}},
                ),
                "permission_denied",
            )
        )
        self.assertTrue(adapter._source_unchanged())

    def test_scope_summary_values_expected_version_and_source(self) -> None:
        adapter = self.make_adapter()
        ctx = self.ctx()
        source_sha = cd.sha256_file(adapter.ws.source_path)
        full = adapter.invoke(ctx, d14._summary_request())
        self.assertTrue(full["ok"])
        data = full["result"]["data"]
        self.assertEqual(set(data), set(d14.SUMMARY_FIELDS))
        self.assertGreater(data["active_count"], 0)
        self.assertGreater(data["deleted_count"], 0)
        self.assertEqual(data["total_count"], data["active_count"] + data["deleted_count"])
        self.assertGreater(data["scope_state_version"], 0)
        subset = adapter.invoke(ctx, d14._summary_request(fields=["active_count", "scope_state_version"]))
        self.assertTrue(subset["ok"])
        self.assertEqual(
            set(subset["result"]["data"]), {"active_count", "scope_state_version"}
        )
        matched = adapter.invoke(
            ctx, d14._summary_request(expected_version=data["scope_state_version"])
        )
        self.assertTrue(matched["ok"])
        conflict = adapter.invoke(
            ctx, d14._summary_request(expected_version=data["scope_state_version"] + 1)
        )
        self.assertTrue(d14._is_error(conflict, "version_conflict"))
        self.assertIsNone(conflict["result"])
        self.assertEqual(conflict["error"]["http_status"], 409)
        self.assertEqual(conflict["error"]["api_code"], "version_conflict")
        self.assertTrue(adapter._source_unchanged())
        self.assertEqual(cd.sha256_file(adapter.ws.source_path), source_sha)
        self.assertEqual(adapter.activation_count, 0)

    def test_migration_preflight_versions_and_fields(self) -> None:
        adapter = self.make_adapter()
        ctx = self.ctx()
        for source_version, expected_steps in ((23, [24, 25]), (24, [25]), (25, [])):
            response = adapter.invoke(
                ctx, d14._preflight_request(source_version, 25)
            )
            self.assertTrue(response["ok"], source_version)
            data = response["result"]["data"]
            self.assertEqual(set(data), set(d14.PREFLIGHT_FIELDS))
            self.assertIs(data["eligible"], True)
            self.assertEqual(data["from_version"], source_version)
            self.assertEqual(data["to_version"], 25)
            self.assertEqual(data["target_version"], 25)
            self.assertEqual(data["applied_steps"], expected_steps)
            self.assertRegex(data["manifest_sha256"], r"^[0-9a-f]{64}$")
        subset = adapter.invoke(
            ctx, d14._preflight_request(23, 25, fields=["eligible", "applied_steps"])
        )
        self.assertTrue(subset["ok"])
        self.assertEqual(set(subset["result"]["data"]), {"eligible", "applied_steps"})
        for from_v, to_v in ((24, 26), (22, 25), (25, 24)):
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(ctx, d14._preflight_request(from_v, to_v)),
                    "unsupported_schema_version",
                ),
                (from_v, to_v),
            )
        self.assertTrue(adapter._source_unchanged())

    def test_activation_offline_and_online_refused_no_activation(self) -> None:
        adapter = self.make_adapter()
        offline = self.ctx(permissions=list(d14.KNOWN_PERMISSIONS))
        response = adapter.invoke(offline, d14._activation_request())
        self.assertTrue(d14._is_error(response, "offline_activation_forbidden"))
        self.assertEqual(response["error"]["api_code"], "policy_rejected")
        self.assertEqual(response["error"]["http_status"], 422)
        self.assertIs(response["error"]["retryable"], False)
        self.assertIs(response["error"]["no_activation"], True)
        online = self.ctx(
            permissions=list(d14.KNOWN_PERMISSIONS),
            session_mode="online",
            authority_verified=True,
        )
        response2 = adapter.invoke(online, d14._activation_request())
        self.assertTrue(d14._is_error(response2, "unsupported_without_authority"))
        self.assertEqual(response2["error"]["api_code"], "unsupported_capability")
        self.assertEqual(response2["error"]["http_status"], 422)
        self.assertIs(response2["error"]["no_activation"], True)
        for extra_key in ("force", "online", "authority_verified", "owner_id", "path"):
            request = d14._activation_request()
            request[extra_key] = True if extra_key != "path" else "/tmp/x"
            self.assertTrue(
                d14._is_error(
                    adapter.invoke(online, request), "field_not_allowed"
                ),
                extra_key,
            )
        scope_extra = d14._activation_request()
        scope_extra["scope"]["force"] = True
        self.assertTrue(
            d14._is_error(adapter.invoke(online, scope_extra), "field_not_allowed")
        )
        self.assertEqual(adapter.activation_count, 0)
        self.assertTrue(adapter._source_unchanged())

    def test_error_mappings_and_response_shapes(self) -> None:
        for code, mapping in d14.ERROR_MAPPINGS.items():
            response = d14._error_response("req-d14-0001", "data.scope_summary", code)
            self.assertEqual(
                set(response),
                {
                    "format",
                    "format_version",
                    "contract_version",
                    "request_id",
                    "operation",
                    "ok",
                    "result",
                    "error",
                },
            )
            self.assertFalse(response["ok"])
            self.assertIsNone(response["result"])
            self.assertEqual(response["error"]["contract_code"], code)
            self.assertEqual(
                set(response["error"]),
                {"contract_code", *mapping},
            )
            self.assertEqual(response["error"]["api_code"], mapping["api_code"])
            self.assertEqual(response["error"]["http_status"], mapping["http_status"])
            self.assertEqual(response["error"]["retryable"], mapping["retryable"])
            self.assertEqual(response["error"]["no_activation"], mapping["no_activation"])
            self.assertTrue(d14._is_error(response, code))
        self.assertEqual(d14.ERROR_MAPPINGS["permission_denied"]["http_status"], 403)
        self.assertEqual(d14.ERROR_MAPPINGS["not_found"]["http_status"], 404)
        self.assertEqual(d14.ERROR_MAPPINGS["version_conflict"]["http_status"], 409)
        self.assertEqual(d14.ERROR_MAPPINGS["unsupported_operation"]["http_status"], 422)
        self.assertIs(d14.ERROR_MAPPINGS["dependency_unavailable"]["retryable"], True)
        self.assertIs(d14.ERROR_MAPPINGS["permission_denied"]["retryable"], False)
        bad_label = d14._error_response("req-d14-0001", "data.scope_summary", "not_found")
        self.assertTrue(d14._is_error(bad_label, "not_found"))
        with self.assertRaises(d14.ContractDrillError):
            d14._error_response("req-d14-0001", "invalid", "unknown_code")

    def test_sensitive_input_and_path_not_echoed(self) -> None:
        adapter = self.make_adapter()
        secret = "SECRET-D14-PRIVATE-CONTENT-TOKEN"
        path_sentinel = "/Volumes/SSD1/private-d14/secret.sqlite3"
        ctx = self.ctx()
        responses = [
            adapter.invoke(
                ctx,
                {
                    **d14._summary_request(),
                    "path": path_sentinel,
                    "secret": secret,
                    "sql": "SELECT * FROM items",
                },
            ),
            adapter.invoke(
                ctx,
                {
                    "contract_version": 1,
                    "operation": "bad-op-" + secret,
                },
            ),
            adapter.invoke(
                self.ctx(permissions=[secret, "data.inspect"]),
                d14._summary_request(),
            ),
            adapter.invoke(
                ctx,
                d14._summary_request(fields=[secret], scope={"owner_id": path_sentinel, "character_id": "char-alpha"}),
            ),
            adapter.handle_json(
                json.dumps(ctx),
                '{"contract_version":1,"operation":"capabilities.describe","path":"'
                + path_sentinel
                + '","secret":"'
                + secret
                + '"}',
            ),
            adapter.handle_json(
                json.dumps(ctx),
                '{"contract_version":1,"secret":"' + secret + '",}',
            ),
        ]
        dumped = json.dumps(responses, ensure_ascii=False, sort_keys=True)
        self.assertTrue(all(not r.get("ok") for r in responses))
        for forbidden in (secret, path_sentinel, "/Volumes", "SELECT * FROM items", str(HERE), str(adapter.ws.root)):
            self.assertNotIn(forbidden, dumped)
        self.assertTrue(adapter._source_unchanged())
        self.assertEqual(adapter.activation_count, 0)

    def test_cli_drill_json_cleanup_isolation_and_parser(self) -> None:
        sentinel = lc.Workspace.create()
        self.addCleanup(
            lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None
        )
        sentinel_manifest = cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME)
        before = {
            entry.name
            for entry in lc.RUNTIME_DIR.iterdir()
            if entry.name.startswith(lc.WORKSPACE_PREFIX)
        }
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                str(HERE / "contract_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(HERE),
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        self.assertEqual(report["format"], d14.REPORT_FORMAT)
        self.assertEqual(report["format_version"], 1)
        self.assertTrue(report["synthetic_only"])
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d14.SCENARIO_NAMES))
        self.assertTrue(all(d["passed"] is True for d in report["scenarios"].values()))
        self.assertEqual(report["contract_name"], d14.CONTRACT_NAME)
        self.assertEqual(report["contract_version"], 1)
        self.assertIs(report["read_only"], True)
        self.assertIs(report["activation_supported"], False)
        self.assertIs(report["activation_performed"], False)
        self.assertIs(report["source_protected"], True)
        self.assertEqual(
            report["cleanup"],
            {
                "workspace_removed": True,
                "cleanup_scope": "current_workspace_only",
            },
        )
        dumped = proc.stdout
        for forbidden in (
            "/Volumes",
            str(HERE),
            str(sentinel.root),
            "SECRET-D14",
            "payload-owner-",
            "owner-alpha",
            ".runtime",
        ):
            self.assertNotIn(forbidden, dumped)
        self.assertTrue(os.path.lexists(sentinel.root))
        self.assertEqual(
            cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME),
            sentinel_manifest,
        )
        after = {
            entry.name
            for entry in lc.RUNTIME_DIR.iterdir()
            if entry.name.startswith(lc.WORKSPACE_PREFIX)
        }
        self.assertEqual(after, before)
        parser = d14.build_parser()
        self.assertEqual(parser.parse_args(["drill"]).command, "drill")
        self.assertEqual(parser.parse_args(["test"]).command, "test")
        self.assertTrue(parser.parse_args(["test", "--json"]).json)
        for bad in (
            ["drill", "/tmp/external"],
            ["drill", "--workspace", "/tmp/x"],
            ["test", "--root", "/tmp/x"],
            ["drill", "--duration", "1"],
            ["test", "--j"],
            ["drill", "--json"],
            ["unknown-command"],
            [],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(d14.CliUsageError):
                    parser.parse_args(bad)

    def test_cli_error_arguments_sanitized_and_no_json_abbreviation(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        sentinel = "SENSITIVE_FAKE_ARG"
        before = (
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set()
        )
        cases = [
            ["drill", sentinel],
            ["drill", "--bad-" + sentinel],
            ["unknown-" + sentinel],
            ["--unknown-" + sentinel],
            ["test", "--j"],
            ["test", "--json", sentinel],
            ["drill", "--json"],
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-W",
                        "error",
                        str(HERE / "contract_drill.py"),
                        *argv,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    cwd=str(HERE),
                    env=env,
                    check=False,
                )
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(proc.stderr, "")
                self.assertNotIn(sentinel, proc.stdout)
                self.assertNotIn(sentinel, proc.stderr)
                self.assertNotIn("usage:", proc.stdout)
                report = json.loads(proc.stdout)
                self.assertEqual(report["format"], d14.REPORT_FORMAT)
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["error_type"], "CliUsageError")
                self.assertEqual(set(report["scenarios"]), set(d14.SCENARIO_NAMES))
                self.assertTrue(
                    all(d["passed"] is False for d in report["scenarios"].values())
                )
        after = (
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set()
        )
        self.assertEqual(after, before)
        # --json long option remains accepted for test subcommand parser.
        parsed = d14.build_parser().parse_args(["test", "--json"])
        self.assertTrue(parsed.json)


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        raise SystemExit(cd.run_unittest_cli(HERE, Path(__file__).name, json_output=True))
    if sys.argv[1:]:
        raise SystemExit("usage: test_contract_drill.py [--json]")
    unittest.main(verbosity=2)
